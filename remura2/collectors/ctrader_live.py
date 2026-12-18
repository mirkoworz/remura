"""FP Trading EURUSD spot recorder, private research; no trading or redistribution."""
import argparse,fcntl,json,os,signal,socket,ssl,stat,sys,time,uuid,shutil
from pathlib import Path
from engine.storage import Store
from engine.quota import QuotaManager
from collectors.ctrader_enroll import ROOT
from collectors.ctrader_refresh import load_private
from collectors.ctrader_probe import ENDPOINTS,JsonStream,frame,request,integer,ProbeError,ERRORS
from collectors.ctrader_spot_probe import select_account,select_symbol,market_request

SCHEMA="""
CREATE TABLE IF NOT EXISTS ctrader_sessions (
 session TEXT PRIMARY KEY, source TEXT NOT NULL, instrument TEXT NOT NULL,
 started_us INTEGER NOT NULL, subscribed_us INTEGER, ended_us INTEGER,
 outcome TEXT NOT NULL, ticks INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS ctrader_ticks (
 session TEXT NOT NULL REFERENCES ctrader_sessions(session),
 seq INTEGER NOT NULL, received_us INTEGER NOT NULL, source_timestamp_raw INTEGER,
 source_ms INTEGER, timestamp_state TEXT NOT NULL,
 bid_1e5 INTEGER, ask_1e5 INTEGER, spread_1e5 INTEGER, pre_ack INTEGER NOT NULL,
 PRIMARY KEY(session,seq), CHECK(bid_1e5 IS NOT NULL OR ask_1e5 IS NOT NULL)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS ctrader_ticks_received ON ctrader_ticks(received_us);
"""
SOURCE="ctrader_fp_live"
SYMBOL="EURUSD"
DB_CAP=5*1024**3
FREE_FLOOR=10*1024**3
STOP=False

def us():return time.time_ns()//1000
def stop(*_):
    global STOP
    STOP=True

class EarlyEvents(list):
    def append(self,message):
        super().append((message,us()))

def file_generation(directory):
    st=(Path(directory)/"ctrader.json").stat()
    return (st.st_ino,st.st_mtime_ns)

def disk_guard(db,cap=DB_CAP,floor=FREE_FLOOR):
    db=Path(db)
    total=sum(p.stat().st_size for p in (db,Path(str(db)+"-wal"),Path(str(db)+"-shm")) if p.exists())
    if total>=cap or shutil.disk_usage(db.parent).free<floor:
        raise ProbeError("storage_budget_reached")

def setup(store):
    disk_guard(store.path)
    with store.connect() as c:c.executescript(SCHEMA)

def reconcile_abandoned(store):
    """Call only while holding the existing exclusive collector lock.
    Preserve the committed prefix; the actual end of a killed process is unknown.
    """
    with store.connect() as c:
        return c.execute("""UPDATE ctrader_sessions SET outcome='interrupted'
            WHERE source=? AND instrument=? AND ended_us IS NULL
            AND outcome IN ('connecting','streaming')""",(SOURCE,SYMBOL)).rowcount

def normalize(m,aid,sid,received_us,seq,session,early=False):
    if m.get("payloadType")!=2131:return None
    p=m["payload"]
    if integer(p["ctidTraderAccountId"])!=aid or integer(p["symbolId"])!=sid:return None
    bid=integer(p["bid"]) if p.get("bid") is not None else None
    ask=integer(p["ask"]) if p.get("ask") is not None else None
    if bid is None and ask is None:return None
    if any(v is not None and v>10**10 for v in (bid,ask)):raise ProbeError("unexpected_price_scale")
    raw=integer(p["timestamp"]) if p.get("timestamp") is not None else None
    if raw is not None and raw>=2**63:raise ProbeError("timestamp_out_of_range")
    # Retain exact provider timestamp. Interpret only plausible millisecond values.
    ms=raw if raw is not None and 946684800000<=raw<=4102444800000 else None
    state="missing" if raw is None else "unverified_unit" if ms is None else "future" if ms*1000>received_us+2_000_000 else "plausible_ms"
    spread=ask-bid if bid is not None and ask is not None and ask>=bid else None
    return (session,seq,received_us,raw,ms,state,bid,ask,spread,int(early))

def flush(store,session,batch):
    if not batch:return
    disk_guard(store.path)
    with store.connect() as c:
        c.execute("BEGIN IMMEDIATE")
        c.executemany("INSERT INTO ctrader_ticks VALUES (?,?,?,?,?,?,?,?,?,?)",batch)
        c.execute("UPDATE ctrader_sessions SET ticks=ticks+? WHERE session=?",(len(batch),session))
    batch.clear()

