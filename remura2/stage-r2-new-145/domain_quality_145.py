"""R2-NEW.145: domain availability on the exact frozen .144 sample.
Observed provider fields, never a certification of aggressor flow, coverage or trading edge.
No mutations of the archive; no release promotion or cross-feed imputation.
"""
import argparse, collections, hashlib, json, sqlite3, sys, time
from decimal import Decimal
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from engine import tv_science_v3_storage_view as sv
from engine import tv_science_v3_live_compact as a
from engine import tv_science_v3_partitions as p
from collectors import tradingview_science_v3 as v
MANIFEST_SHA="0441690af42e94fb9ad4bd5006c2da5eb9383ef1a2f0bd24bce63c31bc9eacf2"
READY="OBSERVED_READY"
PARTIAL="OBSERVED_PARTIAL"
BLOCKED="BLOCKED_QA"
MISSING="UNAVAILABLE"
ZERO="ZERO_VOLUME_OBSERVED"
def finite(x): return type(x) in (int,float,Decimal) and Decimal(str(x)).is_finite()
def positive(x): return finite(x) and x>0
def volume(x): return MISSING if not finite(x) or x<0 else ZERO if x==0 else READY
def assess(z):
    s=z["snapshot"]; q=z["delta_qa"]; c=z["cvd"]; f=s["footprint"]
    bar=s["ohlc"]; closed=s["confirmed"] is True and s["quality"]["bar_closed"] is True
    o,h,l,k=(bar[x] for x in ("open","high","low","close"))
    price=closed and all(finite(x) for x in (o,h,l,k)) and l<=min(o,k)<=max(o,k)<=h
    chartvol=volume(z["chart"]["volume"]);fpvol=volume(f["total"])
    delta=(price and q["science_eligible"] is True and q["valid"] is True and
           q["m1_count"]==5 and q["m1_valid"] is True and q["m1_m5_ohlc_match"] is True and
           q["m1_m5_volume_match"] is True and q["bound_ok"] is True and
           chartvol==READY and finite(s["delta_intrabar"]))
    er=delta and q["lookback_ready"] is True and all(finite(s[x]) for x in ("effort","signed_result_atr","efficiency"))
    segment=price and c["continuous"] is True and c["complete"] is True and finite(c["trusted_delta"]) and finite(c["segment_cvd"])
    daily=segment and c["day_valid"] is True and finite(c["daily_cvd"])
    fp=f["available"] is True and q["footprint_totals_consistent"] is True and closed and fpvol==READY and all(finite(f[x]) for x in ("buy","sell","delta"))
    fpd=fp and q["footprint_rows_scanned"] is True and q["footprint_rows_consistent"] is True
    detail=z["footprint_detail"]
    fs=READY if fpd and detail["status"]=="COMPLETE_ARRAY" and detail["total_rows"]==detail["sent_rows"]==len(detail["rows"]) else PARTIAL if fpd and detail["status"]=="PARTIAL_SIZE_LIMIT" else BLOCKED if fp else ZERO if f["available"] is True and fpvol==ZERO else MISSING
    def vw(x):
        if not closed or not positive(x["sum_volume"]) or not finite(x["vwap"]) or not finite(x["sigma"]) or x["sigma"]<0:return MISSING
        if x["valid_observed"] is not True:return BLOCKED
        return READY if x["coverage_contiguous_from_anchor"] is True and x["anchor_open_observed"] is True else PARTIAL
    return {"PRICE":READY if price else BLOCKED,"CHART_VOLUME":chartvol,
            "DELTA":READY if delta else ZERO if chartvol==ZERO else BLOCKED,
            "ER":READY if er else BLOCKED,"CVD_SEGMENT":READY if segment else BLOCKED,
            "CVD_DIVERGENCE_GATE":READY if segment and c["eligible"] is True else BLOCKED,
            "CVD_DAY":READY if daily else PARTIAL if segment else BLOCKED,
            "FP_SUMMARY":READY if fp else ZERO if f["available"] is True and fpvol==ZERO else BLOCKED if f["available"] is True else MISSING,
            "FP_DETAIL":fs,"VWAP_DAY":vw(z["vwap_day"]),"VWAP_WEEK":vw(z["vwap_week"])}
