"""R2-NEW.079: read-only, symbol-specific Science v3 numerical audit."""
import argparse
import collections
import json
import math
import sqlite3
import shutil
import statistics
from contextlib import closing
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
from collectors import tradingview_science_v3 as v

from collectors.tradingview_science_v3_production_pull import COHORTS, cohort_packet, PRODUCTION_CAP

VERSION = "R2-NEW.084"
MODE = "PRODUCTION_INTERCLASS"
DB = Path("/srv/remura2/private/tv-v3-production-real.sqlite")

def num(x):
    return type(x) in (int,float) and math.isfinite(x)

def near(a,b,tol=1e-8):
    return num(a) and num(b) and abs(a-b)<=tol

def audit_payload(x):
    s=x["snapshot"]; q=x["delta_qa"]; ch=x["chart"]; rows=x["m1"]["rows"]
    complete=len(rows)==5 and s["bar_close_ms"]-s["bar_open_ms"]==300000
    if complete:
        for i,r in enumerate(rows):
            complete=complete and r[0]==s["bar_open_ms"]+i*60000 and r[1]==r[0]+60000 and all(num(z) for z in r[2:]) and r[3]>=max(r[2],r[5]) and r[4]<=min(r[2],r[5]) and r[6]>=0
    ohlc=volume=None
    if complete:
        agg=(rows[0][2],max(r[3] for r in rows),min(r[4] for r in rows),rows[-1][5])
        ohlc=all(near(a,s["ohlc"][k],ch["mintick"]*0.5) for a,k in zip(agg,("open","high","low","close")))
        total=sum(r[6] for r in rows); vol=ch["volume"]
        volume=near(total,vol,max(1e-6,max(abs(vol),total)*1e-6)) if num(vol) else False
    f=x["footprint_detail"]; summary=s["footprint"]
    fp=None
    if f["status"]=="COMPLETE_ARRAY":
        rs=f["rows"]
        fp=all(all(num(z) for z in r[:6]) and r[2]>=0 and r[3]>=0 and r[1]>r[0] and near(r[2]-r[3],r[4]) and near(r[2]+r[3],r[5]) for r in rs)
        fp=fp and all(near(sum(r[i] for r in rs),summary.get(k),max(1e-6,abs(summary[k])*1e-6) if num(summary.get(k)) else 1e-6) for i,k in ((2,"buy"),(3,"sell"),(4,"delta"),(5,"total")))
    c=x["cvd"]
    cvd_consistent=not c["eligible"] or (num(c["trusted_delta"]) and q["science_eligible"] is True)
    def bands(w):
        if not w["valid_observed"]: return None
        a=w["vwap"]; b=w["sigma"]
        if not num(a) or not num(b) or b<0:return False
        return all(near(w.get("upper"+str(i)),a+i*b) and near(w.get("lower"+str(i)),a-i*b) for i in (1,2,3))
    return {"m1_complete":complete,"m1_ohlc_match":ohlc,"m1_volume_match":volume,"ohlc_flag_agrees":ohlc==q["m1_m5_ohlc_match"] if ohlc is not None else None,"volume_flag_agrees":volume==q["m1_m5_volume_match"] if volume is not None else None,"footprint_totals_match":fp,"cvd_eligible_consistent":cvd_consistent,"vwap_day_bands_match":bands(x["vwap_day"]),"vwap_week_bands_match":bands(x["vwap_week"]),"vwap_week_full_coverage":x["vwap_week"]["coverage_contiguous_from_anchor"],"science_claim":q["science_eligible"],"reason":q["reason"]}

def report(path=DB,limit=288,symbol="FX:EURUSD"):
    from engine.tv_science_v3_lifecycle_130 import marker
    if marker(path)=="compact":
        from engine.tv_science_v3_storage_view import audit_symbol
        return audit_symbol(path,symbol,limit)
    if symbol not in COHORTS[MODE]:raise ValueError("unapproved market")
    if not 1<=limit<=2016:raise ValueError("sample limit")
    with closing(sqlite3.connect(Path(path).resolve().as_uri()+"?mode=ro",uri=True)) as c:
        c.execute("PRAGMA query_only=ON")
        c.execute("BEGIN")
        total=c.execute("SELECT count(*) FROM packets WHERE symbol=?",(symbol,)).fetchone()[0]
        rows=c.execute("SELECT sha256,compressed,raw_bytes,close_ms,sent_ms,received_us,identity_conflict,config_sha256 FROM packets WHERE symbol=? ORDER BY close_ms DESC,sha256 LIMIT ?",(symbol,limit)).fetchall()[::-1]
    return summarize(symbol,total,rows,lambda row:(v.restore(row[1],row[2],row[0]),len(row[1])))