def run(store,quota,directory,seconds=0,shared_m1=True,depth_seconds=0,depth_continuous=False):
    setup(store)
    session=uuid.uuid4().hex
    if quota.reserve("ctrader_spot",session,units=5)!="granted":
        raise ProbeError("daily_session_budget_unavailable")
    generation=file_generation(directory)
    v=load_private(directory)
    if generation!=file_generation(directory):raise ProbeError("credential_changed_during_read")
    batch=[];seq=0;outcome="session_failed";subscribed=False;shared=None;depth=None;extra=None;inventory_report=None
    with store.connect() as c:
        c.execute("INSERT INTO ctrader_sessions(session,source,instrument,started_us,outcome) VALUES (?,?,?,?,?)",
                  (session,SOURCE,SYMBOL,us(),"connecting"))
    try:
        host=ENDPOINTS["live"]
        with socket.create_connection((host,5036),timeout=8) as raw:
            with ssl.create_default_context().wrap_socket(raw,server_hostname=host) as sock:
                stream=JsonStream(sock)
                request(sock,2100,{"clientId":v["client_id"],"clientSecret":v["client_secret"]},stream)
                accounts=request(sock,2149,{"accessToken":v["access_token"]},stream)
                aid=select_account(accounts)
                p=market_request(sock,stream,2102,{"ctidTraderAccountId":aid,"accessToken":v["access_token"]})
                if integer(p["ctidTraderAccountId"])!=aid:raise ProbeError("account_mismatch")
                symbols=market_request(sock,stream,2114,{"ctidTraderAccountId":aid,"includeArchivedSymbols":False})
                sid=select_symbol(symbols,aid)
                try:
                    from collectors.ctrader_symbol_inventory import save
                    inventory_report=save(directory,symbols,aid,accounts)
                except Exception:
                    print("Symbol inventory unavailable; spot continues",flush=True)
                early=EarlyEvents()
                p=market_request(sock,stream,2127,{"ctidTraderAccountId":aid,"symbolId":[sid],"subscribeToSpotTimestamp":True},early=early)
                if integer(p["ctidTraderAccountId"])!=aid:raise ProbeError("account_mismatch")
                subscribed=True
                with store.connect() as c:
                    c.execute("UPDATE ctrader_sessions SET subscribed_us=?,outcome='streaming' WHERE session=?",(us(),session))
                print("FP Trading EURUSD subscribed",flush=True)
                def record(m,pre=False,received=None):
                    nonlocal seq
                    if m["payloadType"] in ERRORS or m["payloadType"]==2164:raise ProbeError("provider_stream_error")
                    row=normalize(m,aid,sid,us() if received is None else received,seq+1,session,pre)
                    if row is not None:seq+=1;batch.append(row)
                for m,received in early:record(m,True,received)
                if shared_m1:
                    try:
                        from collectors.ctrader_shared_ticks import SharedHistory
                        shared=SharedHistory(store,quota,aid,sid)
                    except Exception:
                        print("Shared M1 unavailable; live continues",flush=True)
                depth_report=directory/"ctrader-depth-status.json";depth_report_at=0
                if depth_seconds or depth_continuous:
                    try:
                        from collectors.ctrader_depth_pilot import Pilot
                        from collectors.ctrader_depth_journal import Journal
                        depth=Pilot(Journal(store.path.parent/"ctrader-depth.sqlite"),quota,aid,sid,depth_seconds,continuous=depth_continuous)
                    except Exception:
                        print("Depth pilot setup unavailable; spot continues",flush=True)
                        depth=None
                    if depth is not None:depth.start(sock)
                if inventory_report is not None and not seconds and not depth_seconds:
                    try:
                        from collectors.ctrader_extra_pilot import Extra
                        extra=Extra(directory.parent,quota,aid,sid,inventory_report,symbols)
                    except Exception:
                        print("Extra symbol pilot unavailable; EURUSD continues",flush=True)
                now=time.monotonic();heart=now+8;next_flush=now+2;last_input=now;next_check=now+8
                end=now+seconds if seconds else float("inf")
                while not STOP and time.monotonic()<end:
                    now=time.monotonic()
                    if len(batch)>=256 or now>=next_flush:
                        flush(store,session,batch);next_flush=now+2
                    if now>=next_check:
                        disk_guard(store.path)
                        if file_generation(directory)!=generation:raise ProbeError("credential_rotated_reconnect")
                        next_check=now+8
                    if now-last_input>60:raise ProbeError("connection_silent")
                    if now>=heart:
                        sock.settimeout(3);sock.sendall(frame({"payloadType":51,"payload":{}}));heart=now+8
                    if depth is not None:
                        depth.poll(sock)
                        if now>=depth_report_at:
                            try:
                                from engine.ctrader_health import write_atomic
                                write_atomic(depth_report,depth.status())
                            except Exception:print("Depth status write failed",flush=True)
                            depth_report_at=now+10
                    if extra is not None:
                        extra.poll(sock)
                    if shared is not None and (depth is None or depth.state=="done" or (depth.continuous and depth.state=="active")):
                        try:
                            shared.m1.set_spot_markets(extra.mapping if extra is not None and extra.state=="active" else {})
                            shared.poll(sock)
                        except OSError:raise
                        except Exception:
                            print("Shared M1 local failure; live continues",flush=True)
                            shared=None
                    try:m=stream.receive(min(heart,next_flush,next_check,end))
                    except TimeoutError:continue
                    last_input=time.monotonic()
                    handled=False
                    if extra is not None:
                        handled=extra.handle(m,us())
                    if not handled and depth is not None:
                        handled=depth.handle(m,us())
                    if not handled and shared is not None:
                        try:handled=shared.handle(m)
                        except Exception:
                            print("Shared M1 result handling failure",flush=True)
                            shared=None
                    if not handled:record(m)
                outcome="stopped" if STOP else "sample_complete"
    except ProbeError as e:
        outcome=str(e) if str(e) in ("storage_budget_reached","credential_rotated_reconnect","connection_silent","provider_stream_error","unexpected_price_scale","timestamp_out_of_range") else "protocol_error"
        raise
    finally:
        if extra is not None:
            try:extra.close()
            except Exception:print("Extra pilot final state unresolved",flush=True)
        if depth is not None:
            try:depth.close()
            except Exception:print("Depth journal final state unresolved",flush=True)
            try:
                from engine.ctrader_health import write_atomic
                write_atomic(directory/"ctrader-depth-status.json",depth.status())
            except Exception:print("Depth status write failed",flush=True)
            print("Depth session:",depth.reason or "closed",flush=True)
        if shared is not None:
            try:shared.close()
            except Exception:print("Shared M1 final state unresolved",flush=True)
        try:
            flush(store,session,batch)
        finally:
            with store.connect() as c:c.execute("UPDATE ctrader_sessions SET ended_us=?,outcome=? WHERE session=?",(us(),outcome,session))
            print(json.dumps({"session_result":outcome,"events_seen":seq,"subscribed":subscribed}),flush=True)
    return seq

