"""R2-NEW.073: read-only per-market spot health and auxiliary storage headroom."""
import sqlite3,shutil
from contextlib import closing
from datetime import datetime,timezone
from pathlib import Path
from collectors.ctrader_multisymbol import CAP,FLOOR,PRIORITY,SOURCE
from engine.ctrader_depth_health import db_size
VERSION="R2-NEW.073"
WINDOW=300_000_000
LIMIT=50000
HOUR=3_600_000_000
def sample(db,source,names,now):
    result={}
    with closing(sqlite3.connect(Path(db).resolve(strict=True).as_uri()+"?mode=ro",uri=True,timeout=3)) as c:
        c.execute("PRAGMA query_only=ON");c.execute("BEGIN")
        for name in names:
            s=c.execute("SELECT session,outcome,subscribed_us,ticks FROM ctrader_sessions WHERE source=? AND instrument=? ORDER BY started_us DESC,session DESC LIMIT 1",(source,name)).fetchone()
            if not s:
                result[name]={"state":"no_session","flags":["no_session"]};continue
            total=c.execute("SELECT coalesce(sum(ticks),0) FROM ctrader_sessions WHERE source=? AND instrument=?",(source,name)).fetchone()[0]
            raw=c.execute("SELECT seq,received_us,bid_1e5,ask_1e5,timestamp_state,pre_ack FROM ctrader_ticks WHERE session=? ORDER BY seq DESC LIMIT ?",(s[0],LIMIT+1)).fetchall()
            truncated=len(raw)>LIMIT and raw[-1][1]>now-WINDOW
            rows=[r for r in raw[:LIMIT] if now-WINDOW<r[1]<=now and not r[5]]
            ages={}
            for side,idx in (("event",None),("bid",2),("ask",3)):
                t=max((r[1] for r in rows if idx is None or r[idx] is not None),default=None)
                ages[side]=round((now-t)/1e6,3) if t is not None else None
            elapsed=max(0,min(WINDOW,now-s[2]))/1e6 if s[2] is not None else 0
            flags=[]
            if s[1]!="streaming":flags.append("not_streaming")
            for side,age in ages.items():
                if age is None or age>60:flags.append(side+"_freshness_review")
            invalid=sum(r[4]!="plausible_ms" for r in rows)
            crossed=sum(r[2] is not None and r[3] is not None and r[2]>r[3] for r in rows)
            if invalid:flags.append("timestamp_review")
            if crossed:flags.append("crossed_quote_review")
            if truncated:flags.append("sample_truncated")
            if raw and raw[0][0]!=s[3]:flags.append("local_count_review")
            result[name]={"state":s[1],"committed_total":total,"committed_latest_session":s[3],"sample_count":len(rows),"sample_seconds":elapsed,"sample_truncated":truncated,"events_per_second":round(len(rows)/elapsed,4) if elapsed and not truncated else None,"age_seconds":ages,"bid_updates":sum(r[2] is not None for r in rows),"ask_updates":sum(r[3] is not None for r in rows),"timestamp_not_plausible":invalid,"crossed_quotes":crossed,"flags":flags}
    return result
def growth(now,size,previous):
    old=previous.get("hourly_samples",[]) if isinstance(previous,dict) and previous.get("version")==VERSION else []
    good=sorted([x for x in old if isinstance(x,dict) and type(x.get("at_us")) is int and type(x.get("db_bytes")) is int and now-24*HOUR<=x["at_us"]<now and x["db_bytes"]>=0],key=lambda x:x["at_us"])[-24:] if isinstance(old,list) else []
    if not good or now-good[-1]["at_us"]>=HOUR:good.append({"at_us":now,"db_bytes":size})
    baseline=next((x for x in good if now-x["at_us"]>=HOUR),None)
    if baseline is None:return good,None
    seconds=(now-baseline["at_us"])/1e6;delta=size-baseline["db_bytes"]
    return good,{"elapsed_seconds":seconds,"db_bytes_change":delta,"bytes_per_day_linear":round(delta*86400/seconds) if delta>0 else None}
def report(root,now,previous,proc):
    root=Path(root);main=root/"data/remura.sqlite";extra=root/"private/ctrader-extra-live.sqlite"
    markets=sample(main,"ctrader_fp_live",["EURUSD"],now)
    if extra.exists():
        markets.update(sample(extra,SOURCE,PRIORITY,now))
    else:markets.update({n:{"state":"archive_absent","flags":["archive_absent"]} for n in PRIORITY})
    size=extra.stat().st_size if extra.exists() else 0;total=db_size(extra);free=shutil.disk_usage(root).free
    samples,delta=growth(now,size,previous)
    flags=[]
    if proc.get("ActiveState")!="active" or proc.get("SubState")!="running":flags.append("collector_not_running")
    if total>=.8*CAP:flags.append("extra_cap_review")
    if free<FLOOR:flags.append("disk_headroom_review")
    if any(v["flags"] for v in markets.values()):flags.append("market_review")
    return {"version":VERSION,"generated_us":now,"generated_at":datetime.fromtimestamp(now/1e6,timezone.utc).isoformat(),"markets":markets,"storage":{"extra_db_bytes":size,"extra_total_bytes":total,"extra_soft_cap_bytes":CAP,"extra_remaining_bytes":max(0,CAP-total),"free_bytes":free},"hourly_samples":samples,"growth":delta,"flags":flags,"note":"Read-only broker quote diagnostics, latest session bounded sample; counts from transactional session counters. Freshness is not a completeness guarantee; quiet/closed markets can trigger review. File growth scenario not forecast. No API requests, prices or automatic actions."}
