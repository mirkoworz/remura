"""R2-NEW.165 retrospective chart trace versus immutable native RC3.5 QA.
Never certifies an exact venue calendar or revises historical eligibility.
"""
import csv
import hashlib
import json
import math
import os
import re
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone, timedelta
from decimal import Decimal as D, localcontext
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT=Path("/srv/remura2")
sys.path.insert(0,str(ROOT/"stage-r2-new-157"))
from calendar_policy_157 import classify, trace_calendar, M5

PRIVATE=ROOT/"private/tv-qa-165"
NY=ZoneInfo("America/New_York")
ROME=ZoneInfo("Europe/Rome")
TRACE_FIELDS=set("ticker standard session tz open close prev_close day week tradingday first first_regular last last_regular market hlc3 volume realtime observed".split())
INT_FIELDS=set("open close prev_close day week tradingday observed".split())
BOOL_FIELDS=set("first first_regular last last_regular market realtime".split())
CLOCK_FIELDS=("open","close","prev_close","day","week","tradingday","first","first_regular","last","last_regular","market")
TRACE_INPUTS={
    "OANDA:XAUUSD":("XAUUSD-157.csv","92a4cd35e2481f74edf47874645b1bec8f18f73d368d27347bb37dbe3d53f367"),
    "OANDA:XAGUSD":("XAGUSD-157.csv","569459e8d7af86e18bd026e75f8ed35c63c5f4b4fbf4b15ef3224e66439131f8"),
}
WIRE_INPUTS=[
    ("161","tv-qa-161/XAGUSD-M5-RC35-20261223-1145-1210.csv","4d7be6448d73b81286c277f0760b445e51505135ff55da69a93e42960f192ae3","OANDA:XAGUSD",6),
    ("162","tv-qa-162/XAUUSD-M5-RC35-20261223-1255-1335.csv","6fb346ef97a04b29a70d62d126a9a0a6266ddba8246e3d7c1fa933ce10e2a297","OANDA:XAUUSD",9),
    ("163","tv-qa-163/RC35-XAG-M5.csv","df53f5fadcf23cb769ab1c8dd3c8ff27867a90e43583be07860aa95ca515c3e8","OANDA:XAGUSD",11),
]
def need(ok,msg):
    if not ok:raise ValueError(msg)
def sha(b):return hashlib.sha256(b).hexdigest()
def pairs(items):
    o={}
    for k,v in items:
        need(k not in o,"duplicate key");o[k]=v
    return o
def strict_json(s,decimal=True):
    return json.loads(s,object_pairs_hook=pairs,parse_float=D if decimal else float,
                      parse_constant=lambda p:(_ for _ in ()).throw(ValueError(p)))
def dt(t,tz=ROME):return datetime.fromtimestamp(t/1000,tz)
def iso(t,tz=ROME):return dt(t,tz).isoformat()
def digest_path(p,expected):
    b=p.read_bytes()
    need(sha(b)==expected,"input SHA mismatch: "+p.name)
    return {"sha256":expected,"size":len(b)}
def csv_rows(p):
    with p.open(encoding="utf-8-sig",newline="") as f:
        r=csv.DictReader(f);need(r.fieldnames==["Data","Messaggio"],"CSV columns")
        for a in r:
            need(set(a)=={"Data","Messaggio"} and a["Messaggio"],"CSV row")
            stamp=datetime.fromisoformat(a["Data"]);need(stamp.tzinfo is not None,"CSV clock")
            yield a["Messaggio"]
