"""R2-NEW.117: read-only TV rotation space preflight. Never authorizes a live switch."""
import argparse,json,shutil,time
from contextlib import closing
from datetime import date,datetime,timezone
from pathlib import Path
from collectors import tradingview_science_v3 as v
from collectors.tradingview_science_v3_production_pull import PRODUCTION_CAP
from engine import tv_science_v3_partitions as p

VERSION="R2-NEW.117"
MIB=1024**2
MARGIN=16*MIB

def budget(*,rows,raw_bytes,day_rows,day_raw_bytes,logical_bytes,physical_bytes,free_bytes,cap=PRODUCTION_CAP,floor=v.FLOOR):
    vals=(rows,raw_bytes,day_rows,day_raw_bytes,logical_bytes,physical_bytes,free_bytes,cap,floor)
    if any(type(x) is not int or x<0 for x in vals) or not cap or day_rows>rows or day_raw_bytes>raw_bytes:
        raise ValueError("budget inputs")
    if not rows<=raw_bytes<=rows*v.MAX_BODY or not day_rows<=day_raw_bytes<=day_rows*v.MAX_BODY:
        raise ValueError("payload bounds")
    # Conservative planning allowances, NOT guaranteed SQLite/zlib upper bounds.
    # Preserve the source and assume snapshot/journal, pack and full rollback
    # can coexist. Include one page per record plus fixed overhead per phase.
    snapshot=2*max(logical_bytes,physical_bytes)+MARGIN
    pack=2*day_raw_bytes+4096*day_rows+MARGIN
    restore=2*max(logical_bytes,physical_bytes)+2*raw_bytes+4096*rows+MARGIN
    scratch=snapshot+pack+restore
    flags=[]
    if not day_rows:flags.append("no_closed_day_rows")
    if free_bytes<floor+scratch:flags.append("insufficient_estimated_headroom")
    pressure=max(logical_bytes,physical_bytes)>=cap*8//10
    return {"version":VERSION,"state":"review" if flags else "estimated_space_available",
            "flags":flags,"snapshot_allowance_bytes":snapshot,"pack_allowance_bytes":pack,
            "rollback_allowance_bytes":restore,"scratch_allowance_bytes":scratch,
            "free_bytes":free_bytes,"floor_bytes":floor,"margin_after_estimate_bytes":free_bytes-floor-scratch,
            "live_cap_bytes":cap,"live_bytes":max(logical_bytes,physical_bytes),
            "live_cap_remaining_bytes":max(0,cap-max(logical_bytes,physical_bytes)),
            "live_cap_pressure":pressure,"live_switch_authorized":False,
            "billing_verified":False,"note":"Read-only observation and conservative planning estimates, not hard upper bounds. Recheck before each phase; no reservation, rotation or deletion."}

def inspect(source,day=None,*,today=None,free_bytes=None):
    source=Path(source)
    if source.is_symlink() or not source.is_file():raise ValueError("source file")
    today=today or datetime.now(timezone.utc).date()
    cutoff=p.bounds(today.isoformat())[0]
    if day is not None:
        lo,hi=p.bounds(day)
        if hi>cutoff:raise ValueError("closed UTC days only")
    deadline=time.monotonic()+8
    with closing(p.opened(source)) as c:
        c.set_progress_handler(lambda:int(time.monotonic()>deadline),10000)
        c.execute("BEGIN")
        p.check_schema(c)
        logical_bytes=c.execute("PRAGMA page_count").fetchone()[0]*c.execute("PRAGMA page_size").fetchone()[0]
        rows,raw,bad=c.execute("SELECT count(*),coalesce(sum(raw_bytes),0),coalesce(sum(CASE WHEN typeof(raw_bytes)!='integer' OR raw_bytes<1 OR raw_bytes>? OR typeof(received_us)!='integer' OR received_us<=0 THEN 1 ELSE 0 END),0) FROM packets",(v.MAX_BODY,)).fetchone()
        if bad:raise ValueError("invalid packet size or receipt")
        if day is None:
            last=c.execute("SELECT max(received_us) FROM packets WHERE received_us<?",(cutoff,)).fetchone()[0]
            day=datetime.fromtimestamp(last/1e6,timezone.utc).date().isoformat() if last else None
        if day is None:count=dayraw=0
        else:
            lo,hi=p.bounds(day)
            count,dayraw=c.execute("SELECT count(*),coalesce(sum(raw_bytes),0) FROM packets WHERE received_us>=? AND received_us<?",(lo,hi)).fetchone()
        physical=0
        for suffix in ("","-journal","-wal","-shm"):
            path=Path(str(source)+suffix)
            if path.is_symlink():raise ValueError("sidecar symlink")
            try:physical+=path.stat().st_size
            except FileNotFoundError:
                if not suffix:raise
        c.rollback()
    result=budget(rows=rows,raw_bytes=raw,day_rows=count,day_raw_bytes=dayraw,
                  logical_bytes=logical_bytes,physical_bytes=physical,
                  free_bytes=shutil.disk_usage(source.parent).free if free_bytes is None else free_bytes)
    result.update({"utc_receipt_day":day,"rows":rows,"raw_bytes":raw,"closed_day_rows":count,
                   "closed_day_raw_bytes":dayraw,"logical_bytes":logical_bytes,"physical_bytes":physical,
                   "observed_us":time.time_ns()//1000})
    return result

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,required=True);parser.add_argument("--day")
    a=parser.parse_args()
    print(json.dumps(inspect(a.root/"private/tv-v3-production-real.sqlite",a.day),sort_keys=True))
if __name__=="__main__":main()
