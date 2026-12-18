"""Finite, owner-editable M1 backfill plan; no network or separate quota ledger."""
import argparse,hashlib,json,time,shutil
from datetime import datetime,timezone
from pathlib import Path
from engine.storage import Store
from collectors.ctrader_m1 import window,stamp
from engine.ctrader_health import process,write_atomic

def plan_id(a,b):
    return "auto-m1-"+hashlib.sha256(f"{a}:{b}".encode()).hexdigest()[:24]

def validate_plan(plan,now):
    if plan.get("version")!=1 or type(plan.get("enabled")) is not bool:raise ValueError("plan format")
    daily=plan["max_jobs_per_utc_day"];reserve=plan["reserve_history_units"]
    if type(daily) is not int or not 1<=daily<=12 or type(reserve) is not int or not 0<=reserve<=20:raise ValueError("plan limit")
    windows=plan["windows_ms"]
    if not isinstance(windows,list) or len(windows)>100:raise ValueError("plan windows")
    for a,b in windows:window(a,b,now)
    w=sorted(windows)
    if any(w[i-1][1]>w[i][0] for i in range(1,len(w))):raise ValueError("overlapping plan")
    return windows

def schedule(store,plan,quota_cfg,health,proc,free,total,now_us):
    windows=validate_plan(plan,now_us//1000)
    day=datetime.fromtimestamp(now_us/1e6,timezone.utc).date().isoformat()
    result={"version":"R2-NEW.019","utc_day":day,"generated_us":now_us,"planned_windows":len(windows)}
    def out(state,**kw):return {**result,"state":state,**kw}
    if not plan["enabled"]:return out("disabled")
    entry=quota_cfg.get("live_providers",{}).get("ctrader_history",{})
    cap=entry.get("daily_units")
    if quota_cfg.get("mode")!="configured_live" or entry.get("window")!="UTC calendar day" or type(cap) is not int or cap<0:raise ValueError("quota config")
    with store.connect() as c:
        c.execute("BEGIN IMMEDIATE")
        row=c.execute("SELECT used,cap FROM budgets WHERE provider='ctrader_history' AND day=?",(day,)).fetchone()
        used,stored=row or (0,cap)
        if stored!=cap:return out("paused_quota_config_mismatch")
        result["history_reserved"]=used;result["history_cap"]=cap
        if cap-used<=plan["reserve_history_units"]:return out("paused_quota")
        if free<12*1024**3 or total>=4*1024**3:return out("paused_storage")
        if proc.get("ActiveState")!="active" or proc.get("SubState")!="running":return out("paused_live")
        age=now_us-health.get("generated_us",0)
        if not 0<=age<=360_000_000 or set(health.get("flags",["missing"]))-{"quota_headroom_review"}:return out("paused_health")
        if health.get("diagnostics",{}).get("session_outcome")!="streaming":return out("paused_health")
        for table in ("ctrader_m1_jobs","ctrader_tick_jobs"):
            if c.execute(f"SELECT 1 FROM {table} WHERE state IN ('queued','inflight') LIMIT 1").fetchone():return out("paused_queue_busy")
        count=c.execute("SELECT count(*) FROM reservations WHERE provider='ctrader_history' AND day=? AND request_id LIKE 'shared-m1-auto-m1-%'",(day,)).fetchone()[0]
        if count>=plan["max_jobs_per_utc_day"]:return out("paused_daily_plan_limit")
        seen=0;review=0
        for a,b in windows:
            ident=plan_id(a,b)
            row=c.execute("SELECT state FROM ctrader_m1_jobs WHERE id=?",(ident,)).fetchone()
            if row:
                seen+=1;review+=row[0]!="done";continue
            # Existing completed/manual overlapping windows are not silently re-fetched.
            if c.execute("SELECT 1 FROM ctrader_m1_jobs j WHERE start_ms<? AND end_ms>? AND state!='cancelled' AND NOT EXISTS (SELECT 1 FROM ctrader_m1_job_markets m WHERE m.job_id=j.id) LIMIT 1",(b,a)).fetchone():
                seen+=1;review+=1;continue
            if c.execute("SELECT 1 FROM observations WHERE source='ctrader_fp_history' AND instrument='EURUSD' AND series='ohlcv_m1' AND synthetic=0 AND event_at>? AND event_at<=? LIMIT 1",(stamp(a),stamp(b))).fetchone():
                seen+=1;review+=1;continue
            c.execute("INSERT INTO ctrader_m1_jobs VALUES (?,?,?,?,?,'queued','')",(ident,a,b,now_us,now_us))
            return out("queued",start_ms=a,end_ms=b,job_id=ident)
        return out("plan_exhausted",review_windows=review,seen_windows=seen)

def main():
    p=argparse.ArgumentParser();p.add_argument("--root",type=Path,required=True);a=p.parse_args()
    root=a.root;db=root/"data/remura.sqlite";now=time.time_ns()//1000
    plan=json.loads((root/"config/ctrader-backfill-plan.json").read_text())
    cfg=json.loads((root/"config/quotas.json").read_text())
    health=json.loads((root/"private/ctrader-health-v1.json").read_text())
    total=sum(p.stat().st_size for p in (db,Path(str(db)+"-wal"),Path(str(db)+"-shm")) if p.exists())
    result=schedule(Store(db),plan,cfg,health,process(),shutil.disk_usage(db.parent).free,total,now)
    write_atomic(root/"private/ctrader-backfill-status.json",result)
    print(json.dumps(result,sort_keys=True))
if __name__=="__main__":main()
