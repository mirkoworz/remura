"""A-R2-NEW.007: COT cadence, quote outcomes and prospective capture."""
import argparse,bisect,hashlib,json,math,os,sqlite3,tempfile,time
from collections import Counter,defaultdict
from contextlib import closing
from datetime import datetime,timezone,date,timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
from fusion_science import build,dt,us,WIDTH,FREEZE,quote_cost,MAX_ROWS
from cot_science import select_asof,features,utc
from depth_science import ro,spot_samples,TTL,SECOND
from microstructure import union_us

VERSION="A-R2-NEW.007"
TRANSITION=date(2026,12,14)
OLD_LAST=date(2026,12,8)
HORIZONS=(1,4,24)
LATENCY=SECOND
MIN_COVERAGE=.8

def expected_previous(day):
    if day<TRANSITION:return day-timedelta(days=7) if day.weekday()==1 else None
    if day==TRANSITION:return OLD_LAST
    if day.weekday()==0:return day-timedelta(days=5)
    if day.weekday()==2:return day-timedelta(days=2)
    return None

def next_release_due(day,cutoff):
    # Only ordinary next dates; official 2026 year-end schedule is exceptional.
    # After an unverified holiday gap abstain rather than assume publication.
    if day<TRANSITION:return False
    if day==date(2026,12,21):
        next_release=date(2026,12,30)
    elif day==date(2026,12,28):
        next_release=date(2027,1,4)
    else:
        next_release=day+timedelta(days=4 if day.weekday()==0 else 7)
    local=cutoff.astimezone(ZoneInfo("America/New_York"))
    return (local.date(),local.hour,local.minute)>=(next_release,15,30)

def cot_v2(rows,t):
    cutoff=dt(t-1)
    group=select_asof(rows,cutoff).get(("cot_tff","099741"),[])
    if not group:return None
    r=group[-1];day=r["event"].date()
    if (cutoff.date()-day).days>14 or len(group)<2 or next_release_due(day,cutoff):return None
    p=group[-2];prev=p["event"].date()
    if expected_previous(day)!=prev:return None
    span=(day-prev).days
    out=dict(report_date=str(day),previous_report_date=str(prev),revision=r["revision"],
             available_at=r["available"].isoformat(),received_at=r["received"].isoformat(),
             interval_days=span,cadence="semiweekly" if day>=TRANSITION else "weekly",
             oi_delta_pct_per_day=100*(r["oi"]/p["oi"]-1)/span)
    for k,c in (("asset","asset_manager"),("leveraged","leveraged_money")):
        v=r["positions"][c]["net_oi"];old=p["positions"][c]["net_oi"]
        out[k+"_net_oi"]=v
        out[k+"_delta_pp_per_day"]=100*(v-old)/span
    return out

