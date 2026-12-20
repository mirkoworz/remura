"""R2-NEW.012: private operational monitoring; no network or market writes."""
import argparse, json, os, shutil, sqlite3, subprocess, tempfile, time
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

VERSION = "R2-NEW.012"
WINDOW = 300_000_000
LIMIT = 50000
STALE = 60
GIB = 1024**3

def snapshot(db, now_us):
    with closing(sqlite3.connect(Path(db).resolve(strict=True).as_uri()+"?mode=ro", uri=True, timeout=3)) as c:
        c.execute("PRAGMA query_only=ON")
        c.execute("BEGIN")
        sessions=c.execute("""SELECT session,outcome,subscribed_us FROM ctrader_sessions
            WHERE source='ctrader_fp_live' AND instrument='EURUSD'
            ORDER BY started_us DESC,session DESC LIMIT 1""").fetchone()
        day=datetime.fromtimestamp(now_us/1e6,timezone.utc).date().isoformat()
        budgets=dict((p,{"used":u,"cap":cap}) for p,u,cap in c.execute(
            "SELECT provider,used,cap FROM budgets WHERE day=? AND provider LIKE 'ctrader_%'",(day,)))
        rows=c.execute("""SELECT t.received_us,t.seq,t.bid_1e5 IS NOT NULL,t.ask_1e5 IS NOT NULL,
            t.timestamp_state FROM ctrader_ticks t WHERE t.session=? AND t.pre_ack=0
            AND t.received_us>? AND t.received_us<=? ORDER BY t.received_us DESC,t.seq DESC LIMIT ?""",
            (sessions[0] if sessions else "",now_us-WINDOW,now_us,LIMIT+1)).fetchall()
        trunc=len(rows)>LIMIT
        rows=rows[:LIMIT]
        ages={}
        for name,idx in (("event",None),("bid",2),("ask",3)):
            stamp=next((r[0] for r in rows if idx is None or r[idx]),None)
            ages[name]=None if stamp is None else round((now_us-stamp)/1e6,3)
        gaps=[a[0]-b[0] for a,b in zip(rows,rows[1:])]
        return {"session_outcome":sessions[1] if sessions else None,
            "window_seconds":300,"events_in_sample":len(rows),"sample_truncated":trunc,
            "age_seconds":ages,"receive_gaps_over_60s":sum(g>60_000_000 for g in gaps),
            "timestamp_not_plausible":sum(r[4]!="plausible_ms" for r in rows),
            "quota_utc_day":day,"quota_reserved":budgets}

def quota_view(reserved, config):
    result=dict(reserved)
    for name,entry in config["live_providers"].items():
        if name.startswith("ctrader_"):
            result.setdefault(name,{"used":0,"cap":entry["daily_units"]})
    return result

def process():
    out=subprocess.check_output(["systemctl","show","remura2-ctrader-live.service",
        "-p","ActiveState,SubState,NRestarts,MemoryCurrent,CPUUsageNSec"],text=True,timeout=5)
    return dict(line.split("=",1) for line in out.splitlines() if "=" in line)

def assess(data, proc, size, free):
    flags=[]
    if proc.get("ActiveState")!="active" or proc.get("SubState")!="running":flags.append("collector_not_running")
    if data["session_outcome"]!="streaming":flags.append("no_streaming_session")
    for side,age in data["age_seconds"].items():
        if age is None or age>STALE:flags.append(side+"_freshness_review")
    if data["receive_gaps_over_60s"]:flags.append("receive_gap_review")
    if data["timestamp_not_plausible"]:flags.append("timestamp_review")
    if data["sample_truncated"]:flags.append("sample_truncated")
    if size>=4*GIB or free<12*GIB:flags.append("storage_headroom_review")
    if any(v["used"]>=.8*v["cap"] for v in data["quota_reserved"].values()):flags.append("quota_headroom_review")
    return flags