def parse_trace(msg,symbol):
    p=msg.split("|");need(p[0]=="R157","trace prefix")
    r=pairs(x.split("=",1) for x in p[1:])
    need(set(r)==TRACE_FIELDS,"trace fields")
    need(r["ticker"]==r["standard"]==symbol and r["session"]=="regular" and r["tz"]=="America/New_York","trace identity")
    for k in INT_FIELDS:
        need(re.fullmatch(r"[0-9]{13}",r[k]) is not None,"clock type")
        r[k]=int(r[k]);need(946684800000<=r[k]<4102444800000,"clock epoch")
    for k in BOOL_FIELDS:
        need(r[k] in ("true","false"),"flag type");r[k]=r[k]=="true"
    for k in ("hlc3","volume"):
        need(len(r[k])<=64,"numeric token");r[k]=D(r[k])
        need(r[k].is_finite() and len(r[k].as_tuple().digits)<=40 and
             -30<=r[k].as_tuple().exponent<=10 and r[k]>=0,"trace number")
    need(r["hlc3"]>0,"price")
    need(r["close"]-r["open"]==M5 and r["open"]%M5==0 and
         r["prev_close"]<=r["open"] and r["observed"]>=r["close"] and
         r["week"]<=r["day"]<=r["open"],"bar/clock identity")
    need(r["first"]==r["first_regular"] and r["last"]==r["last_regular"] and r["market"],"regular flags")
    # Verify observed nominal calendar labels, not impose them as venue hours.
    for k in ("day","week"):
        a=dt(r[k],NY);need((a.hour,a.minute,a.second)==(17,0,0),"nominal anchor label")
        if k=="week":need(a.weekday()==6,"weekly label")
    td=dt(r["tradingday"],timezone.utc)
    need((td.hour,td.minute,td.second)==(0,0,0) and td.date()==dt(r["day"],NY).date()+timedelta(days=1),"tradingday label")
    return r
def trace_file(path,symbol):
    rr=[parse_trace(s,symbol) for s in csv_rows(path)]
    need(rr and len(rr)<=3000,"trace size")
    gaps=[]
    for p,r in zip(rr,rr[1:]):
        need(r["open"]>=p["close"] and r["prev_close"]==p["close"],"duplicate/overlap/previous close")
        need(r["day"]>=p["day"] and r["week"]>=p["week"],"anchor order")
        if r["open"]>p["close"]:
            gaps.append({"last_close_ms":p["close"],"next_open_ms":r["open"],
                         "last_close_rome":iso(p["close"]),"next_open_rome":iso(r["open"]),
                         "duration_minutes":(r["open"]-p["close"])//60000,
                         "prev_last":p["last"],"next_first":r["first"],
                         "day_changed":r["day"]!=p["day"],"week_changed":r["week"]!=p["week"],
                         "classification":"SOURCE_SESSION_BOUNDARY_OBSERVED" if p["last"] and r["first"] and r["day"]!=p["day"] else "UNEXPLAINED_TRACE_GAP"})
        # Require first/last flags exactly at observed daily transitions.
        need(r["first"]==(r["day"]!=p["day"]) and p["last"]==(r["day"]!=p["day"]),"boundary flag mismatch")
    periods={}
    for period in ("day","week"):
        d=defaultdict(list)
        for r in rr:d[r[period]].append(r)
        periods[period]=[]
        for a,q in d.items():
            first=q[0];last=q[-1]; g=sum(x["open"]!=y["close"] for y,x in zip(q,q[1:]))
            periods[period].append({"anchor_ms":a,"anchor_rome":iso(a),"anchor_ny":iso(a,NY),
                "first_open_ms":first["open"],"first_open_rome":iso(first["open"]),"last_close_rome":iso(last["close"]),
                "offset_minutes":(first["open"]-a)//60000,"bars":len(q),"gaps":g,
                "first_flag":first["first"],"last_flag":last["last"],"complete_daily_observed":period=="day" and first["first"] and last["last"] and g==0,
                "start_observed":first["first"] and first["open"]-a==3600000})
    s={"bars":len(rr),"unique_open":len({r["open"] for r in rr}),"first_rome":iso(rr[0]["open"]),
        "last_rome":iso(rr[-1]["close"]),"historical_rows":sum(not r["realtime"] for r in rr),
        "realtime_rows":sum(r["realtime"] for r in rr),"observed_min_ms":min(r["observed"] for r in rr),
        "observed_max_ms":max(r["observed"] for r in rr),"first_flags":sum(r["first"] for r in rr),
        "last_flags":sum(r["last"] for r in rr),"gaps":gaps,"internal_unexplained_gaps":sum(g["classification"]!="SOURCE_SESSION_BOUNDARY_OBSERVED" for g in gaps),
        "periods":periods,"calendar_status":trace_calendar(None,0,0,[],{"kind":"NATIVE_HISTORICAL_TRACE"},0)}
    return rr,s