def fusion_v2(spot,cot,start,end):
    rows=build(spot,[],start,end)
    gates=sorted({max(us(r[i]) for i in (2,3,4)) for r in cot})
    cache={}
    by_window=defaultdict(set)
    for raw in spot:by_window[raw[2]//WIDTH*WIDTH].add(raw[0])
    for r in rows:
        ids=by_window[r["start_us"]]
        r["feature_session"]=next(iter(ids)) if len(ids)==1 else None
        t=r["end_us"];key=(bisect.bisect_left(gates,t),dt(t-1).date(),dt(t-1).astimezone(ZoneInfo("America/New_York")).time().isoformat() >= "15:30:00")
        if key not in cache:cache[key]=cot_v2(cot,t)
        r["cot"]=cache[key];r["common"]=r["price"] is not None and r["micro"] is not None and r["cot"] is not None
    return rows

def inputs(c,start,end):
    spot=c.execute("""SELECT t.session,t.seq,t.received_us,t.source_ms,t.timestamp_state,
      t.bid_1e5,t.ask_1e5,t.pre_ack FROM ctrader_ticks t JOIN ctrader_sessions s ON t.session=s.session
      WHERE s.source='ctrader_fp_live' AND s.instrument='EURUSD' AND t.received_us>=?
      AND t.received_us<? ORDER BY t.session,t.seq LIMIT ?""",(start-60*SECOND,end,MAX_ROWS+1)).fetchall()
    cot=c.execute("""SELECT instrument,series,event_at,available_at,received_at,revision,payload FROM observations
      WHERE source='cftc' AND synthetic=0 AND series='cot_tff' AND instrument='099741' LIMIT 50001""").fetchall()
    if len(spot)>MAX_ROWS or len(cot)>50000:raise ValueError("input cap")
    return spot,cot

def timeline(rows):
    by=defaultdict(list)
    for r in rows:by[r[0]].append(r)
    result=[]
    for sid,rr in by.items():
        for s in spot_samples(rr):
            result.append((s[0],sid,*s[1:]))
    result.sort(key=lambda x:x[0])
    return result

def endpoint(samples,times,target,cutoff):
    if cutoff<=target+TTL:return None,"pending"
    i=bisect.bisect_right(times,target)
    while i<len(times) and times[i]<=target+TTL and times[i]<cutoff:
        t,sid,reason,mid,spread,br,old=samples[i]
        tied=(i>0 and times[i-1]==t) or (i+1<len(times) and times[i+1]==t)
        if not tied and reason=="valid" and not br and old is not None and t-old<=TTL:
            if (mid-spread)%2:raise ValueError("noninteger quote")
            return i,"ok"
        i+=1
    return None,"no_valid_quote"

def outcome(samples,times,decision,horizon,cutoff,include_values=False,feature_session=None):
    if horizon not in HORIZONS:raise ValueError("horizon")
    i,status=endpoint(samples,times,decision+LATENCY,cutoff)
    if i is None:return {"status":"entry_"+status}
    entry=samples[i]
    if feature_session is not None and entry[1]!=feature_session:return {"status":"entry_session_changed"}
    j,status=endpoint(samples,times,entry[0]+horizon*3600*SECOND,cutoff)
    if j is None:return {"status":"exit_"+status}
    exit=samples[j];path=samples[i:j+1]
    if any(x[1]!=entry[1] or x[5] for x in path):return {"status":"path_session_or_break"}
    if any(x[2]!="valid" or x[6] is None for x in path):return {"status":"path_invalid"}
    intervals=[(a[0],min(b[0],a[6]+TTL)) for a,b in zip(path,path[1:])]
    coverage=union_us(intervals)/(exit[0]-entry[0])
    if coverage<MIN_COVERAGE:return {"status":"path_coverage"}
    result=dict(status="ok",entry_us=entry[0],exit_us=exit[0],coverage=coverage)
    if include_values:
        e=((entry[3]-entry[4])//2,(entry[3]+entry[4])//2)
        x=((exit[3]-exit[4])//2,(exit[3]+exit[4])//2)
        result["direction"]=(exit[3]>entry[3])-(exit[3]<entry[3])
        result["cost_scenarios"]={f"{c}/{s}":quote_cost(e,x,c,s) for c in (0,.7,1.4) for s in (0,.2,.5)}
    return result

def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()

def write_once(path,obj):
    path=Path(path)
    fd,tmp=tempfile.mkstemp(prefix=".capture-",dir=path.parent)
    try:
        with os.fdopen(fd,"w") as f:
            json.dump(obj,f,sort_keys=True,separators=(",",":"),allow_nan=False);f.flush();os.fsync(f.fileno())
        os.link(tmp,path)
    finally:os.unlink(tmp)

def capture(root,clock=None):
    """Manual invocation near M15 close; never backdate or overwrite."""
    clock=clock or (lambda:time.time_ns()//1000)
    root=Path(root);begin=clock();decision=begin//WIDTH*WIDTH
    if decision<us(FREEZE) or begin>=decision+LATENCY:return {"status":"outside_capture_window"}
    with closing(ro(root/"data/remura.sqlite")) as c:
        spot,cot=inputs(c,decision-2*WIDTH,decision)
    row=fusion_v2(spot,cot,decision-2*WIDTH,decision)[-1]
    # Hash only eligible source COT rows, not later revisions.
    eligible=[r for r in cot if all(us(r[i])<decision for i in (2,3,4))]
    inputs_hash=digest([spot,sorted(eligible)])
    module_hashes={n:hashlib.sha256((Path(__file__).parent/n).read_bytes()).hexdigest()
       for n in ("outcome_science.py","fusion_science.py","cot_science.py","microstructure.py","depth_science.py","causal_bars.py","OUTCOME-PROTOCOL-v2.md")}
    observed=clock()
    if not begin<=observed<decision+LATENCY:return {"status":"late_capture"}
    record=dict(version=VERSION,decision_us=decision,read_started_us=begin,
                observed_us=observed,features=row,input_sha256=inputs_hash,modules=module_hashes)
    record["sha256"]=digest(record)
    folder=root/"private"/"science-capture-v2";folder.mkdir(mode=0o700,exist_ok=True)
    if folder.is_symlink() or folder.stat().st_mode&0o077:raise ValueError("capture directory private")
    path=folder/(str(decision)+".json")
    try:write_once(path,record)
    except FileExistsError:return {"status":"already_captured"}
    completed=clock()
    receipt=dict(decision_us=decision,record_sha256=record["sha256"],write_completed_us=completed,
                 on_time=begin<=observed<=completed<decision+LATENCY)
    write_once(folder/(str(decision)+".receipt.json"),receipt)
    return {"status":"captured" if receipt["on_time"] else "late_write","decision_us":decision,
            "common":row["common"],"observed_us":observed,"write_completed_us":completed}

def diagnostic(root,hours=48,cutoff=None):
    if type(hours) is not int or not 1<=hours<=48:raise ValueError("hours")
    cutoff=cutoff or time.time_ns()//1000
    end=cutoff//WIDTH*WIDTH;start=end-hours*3600*SECOND
    with closing(ro(Path(root)/"data/remura.sqlite")) as c:spot,cot=inputs(c,start,cutoff)
    rows=fusion_v2(spot,cot,start,end)
    ss=timeline(spot);times=[x[0] for x in ss]
    common=[r for r in rows if r["common"]]
    result={}
    for h in HORIZONS:
        result[str(h)]=dict(Counter(outcome(ss,times,r["end_us"],h,cutoff,feature_session=r["feature_session"])["status"] for r in common))
    return dict(version=VERSION,cutoff_us=cutoff,start_us=start,end_us=end,
                windows=len(rows),common=len(common),cot_eligible=sum(r["cot"] is not None for r in rows),
                common_cot_dates=sorted({r["cot"]["report_date"] for r in common}),
                prospective_candidates=sum(r["prospective"] for r in common),
                statuses=result,real_direction_or_pnl_calculated=False,edge_validated=False,
                prospective_ledger_used=False,scope="historical_pipeline_diagnostics_only")

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("root");p.add_argument("--capture",action="store_true")
    a=p.parse_args();print(json.dumps(capture(a.root) if a.capture else diagnostic(a.root),indent=2))