def main():
    p=argparse.ArgumentParser();p.add_argument("--seconds",type=int,default=0);p.add_argument("--no-shared-m1",action="store_true");p.add_argument("--depth-pilot-seconds",type=int,default=0);a=p.parse_args()
    if not 0<=a.seconds<=300 or not 0<=a.depth_pilot_seconds<=120:return 2
    signal.signal(signal.SIGTERM,stop);signal.signal(signal.SIGINT,stop)
    try:
        root=ROOT.parent;s=Store(root/"data/remura.sqlite")
        fd=os.open(ROOT/".collector.lock",os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
        try:
            st=os.fstat(fd)
            if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.geteuid() or stat.S_IMODE(st.st_mode)!=0o600:
                raise PermissionError("unsafe_lock")
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            setup(s)
            abandoned=reconcile_abandoned(s)
            if abandoned:print("Interrupted spot sessions reconciled:",abandoned,flush=True)
            continuous=False
            if not a.seconds and not a.depth_pilot_seconds:
                try:
                    cfg=json.loads((root/"config/ctrader-depth.json").read_text())
                    if cfg.get("version")!=1 or type(cfg.get("enabled")) is not bool:raise ValueError("depth config")
                    continuous=cfg["enabled"]
                except FileNotFoundError:pass
                except Exception:print("Depth config invalid; spot continues",flush=True)
            n=run(s,QuotaManager(s,root/"config/quotas.json"),ROOT,a.seconds,not a.no_shared_m1,a.depth_pilot_seconds,continuous)
            return 0 if not a.seconds or n else 1
        finally:os.close(fd)
    except Exception as e:
        # Fixed internal codes or exception type only; no secrets or price values.
        safe={"storage_budget_reached","daily_session_budget_unavailable","credential_rotated_reconnect","connection_silent","provider_stream_error"}
        label=str(e) if isinstance(e,ProbeError) and str(e) in safe else type(e).__name__
        print("Collector stopped:",label,file=sys.stderr,flush=True)
        return 78 if label=="storage_budget_reached" else 1
if __name__=="__main__":raise SystemExit(main())
