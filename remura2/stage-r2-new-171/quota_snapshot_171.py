"""R2-NEW.171: one-shot MAIN snapshot builder. Default dry run; never arms a collector."""
import argparse, datetime as dt, hashlib, json, os, sys, tempfile
from pathlib import Path
sys.path.insert(0,"/srv/remura2/stage-r2-new-170")
import tv_combined_canary_170 as c

COUNTERS=tuple(c.LIMIT)
KEYS=COUNTERS+("d1_bytes","spool_bytes")
# MAIN identity retained in CP .167, not a credential.
SUFFIX="bcb5d9"
def require(v,reason): c.need(v,reason)
def integer(x): return type(x) is int and x>=0
def ceildiv(x,y): return (x+y-1)//y
def text(x): return type(x) is str and 8<=len(x)<=300 and x.strip() not in ("PENDING","UNVERIFIED")
def vector(x):
    require(type(x) is dict and set(x)==set(KEYS) and all(map(integer,x.values())),"vector")
    return x
def observed(x):
    require(type(x) is dict and set(x)=={"captured_ms","metrics","database_count"},"observed_fields")
    require(integer(x["captured_ms"]) and integer(x["database_count"]),"observed_value")
    require(type(x["metrics"]) is dict and set(x["metrics"])==set(KEYS),"metric_fields")
    low,high={},{}
    for k,m in x["metrics"].items():
        require(type(m) is dict and set(m)=={"value","uncertainty"} and all(map(integer,m.values())),"metric_interval")
        v,u=m["value"],m["uncertainty"]
        low[k]=max(0,v-u);high[k]=v+u
    return x["captured_ms"],low,high,x["database_count"]
def build(doc,now):
    require(type(doc) is dict and set(doc)=={"scope","account_suffix","previous","latest","peak_per_min","buffer","source_evidence","peak_evidence","buffer_evidence"},"input_fields")
    require(doc["scope"]=="REMURA MAIN" and doc["account_suffix"]==SUFFIX,"account_scope")
    require(all(text(doc[k]) for k in ("source_evidence","peak_evidence","buffer_evidence")),"unverified_evidence")
    p,pl,ph,pcount=observed(doc["previous"])
    t,tl,th,count=observed(doc["latest"])
    require(c.day(p)==c.day(t)==c.day(now) and 0<=now-t<=900000 and 300000<=t-p<=3600000,"sample_clock")
    require(all(th[k]>=pl[k] for k in COUNTERS),"counter_regression")
    # Use latest upper minus previous lower; handles rounding without optimistic subtraction.
    peak=vector(doc["peak_per_min"]);buffer=vector(doc["buffer"])
    require(all(peak[k]>=1 for k in COUNTERS),"missing_peak_bound")
    # Positive explicit buffer for counter reporting lag/traffic bursts; not a hard provider limit.
    require(all(buffer[k]>=1 for k in COUNTERS),"missing_counter_buffer")
    end=int((dt.datetime.fromtimestamp(t/1000,dt.timezone.utc).replace(hour=0,minute=0,second=0,microsecond=0)+dt.timedelta(days=1)).timestamp()*1000)
    minutes=ceildiv(end-t,60000)
    rate={k:max(peak[k],2*ceildiv(max(0,th[k]-pl[k])*60000,t-p)) for k in KEYS}
    projected={k:rate[k]*minutes+buffer[k] for k in KEYS}
    digest=hashlib.sha256(json.dumps(doc,sort_keys=True,separators=(",",":"),ensure_ascii=False).encode()).hexdigest()
    snapshot={"scope":doc["scope"],"utc_day":c.day(t),"captured_ms":t,
              "used":{k:th[k] for k in COUNTERS},"projected_remaining":{k:projected[k] for k in COUNTERS},
              "d1_bytes":th["d1_bytes"],"projected_d1_bytes":projected["d1_bytes"],
              "spool_bytes":th["spool_bytes"],"projected_spool_bytes":projected["spool_bytes"],
              "database_count":max(pcount,count),"evidence":"R2-NEW.171 owner-reviewed source/peak/buffer SHA256 "+digest}
    return snapshot,{"input_sha256":digest,"minutes_remaining":minutes,"rate_upper_per_min":rate,"rounded_upper":th,
                     "projected":projected,"model":"max(documented_peak,2*recent_upper_rate)*minutes+explicit_buffer; not hard ceiling"}
def evaluate(snapshot,now,resources):
    c.quota(snapshot,now,*resources)
    return {k:c.LIMIT[k]*4//5-snapshot["used"][k]-snapshot["projected_remaining"][k]-c.RESERVE[k] for k in COUNTERS}
def publish(root,snapshot,*,now=c.ms,resource_fn=c.resources):
    """Only explicit native owner action; no new state, credentials or scheduler."""
    c.private_dir(root)
    with c.lock(root):
        margins=evaluate(snapshot,now(),resource_fn(root))
        target=root/c.SNAP
        try:
            old=c.read_json(target)
            require(type(old.get("captured_ms")) is int and old["captured_ms"]<snapshot["captured_ms"],"stale_or_duplicate_publish")
        except FileNotFoundError: pass
        fd,name=tempfile.mkstemp(prefix=".quota-171-",dir=root)
        p=Path(name)
        try:
            with os.fdopen(fd,"w") as out:
                os.fchmod(out.fileno(),0o600)
                json.dump(snapshot,out,sort_keys=True,separators=(",",":"));out.write("\n");out.flush();os.fsync(out.fileno())
            os.replace(p,target)
            d=os.open(root,os.O_RDONLY|os.O_DIRECTORY)
            try:os.fsync(d)
            finally:os.close(d)
        finally:
            if p.exists():p.unlink()
    return margins
def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input",required=True,type=Path,help="private 0600 verified evidence JSON")
    parser.add_argument("--publish",action="store_true",help="explicitly write quota-170.json, never arm")
    a=parser.parse_args()
    try:
        snap,model=build(c.read_json(a.input),c.ms())
        margins=publish(c.ROOT,snap) if a.publish else evaluate(snap,c.ms(),c.resources(c.ROOT))
        print(json.dumps({"state":"published" if a.publish else "dry_run_pass","snapshot":snap,"projection":model,"remaining_margin":margins},sort_keys=True))
    except Exception as e:
        print(json.dumps({"state":"blocked","reason":str(e) if isinstance(e,c.Stop) else type(e).__name__}));return 1
    return 0
if __name__=="__main__":raise SystemExit(main())
