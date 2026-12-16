"""R2-NEW.025: bounded private depth diagnostics, no network or market writes."""
import json, sqlite3, shutil, time
from pathlib import Path
from contextlib import closing
from datetime import datetime
from zoneinfo import ZoneInfo
VERSION="R2-NEW.025"
WINDOW_US=900_000_000
LIMIT=20000

def distribution(values):
    if not values:return None
    v=sorted(values)
    def q(p):return round(v[int((len(v)-1)*p)],3)
    return {"count":len(v),"min":q(0),"p50":q(.5),"p95":q(.95),"max":q(1),"mean":round(sum(v)/len(v),3)}

def db_size(p):
    total=0
    for suffix in ("","-wal","-shm"):
        try:total+=Path(str(p)+suffix).stat().st_size
        except FileNotFoundError:pass
    return total

def sample(path,depth,now):
    with closing(sqlite3.connect(path.resolve(strict=True).as_uri()+"?mode=ro",uri=True,timeout=2)) as c:
        c.execute("PRAGMA query_only=ON")
        c.execute("BEGIN")
        if depth:
            s=c.execute("SELECT id,started_us,state,events,last_received_us FROM sessions WHERE synthetic=0 AND instrument='EURUSD' AND source='ctrader_fp_depth' ORDER BY started_us DESC,id DESC LIMIT 1").fetchone()
        else:
            s=c.execute("SELECT session,started_us,outcome,NULL,NULL FROM ctrader_sessions WHERE source='ctrader_fp_live' AND instrument='EURUSD' ORDER BY started_us DESC,session DESC LIMIT 1").fetchone()
        if not s:return {"state":"no_session","count":0}
        if depth:
            rows=c.execute("SELECT seq,received_us,length(CAST(changes AS BLOB)),json_array_length(changes,'$.up')+json_array_length(changes,'$.gone') FROM events WHERE session=? ORDER BY seq DESC LIMIT ?",(s[0],LIMIT+1)).fetchall()
        else:
            rows=c.execute("SELECT seq,received_us,source_ms,timestamp_state,pre_ack FROM ctrader_ticks WHERE session=? ORDER BY seq DESC LIMIT ?",(s[0],LIMIT+1)).fetchall()
        truncated=len(rows)>LIMIT and rows[-1][1]>now-WINDOW_US
        rows=[r for r in reversed(rows[:LIMIT]) if now-WINDOW_US<r[1]<=now and (depth or not r[4])]
        elapsed=max(0,min(WINDOW_US,now-s[1]))/1e6
        gaps=[(b[1]-a[1])/1000 for a,b in zip(rows,rows[1:])]
        out={"state":s[2],"count":len(rows),"window_seconds":elapsed,"truncated":truncated,
             "events_per_second":round(len(rows)/elapsed,4) if elapsed and not truncated else None,
             "last_age_seconds":round((now-rows[-1][1])/1e6,3) if rows else None,
             "receive_gap_ms":distribution(gaps),"negative_receive_gaps":sum(g<0 for g in gaps),
             "gaps_over_5s":sum(g>5000 for g in gaps)}
        if depth:
            out.update({"committed_session_events":s[3],"payload_bytes":sum(r[2] for r in rows),
                        "changes":sum(r[3] for r in rows),
                        "local_sequence_breaks":sum(b[0]!=a[0]+1 for a,b in zip(rows,rows[1:])),
                        "status_count_consistent":s[4] is None or s[4]>now or (not rows or rows[-1][0]==s[3])})
        else:
            lag=[r[1]/1000-r[2] for r in rows if r[2] is not None and r[3]=="plausible_ms"]
            out.update({"receipt_minus_source_ms":distribution(lag),"negative_lag_count":sum(x<0 for x in lag)})
        return out

def report(root,now,previous,proc):
    db=root/"data/ctrader-depth.sqlite"
    depth=sample(db,True,now);spot=sample(root/"data/remura.sqlite",False,now)
    total=db_size(db);main_size=db_size(root/"data/remura.sqlite")
    free=shutil.disk_usage(db.parent).free
    try:
        status=json.loads((root/"private/ctrader-depth-status.json").read_text())
        age=(now-status["generated_us"])/1e6
    except (OSError,ValueError,KeyError,TypeError):
        status={};age=None
    valid=age is not None and 0<=age<=30 and proc.get("ActiveState")=="active" and proc.get("SubState")=="running"
    growth=None
    if isinstance(previous,dict) and previous.get("version")==VERSION and isinstance(previous.get("generated_us"),int) and now>previous["generated_us"]:
        old=previous.get("storage",{}).get("depth_total_bytes")
        if type(old) is int:growth={"seconds":(now-previous["generated_us"])/1e6,"bytes_change":total-old}
    return {"version":VERSION,"generated_us":now,"time_italy":datetime.fromtimestamp(now/1e6,ZoneInfo("Europe/Rome")).isoformat(),
            "depth":depth,"spot":spot,"status_fresh":valid,"status_age_seconds":age,
            "reported_state":status.get("state") if valid else None,"subscribe_ack":status.get("subscribe_ack") if valid else None,
            "unknown_deletes":status.get("unknown_deletes") if valid else None,
            "storage":{"depth_total_bytes":total,"main_total_bytes":main_size,"free_bytes":free,"previous_sample_change":growth},
            "snapshot_complete":False,"note":"Local receipt, partial broker book; no provider sequence, depth source timestamp, traded volume or CVD. Spot lag includes clock and transport. File growth includes WAL overhead; no long-term forecast."}