def write_atomic(path,data):
    fd,tmp=tempfile.mkstemp(prefix=".ctrader-health-",dir=path.parent)
    try:
        with os.fdopen(fd,"w") as f:
            json.dump(data,f,indent=2,sort_keys=True,allow_nan=False);f.write("\n")
            f.flush();os.fsync(f.fileno())
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)

def main():
    p=argparse.ArgumentParser();p.add_argument("--root",type=Path,required=True);a=p.parse_args()
    db=a.root/"data/remura.sqlite";path=a.root/"private/ctrader-health-v1.json"
    now=time.time_ns()//1000
    data=snapshot(db,now);proc=process()
    data["quota_reserved"]=quota_view(data["quota_reserved"],json.loads((a.root/"config/quotas.json").read_text()))
    sizes={}
    for suffix in ("","-wal","-shm"):
        try:sizes[suffix or "db"]=Path(str(db)+suffix).stat().st_size
        except FileNotFoundError:sizes[suffix or "db"]=0
    free=shutil.disk_usage(db.parent).free
    prev=None
    try:
        with path.open() as f:prev=json.load(f)
    except (FileNotFoundError,ValueError):pass
    delta=None
    if isinstance(prev,dict) and prev.get("version")==VERSION and isinstance(prev.get("generated_us"),int) and isinstance(prev.get("storage",{}).get("db_bytes"),int) and now>prev["generated_us"]:
        delta={"elapsed_seconds":(now-prev["generated_us"])/1e6,"db_bytes_change":sizes["db"]-prev["storage"]["db_bytes"]}
    flags=assess(data,proc,sum(sizes.values()),free)
    report={"version":VERSION,"generated_us":now,"generated_at":datetime.fromtimestamp(now/1e6,timezone.utc).isoformat(),
        "status":"review" if flags else "observed_recently","flags":flags,"process":proc,
        "storage":{"db_bytes":sizes["db"],"total_bytes":sum(sizes.values()),"free_bytes":free,"previous_sample_change":delta},
        "diagnostics":data,"note":"Private diagnostic only; quiet market and closure can cause stale flags. No completeness or clock accuracy guarantee. No market prices or automated restart."}
    write_atomic(path,report)
    print("ctrader health:",report["status"])
    from engine.ctrader_archive_health_runtime import run_if_configured
    if run_if_configured(a.root,time.time_ns()//1000,proc):
        print("ctrader archive health: written (native)")
        return
    # Independent depth report; do not change the existing backfill health contract.
    try:
        from engine.ctrader_depth_health import report as depth_report
        target=a.root/"private/ctrader-depth-health-v1.json"
        previous=None
        try:previous=json.loads(target.read_text())
        except (OSError,ValueError):pass
        write_atomic(target,depth_report(a.root,time.time_ns()//1000,previous,proc))
        print("ctrader depth health: written")
    except (OSError,ValueError,KeyError,TypeError,sqlite3.Error) as exc:
        print("ctrader depth health: diagnostic error",type(exc).__name__)

    # Independent resource diagnostics, no change to planner health flags.
    try:
        from engine.remura_capacity import report as capacity_report
        target=a.root/"private/remura-capacity-v1.json"
        previous=None
        try:previous=json.loads(target.read_text())
        except (OSError,ValueError):pass
        write_atomic(target,capacity_report(a.root,time.time_ns()//1000,previous,proc))
        print("remura capacity: written")
    except (OSError,ValueError,KeyError,TypeError,sqlite3.Error) as exc:
        print("remura capacity: diagnostic error",type(exc).__name__)

    # Per-market diagnostics share the existing health timer, not the live reader.
    try:
        from engine.ctrader_market_health import report as market_report
        target=a.root/"private/ctrader-market-health-v1.json"
        previous=None
        try:previous=json.loads(target.read_text())
        except (OSError,ValueError):pass
        write_atomic(target,market_report(a.root,time.time_ns()//1000,previous,proc))
        print("ctrader market health: written")
    except (OSError,ValueError,KeyError,TypeError,sqlite3.Error) as exc:
        print("ctrader market health: diagnostic error",type(exc).__name__)

if __name__=="__main__":main()
