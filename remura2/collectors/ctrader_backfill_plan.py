"""Finite, owner-editable M1 backfill plan; no network or separate quota ledger."""
import argparse,hashlib,json,time,shutil
from datetime import datetime,timezone
from pathlib import Path
from engine.storage import Store
from collectors.ctrader_m1 import window,stamp,EXTRA_SYMBOLS,EXTRA_SOURCE,SERIES
from engine.ctrader_health import process,write_atomic

def plan_id(a,b,market="EURUSD"):
    if market=="EURUSD":return "auto-m1-"+hashlib.sha256(f"{a}:{b}".encode()).hexdigest()[:24]
    if market not in EXTRA_SYMBOLS:raise ValueError("market")
    return "auto-extra-m1-"+hashlib.sha256(f"{market}:{a}:{b}".encode()).hexdigest()[:24]

def validate_extra(plan,now):
    extra=plan.get("extra")
    if extra is None:return [],0
    if not isinstance(extra,dict) or set(extra)!={"enabled","max_jobs_per_utc_day","windows_ms"} or type(extra["enabled"]) is not bool:raise ValueError("extra plan")
    cap=extra["max_jobs_per_utc_day"]
    if type(cap) is not int or not 1<=cap<=4:raise ValueError("extra plan limit")
    windows=extra["windows_ms"]
    if not isinstance(windows,list) or len(windows)>40:raise ValueError("extra windows")
    for a,b in windows:window(a,b,now)
    w=sorted(windows)
    if any(w[i-1][1]>w[i][0] for i in range(1,len(w))):raise ValueError("extra overlap")
    return ([(n,a,b) for a,b in windows for n in EXTRA_SYMBOLS],cap) if extra["enabled"] else ([],0)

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

def schedule(store,plan,quota_cfg,health,proc,free,total,now_us,market_health=None):
    windows=validate_plan(plan,now_us//1000)
    extra,extra_cap=validate_extra(plan,now_us//1000)
    day=datetime.fromtimestamp(now_us/1e6,timezone.utc).date().isoformat()
    result={"version":"R2-NEW.076","utc_day":day,"generated_us":now_us,"planned_windows":len(windows),"planned_extra_jobs":len(extra)}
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
        extra_count=c.execute("SELECT count(*) FROM reservations WHERE provider='ctrader_history' AND day=? AND request_id LIKE 'shared-m1-auto-extra-m1-%'",(day,)).fetchone()[0]
        result.update(primary_auto_today=count,extra_auto_today=extra_count)
        primary_allowed=count<plan["max_jobs_per_utc_day"]
        extra_allowed=extra_count<extra_cap
        if not primary_allowed and not extra_allowed:return out("paused_daily_plan_limit")
        seen=0;review=0
        # Interleave two primary jobs for each auxiliary job while both have work.
        # Extra ordering is window-major, one job per market in each window.
        primary=[("EURUSD",a,b) for a,b in windows] if primary_allowed else []
        auxiliary=extra if extra_allowed else []
        candidates=(auxiliary+primary) if extra_count*2<count else (primary+auxiliary)
        extra_health_ok=isinstance(market_health,dict) and type(market_health.get("generated_us")) is int and 0<=now_us-market_health["generated_us"]<=360_000_000
        health_skipped=0
        for market,a,b in candidates:
            ident=plan_id(a,b,market)
            row=c.execute("SELECT state FROM ctrader_m1_jobs WHERE id=?",(ident,)).fetchone()
            if row:
                seen+=1;review+=row[0]!="done";continue
            # Existing completed/manual overlapping windows are not silently re-fetched.
            if c.execute("""SELECT 1 FROM ctrader_m1_jobs j LEFT JOIN ctrader_m1_job_markets m ON m.job_id=j.id
                WHERE coalesce(m.instrument,'EURUSD')=? AND start_ms<? AND end_ms>? AND state!='cancelled' LIMIT 1""",(market,b,a)).fetchone():
                seen+=1;review+=1;continue
            source="ctrader_fp_history" if market=="EURUSD" else EXTRA_SOURCE
            if c.execute("SELECT 1 FROM observations WHERE source=? AND instrument=? AND series=? AND synthetic=0 AND event_at>? AND event_at<=? LIMIT 1",(source,market,SERIES,stamp(a),stamp(b))).fetchone():
                seen+=1;review+=1;continue
            if market!="EURUSD":
                h=market_health.get("markets",{}).get(market,{}) if extra_health_ok else {}
                if h.get("state")!="streaming" or h.get("flags",["missing"]):
                    health_skipped+=1;continue
            c.execute("INSERT INTO ctrader_m1_jobs VALUES (?,?,?,?,?,'queued','')",(ident,a,b,now_us,now_us))
            if market!="EURUSD":c.execute("INSERT INTO ctrader_m1_job_markets VALUES (?,?)",(ident,market))
            return out("queued",start_ms=a,end_ms=b,job_id=ident,market=market)
        if health_skipped:return out("paused_extra_health",health_skipped=health_skipped,review_windows=review,seen_windows=seen)
        if not primary_allowed or (extra and not extra_allowed):return out("paused_daily_plan_limit",review_windows=review,seen_windows=seen)
        return out("plan_exhausted",review_windows=review,seen_windows=seen)

def main():
    p=argparse.ArgumentParser();p.add_argument("--root",type=Path,required=True);a=p.parse_args()
    root=a.root;db=root/"data/remura.sqlite";now=time.time_ns()//1000
    plan=json.loads((root/"config/ctrader-backfill-plan.json").read_text())
    cfg=json.loads((root/"config/quotas.json").read_text())
    health=json.loads((root/"private/ctrader-health-v1.json").read_text())
    total=sum(p.stat().st_size for p in (db,Path(str(db)+"-wal"),Path(str(db)+"-shm")) if p.exists())
    try:market_health=json.loads((root/"private/ctrader-market-health-v1.json").read_text())
    except (OSError,ValueError):market_health=None
    result=schedule(Store(db),plan,cfg,health,process(),shutil.disk_usage(db.parent).free,total,now,market_health)
    write_atomic(root/"private/ctrader-backfill-status.json",result)
    print(json.dumps(result,sort_keys=True))
if __name__=="__main__":main()