def aggregate(rows):
    out={}
    for states in rows:
        for key,val in states.items():out.setdefault(key,collections.Counter())[val]+=1
    return {k:dict(v) for k,v in out.items()}
def run(archive,manifest):
    raw=Path(manifest).read_bytes()
    if hashlib.sha256(raw).hexdigest()!=MANIFEST_SHA:raise ValueError("unexpected frozen .144 manifest")
    sample=json.loads(raw)["sample_manifest"]
    if not 1<=len(sample)<=2000 or len({x["digest"] for x in sample})!=len(sample):raise ValueError("sample bounds/duplicates")
    groups=collections.defaultdict(list); by_symbol=collections.defaultdict(list); rows=[]; start=time.monotonic();holds=[]
    i=0
    while i<len(sample):
        for attempt in range(3):
            block=[];t=time.monotonic()
            try:
                with sv.view(archive) as (conn,obj):
                    for x in sample[i:i+4]:
                        r=conn.execute((a.FULL if obj else p.SELECT)+" WHERE sha256=?",(x["digest"],)).fetchone()
                        if r is None or r[11]!=0:raise ValueError("missing/ambiguous record")
                        e=r[1].rsplit("|",5);g=[r[2],e[1],e[4],e[5],r[7]]
                        if g!=x["group"] or r[3]!=x["close_ms"]:raise ValueError("identity drift")
                        b=obj.raw(conn,r) if obj else v.restore(r[13],r[12],r[0])
                        if hashlib.sha256(b).hexdigest()!=x["digest"]:raise ValueError("raw SHA mismatch")
                        z=json.loads(b,parse_float=Decimal)
                        if (z["delta_qa"]["science_eligible"] is True)!=(r[10]==1):raise ValueError("metadata QA mismatch")
                        block.append((g,assess(z)))
                        if time.monotonic()-t>=.10:break
                break
            except sqlite3.OperationalError as ex:
                if attempt==2 or not any(k in str(ex).lower() for k in ("busy","locked")):raise
                time.sleep(.10)
            finally:holds.append(time.monotonic()-t)
        if not block:raise ValueError("empty block")
        for g,states in block:
            rows.append(states);groups[tuple(g)].append(states);by_symbol[g[0]].append(states)
        i+=len(block);time.sleep(.01)
    with sv.view(archive) as (conn,obj):
        trace={}
        for symbol in ("OANDA:XAGUSD","OANDA:XAUUSD","COMEX_DL:SI1!"):
            n,last,received=conn.execute("SELECT count(*),max(close_ms),max(received_us) FROM packets WHERE symbol=?",(symbol,)).fetchone()
            trace[symbol]={"count":n,"last_close_ms":last,"last_receipt_us":received}
        trace["archive_total"]=conn.execute("SELECT count(*) FROM packets").fetchone()[0]
    return {"version":"R2-NEW.145","manifest_sha256":MANIFEST_SHA,"sample_count":len(rows),"domains":aggregate(rows),
            "strata":[{"identity":g,"n":len(rs),"domains":aggregate(rs)} for g,rs in sorted(groups.items())],
            "by_exact_symbol":{k:{"n":len(rs),"domains":aggregate(rs)} for k,rs in sorted(by_symbol.items())},
            "live_archive_trace":trace,"performance":{"elapsed_s":round(time.monotonic()-start,3),"max_read_batch_ms":round(max(holds)*1000,3)},
            "limitations":["Frozen deterministic sample, not a population estimate or current coverage.","OBSERVED_READY means component fields and retained original gates, not independent validation, verified aggressor or signal recommendation.","No fake fill, cross-provider substitution, or production gating change."]}
if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__);cli.add_argument("--archive",required=True,type=Path);cli.add_argument("--manifest",required=True,type=Path)
    args=cli.parse_args();print(json.dumps(run(args.archive,args.manifest),indent=2))
