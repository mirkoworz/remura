"""R2-NEW.027: bounded private resource monitoring; no network, writes to market DB or control."""
import json,os,shutil,sqlite3
from pathlib import Path
from contextlib import closing
from datetime import datetime,timezone
from zoneinfo import ZoneInfo
from collectors.ctrader_live import DB_CAP,FREE_FLOOR
from collectors.ctrader_depth_journal import CAP as DEPTH_CAP,FLOOR as DEPTH_FLOOR
from engine.ctrader_depth_health import db_size
VERSION="R2-NEW.027"
HOUR=3_600_000_000
DAY=24*HOUR

def memory(text):
    fields={}
    for line in text.splitlines():
        key,sep,value=line.partition(":")
        if sep and key in ("MemTotal","MemAvailable","SwapTotal","SwapFree"):
            parts=value.split()
            if len(parts)!=2 or parts[1]!="kB":raise ValueError("meminfo unit")
            fields[key]=int(parts[0])*1024
    if not {"MemTotal","MemAvailable","SwapTotal","SwapFree"}<=fields.keys():raise ValueError("meminfo fields")
    if not 0<=fields["MemAvailable"]<=fields["MemTotal"] or not 0<=fields["SwapFree"]<=fields["SwapTotal"]:raise ValueError("meminfo values")
    return fields

def quota(db,config,now):
    day=datetime.fromtimestamp(now/1e6,timezone.utc).date().isoformat()
    with closing(sqlite3.connect(db.resolve(strict=True).as_uri()+"?mode=ro",uri=True,timeout=2)) as c:
        c.execute("PRAGMA query_only=ON")
        rows={p:(u,cap) for p,u,cap in c.execute("SELECT provider,used,cap FROM budgets WHERE day=?",(day,))}
    out={}
    for p,entry in config["live_providers"].items():
        cap=entry["daily_units"];used,stored=rows.get(p,(0,cap))
        out[p]={"reserved":used,"ledger_cap":stored,"configured_cap":cap,"remaining":max(0,stored-used),"cap_mismatch":stored!=cap}
    return day,out

def history(now,current,previous):
    old=previous.get("hourly_samples",[]) if isinstance(previous,dict) and previous.get("version")==VERSION else []
    good=[]
    for x in old if isinstance(old,list) else []:
        if isinstance(x,dict) and all(type(x.get(k)) is int for k in ("at_us","main_db_bytes","depth_db_bytes")) and now-DAY<=x["at_us"]<now and min(x["main_db_bytes"],x["depth_db_bytes"])>=0:
            good.append(x)
    good=sorted(good,key=lambda x:x["at_us"])[-24:]
    if not good or now-good[-1]["at_us"]>=HOUR:good.append({"at_us":now,**current})
    baseline=next((x for x in good if now-x["at_us"]>=HOUR),None)
    delta=None
    if baseline:
        seconds=(now-baseline["at_us"])/1e6
        delta={"elapsed_seconds":seconds}
        for k in ("main_db_bytes","depth_db_bytes"):
            growth=current[k]-baseline[k]
            delta[k+"_change"]=growth
            delta[k+"_per_day_linear"]=round(growth*86400/seconds) if growth>0 else None
    return good[-25:],delta

def report(root,now,previous,proc):
    main=root/"data/remura.sqlite";depth=root/"data/ctrader-depth.sqlite"
    current={"main_db_bytes":main.stat().st_size,"depth_db_bytes":depth.stat().st_size}
    sizes={"main_total_bytes":db_size(main),"depth_total_bytes":db_size(depth)}
    disk=shutil.disk_usage(root);mem=memory(Path("/proc/meminfo").read_text())
    day,quotas=quota(main,json.loads((root/"config/quotas.json").read_text()),now)
    samples,delta=history(now,current,previous)
    flags=[]
    if disk.free<max(FREE_FLOOR,DEPTH_FLOOR):flags.append("disk_headroom_review")
    if sizes["main_total_bytes"]>=.8*DB_CAP:flags.append("main_cap_review")
    if sizes["depth_total_bytes"]>=.8*DEPTH_CAP:flags.append("depth_cap_review")
    if mem["MemAvailable"]<.2*mem["MemTotal"]:flags.append("memory_headroom_review")
    for p,v in quotas.items():
        if v["cap_mismatch"]:flags.append(p+"_cap_mismatch")
        elif v["remaining"]<=.2*v["ledger_cap"]:flags.append(p+"_quota_review")
    return {"version":VERSION,"generated_us":now,"time_italy":datetime.fromtimestamp(now/1e6,ZoneInfo("Europe/Rome")).isoformat(),
       "filesystem":{"total_bytes":disk.total,"used_bytes":disk.used,"available_bytes":disk.free},
       "memory_bytes":mem,"cpu":{"logical_count":os.cpu_count(),"load_average":list(os.getloadavg())},
       "collector":proc,"storage":{**current,**sizes,"main_soft_cap_bytes":DB_CAP,"depth_soft_cap_bytes":DEPTH_CAP,
           "main_cap_remaining_bytes":max(0,DB_CAP-sizes["main_total_bytes"]),"depth_cap_remaining_bytes":max(0,DEPTH_CAP-sizes["depth_total_bytes"])},
       "quota_utc_day":day,"quota_reserved":quotas,"hourly_samples":samples,"growth":delta,"flags":flags,
       "billing_verified":False,"note":"Local resources and internal reservations only. Linear growth is a scenario from observed DB file sizes, not a forecast or provider billing. WAL sizes separate. No actions, deletions or cap changes."}