def moments(rows):
    out={};a={}
    with localcontext() as ctx:
        ctx.prec=80
        for r in rows:
            vals={}
            for period in ("day","week"):
                key=(period,r[period]);p=r["hlc3"];v=r["volume"]
                b=a.setdefault(key,{"anchor":r[period],"first":r["open"],"start_observed":r["first"] and r["open"]-r[period]==3600000,
                                          "n":0,"g":0,"prev":None,"vol":D(0),"pv":D(0),"p2v":D(0),"latest_obs":0,
                                          "internal_gap":False})
                if b["prev"] is not None and r["open"]!=b["prev"]:
                    b["g"]+=1
                    if not r["first"]:b["internal_gap"]=True
                b["n"]+=1;b["prev"]=r["close"];b["vol"]+=v;b["pv"]+=p*v;b["p2v"]+=p*p*v;b["latest_obs"]=max(b["latest_obs"],r["observed"])
                mu=b["pv"]/b["vol"] if b["vol"]>0 else None
                var=b["p2v"]/b["vol"]-mu*mu if mu is not None else None
                sg=max(D(0),var).sqrt() if var is not None else None
                vals[period]={**b,"vwap":mu,"sigma":sg}
            out[r["close"]]=(r,vals)
    return out

def compare(path,stage,symbol,expect,rows):
    result=[];seen=set()
    for msg in csv_rows(path):
        if not msg.startswith("R160|WIRE|"):continue
        raw=msg.split("|",2)[2];x=strict_json(raw);s=x["snapshot"];chart=x["chart"];clock=x["clock"];cfg=x["vwap_configuration"]
        e=s["bar_close_ms"];o=s["bar_open_ms"];event=s["event_id"]
        need(e not in seen and e-o==M5 and event==f"{symbol}|regular|5|{e}|profile-1|1.0.0-rc3.5","wire event identity")
        need(x["schema"]=="remura.tv.flow.science.v3.codec1" and s["version"]=="1.0.0-rc3.5" and s["symbol"]==chart["ticker_standard"]==symbol and s["profile"]=="profile-1" and s["timeframe"]=="5" and s["confirmed"] is True and s["realtime"] is True and clock["chart_session"]=="regular" and clock["exchange_timezone"]=="America/New_York" and cfg["source"]=="HLC3_CHART_VOLUME" and cfg["effective_anchor_mode"]=="Sessione simbolo","wire scope")
        need(e in rows,"wire outside trace");seen.add(e);r,vals=rows[e]
        need(r["open"]==o,"wire/trace interval")
        chart_equal=chart["hlc3"]==r["hlc3"] and chart["volume"]==r["volume"]
        for period in ("day","week"):
            w=x["vwap_"+period];z=vals[period]
            # Reuse pre-existing .157 flags/tolerance, not change eligibility.
            vf={k:float(v) if type(v) is D else v for k,v in w.items()}
            cl=classify(vf,o,e,clock["feed_"+period+"_anchor_ms"])
            metadata=(z["anchor"]==w["anchor_ms"]==clock["feed_"+period+"_anchor_ms"] and
                      z["first"]==w["first_observed_open_ms"] and z["n"]==w["bars_observed"] and
                      z["g"]==w["gap_transitions_observed"])
            comparable=z["start_observed"] and not z["internal_gap"] and z["vol"]>0 and w["valid_observed"] is True and metadata
            rec={"stage":stage,"symbol":symbol,"event":event,"period":period,"raw_sha":sha(raw.encode()),
                 "close_rome":iso(e),"trace_latest_observed_ms":z["latest_obs"],"original_sent_ms":s["sent_clock_ms"],
                 "chart_hlc3_volume_exact":chart_equal,"metadata_match":metadata,"old_coverage_reason":cl["reason"],
                 "old_strict":cl["strict"],"historical_trace_start_observed":z["start_observed"],
                 "historical_trace_internal_gap":z["internal_gap"],"comparable":comparable,
                 "science_promoted":False}
            if comparable:
                with localcontext() as ctx:
                    ctx.prec=80
                    dv=z["vwap"]-D(w["vwap"]);ds=z["sigma"]-D(w["sigma"]);dw=z["vol"]-D(w["sum_volume"])
                    vt=max(D("1e-9"),abs(D(w["vwap"]))*D("1e-10"))
                    st=max(D("1e-8"),abs(z["vwap"])*D("1e-9"))
                    wt=max(D("1e-6"),max(abs(D(w["sum_volume"])),abs(z["vol"]))*D("1e-10"))
                    rec.update(result="MATCH" if abs(dv)<=vt and abs(ds)<=st and abs(dw)<=wt else "MISMATCH",
                          vwap_residual=str(dv),sigma_residual=str(ds),volume_residual=str(dw),
                          first_open_ms=z["first"],anchor_ms=z["anchor"],bars=z["n"],gaps=z["g"])
            else:rec["result"]="UNAVAILABLE"
            result.append(rec)
    need(len(seen)==expect,"wire count")
    return result