def summarize(symbol,total,rows,resolve,*,measure_packed=True):
    """Common numerical audit: payload resolution is separate from scientific rules."""
    counters=collections.defaultdict(collections.Counter); reasons=collections.Counter(); schemas=collections.Counter(); delays=[]; bar_delays=[]; config=set(); failures=0; raw_size=packed_size=0
    for digest,blob,n,close,sent,received,conflict,cfg in rows:
        try:
            raw,packed=resolve((digest,blob,n,close,sent,received,conflict,cfg)); m=cohort_packet(raw,MODE); x=json.loads(raw)
            if (m.symbol!=symbol or m.close_ms!=close or m.sent_ms!=sent or m.config_sha!=cfg
                    or abs(received-close*1000)>86400000000):
                raise ValueError("archive metadata mismatch")
            schemas[m.schema]+=1
            if cfg:config.add(cfg)
            raw_size+=n
            if measure_packed:packed_size+=packed
            if sent is not None:delays.append(received/1000-sent)
            bar_delays.append(received/1000-close)
            if m.schema==v.SCHEMA:
                q=audit_payload(x);reasons[q.pop("reason")]+=1
                for k,val in q.items():counters[k]["yes" if val is True else "no" if val is False else "unknown"]+=1
        except (ValueError,TypeError,KeyError,IndexError,OverflowError,v.Reject,v.zlib.error):failures+=1
    closes=sorted(set(r[3] for r in rows));gaps=[b-a for a,b in zip(closes,closes[1:])]
    stamp=lambda ms:datetime.fromtimestamp(ms/1000,ZoneInfo("Europe/Rome")).isoformat()
    return {"version":VERSION,"symbol":symbol,"generated_italy":datetime.now(ZoneInfo("Europe/Rome")).isoformat(),"archive_count":total,"sample_count":len(rows),"sample_first_close":stamp(closes[0]) if closes else None,"sample_last_close":stamp(closes[-1]) if closes else None,"sample_gap_transitions":sum(g!=300000 for g in gaps),"sample_identity_conflicts":sum(r[6] for r in rows),"sample_integrity_or_audit_failures":failures,"schema_counts":dict(schemas),"configuration_count":len(config),"raw_bytes":raw_size,"compressed_bytes":packed_size if measure_packed else None,"edge_delay_ms_median":statistics.median(delays) if delays else None,"edge_delay_ms_max":max(delays) if delays else None,"bar_to_edge_ms_median":statistics.median(bar_delays) if bar_delays else None,"bar_to_edge_ms_max":max(bar_delays) if bar_delays else None,"feed_class":"delayed" if symbol.split(":",1)[0].endswith("_DL") else "alternate_venue" if symbol=="BATS:QQQ" else "not_certified_realtime","checks":{k:dict(z) for k,z in counters.items()},"reasons":dict(reasons),"note":"Internal consistency only; no external feed parity, historical anchor reconstruction or trading edge established. Gaps include possible market closures."}

def capacity_report(size,markets,free,cap=PRODUCTION_CAP):
    """Planning scenarios, never an assertion of provider throughput or future size."""
    count=sum(x["archive_count"] for x in markets)
    active=sum(x["archive_count"]>0 for x in markets)
    avg=math.ceil(size/count) if count else None
    samples=[x["compressed_bytes"]/x["sample_count"] for x in markets if x["sample_count"] and x["compressed_bytes"] is not None]
    planning=2*max(avg,math.ceil(max(samples,default=0))) if avg else None
    review_limit=cap*4//5
    usable=max(0,min(review_limit-size,free-12*1024**3))
    scenarios=[]
    for n in (4,10,48):
        messages=n*288
        daily=messages*planning if planning else None
        scenarios.append({"markets":n,"max_m5_packets_day":messages,
            "observed_size_projection_bytes_day":messages*avg if avg else None,
            "planning_bytes_day":daily,
            "days_until_review_estimate":round(usable/daily,1) if daily else None,
            "worker_requests_day_conservative":messages+2*3*1440,
            "d1_writes_day_lab_projection":3*messages})
    return {"actual_packets":count,"actual_feed_count":active,
            "archive_mean_bytes_per_packet":avg,"planning_bytes_per_packet":planning,
            "disk_free_bytes":free,"review_limit_bytes":review_limit,"usable_before_review_bytes":usable,
            "scenarios":scenarios,"note":"Assumes 288 bars per market per UTC day, twice observed archive density or sampled compressed mean; estimates only, excludes other workloads and retries; no automatic deletion."}

def cohort_report(path=DB,limit=288):
    rows = [report(path, limit, symbol) for symbol in COHORTS[MODE]]
    from engine.tv_science_v3_lifecycle_130 import marker,extras
    from engine.tv_science_v3_storage_view import read_storage
    from engine.tv_science_v3_live_compact import TOTAL_CAP
    mode=marker(path)
    if mode=="compact":
        data=read_storage(path,extras(path))
        size=data["guard_bytes"];cap=TOTAL_CAP
        return {"version":VERSION,"storage_mode":mode,"archive_bytes":size,"cap_bytes":cap,
                "storage_review":size*5>=cap*4 or data["ledger_bytes"]*5>=PRODUCTION_CAP*4,
                "capacity":capacity_report(size,rows,data["free_bytes"],cap),
                "markets":rows,"storage":data}
    size = Path(path).stat().st_size
    return {"version": VERSION, "archive_bytes": size, "cap_bytes": PRODUCTION_CAP,
            "storage_review": size * 5 >= PRODUCTION_CAP * 4,
            "capacity":capacity_report(size,rows,shutil.disk_usage(Path(path).parent).free),
            "markets": rows}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--db",type=Path,default=DB);p.add_argument("--limit",type=int,default=288);group=p.add_mutually_exclusive_group()
    group.add_argument("--symbol",choices=tuple(COHORTS[MODE]),default="FX:EURUSD")
    group.add_argument("--all",action="store_true")
    a=p.parse_args()
    result=cohort_report(a.db,a.limit) if a.all else report(a.db,a.limit,a.symbol)
    print(json.dumps(result,ensure_ascii=False,sort_keys=True))
if __name__=="__main__":main()