def run(root=ROOT,private=PRIVATE):
    t=time.monotonic();files={};trace={};summ={}
    for symbol,(name,digest) in TRACE_INPUTS.items():
        p=private/name;files[name]=digest_path(p,digest)
        trace[symbol],summ[symbol]=trace_file(p,symbol)
    a,b=trace.values()
    same=len(a)==len(b) and all(all(x[k]==y[k] for k in CLOCK_FIELDS) for x,y in zip(a,b))
    need(same,"metals time/flag paths differ")
    indexed={s:moments(r) for s,r in trace.items()}
    comparisons=[]
    for stage,name,digest,symbol,n in WIRE_INPUTS:
        p=root/"private"/name;files[name]=digest_path(p,digest)
        comparisons.extend(compare(p,stage,symbol,n,indexed[symbol]))
    counts=defaultdict(Counter)
    for r in comparisons:
        key=r["symbol"]+"|"+r["period"];counts[key][r["result"]]+=1
        counts[key]["metadata_match"]+=int(r["metadata_match"])
        counts[key]["chart_exact"]+=int(r["chart_hlc3_volume_exact"])
        counts[key]["strict_original"]+=int(r["old_strict"])
    matched=[r for r in comparisons if r["result"]=="MATCH"]
    return {"stage":"R2-NEW.165","file_integrity":files,"trace":summ,"metals_time_flags_exact":same,
            "comparisons_count":len(comparisons),"matched":len(matched),
            "counts":dict(counts),"max_abs_vwap_residual":str(max((abs(D(r["vwap_residual"])) for r in matched),default=D(0))),
            "max_abs_sigma_residual":str(max((abs(D(r["sigma_residual"])) for r in matched),default=D(0))),
            "max_abs_volume_residual":str(max((abs(D(r["volume_residual"])) for r in matched),default=D(0))),
            "comparisons":comparisons,"analysis_ms":time.time_ns()//1000000,
            "limitations":["Retrospective chart data, not independent vendor/calendar evidence. No exact calendar promotion.",
                           "Trace observed clock is not original realtime knowledge or Oracle receipt. No retroactive eligibility changes.",
                           "Current week through last exported close only; first week truncated. Dec 24 close and Dec 25 not observed.",
                           "VWAP and sigma compare to raw RC3.5 snapshot on same feed; no independent truth or Delta/CVD/Footprint certification."],
            "runtime_seconds":round(time.monotonic()-t,3)}
if __name__=="__main__":
    report=run()
    raw=(json.dumps(report,indent=2,sort_keys=True)+"\n").encode()
    fd=os.open(PRIVATE/"trace-165-report.json",os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,"wb") as f:f.write(raw);f.flush();os.fsync(f.fileno())
    print(json.dumps({k:v for k,v in report.items() if k not in ("comparisons","trace","file_integrity")}))
    print("REPORT_SHA",sha(raw))
