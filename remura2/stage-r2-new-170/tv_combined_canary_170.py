"""R2-NEW.170: staged controller, no startup or automatic arming."""
import datetime as dt
import fcntl
import json
import multiprocessing as mp
import os
import shutil
import sqlite3
import stat
import time
from pathlib import Path
from contextlib import contextmanager

ROOT=Path("/srv/remura2/private/tv-qa-164/delayed-168")
CFG="controller-170.json"
CREDENTIALS="credentials-170.json"
STATE="controller-170.sqlite"
LOCK="controller-170.lock"
SNAP="quota-170.json"
LANES=("original","delayed")
GRACE=3600000
MAX_POLLS=120
MAX_ACK=40
MAX_ACK_TOTAL=56
MAX_CHILD=12
MIB=1024**2
GIB=1024**3
LIMIT={"requests":100000,"reads":5000000,"writes":100000,"logs":200000}
RESERVE={"requests":512,"reads":20000,"writes":2000,"logs":2000}
class Stop(ValueError): pass
def need(test,reason):
    if not test: raise Stop(reason)
def number(n): return type(n) is int and n>=0
def ms(): return time.time_ns()//1000000
def day(t): return dt.datetime.fromtimestamp(t/1000,dt.timezone.utc).date().isoformat()
def pairs(p):
    d={}
    for k,v in p:
        need(k not in d,"duplicate_key")
        d[k]=v
    return d
def secure_stat(s):
    need(stat.S_ISREG(s.st_mode) and s.st_uid==os.geteuid()
         and stat.S_IMODE(s.st_mode)==0o600 and s.st_nlink==1,"private_file")
def private_dir(p):
    s=p.lstat()
    need(p.resolve()==p and stat.S_ISDIR(s.st_mode) and s.st_uid==os.geteuid()
         and stat.S_IMODE(s.st_mode)==0o700,"private_directory")
def read_json(p):
    fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as f:
        secure_stat(os.fstat(f.fileno()))
        raw=f.read(16385)
    need(len(raw)<=16384,"file_size")
    x=json.loads(raw,object_pairs_hook=pairs,parse_constant=lambda _: None)
    need(type(x) is dict,"object_required")
    return x
def window(cfg):
    need(set(cfg)=={"armed","from_ms","until_ms","normal_session_evidence",
         "original_cost_evidence"} and type(cfg["armed"]) is bool,"config_fields")
    lo,hi=cfg["from_ms"],cfg["until_ms"]
    need(number(lo) and number(hi) and 10**12<=lo<hi<10**13
         and hi-lo<=GRACE,"window")
    need(day(lo)==day(hi+GRACE-1),"utc_day_boundary")
    if cfg["armed"]:
        for k in ("normal_session_evidence","original_cost_evidence"):
            need(type(cfg[k]) is str and 8<=len(cfg[k])<=512 and
                 cfg[k].strip() not in ("PENDING","UNVERIFIED"),"missing_evidence")
    return lo,hi
def quota(s,now,free,ram,local):
    need(set(s)=={"scope","utc_day","captured_ms","used","projected_remaining",
                  "d1_bytes","projected_d1_bytes","spool_bytes","projected_spool_bytes",
                  "database_count","evidence"},"snapshot_fields")
    need(s["scope"]=="REMURA MAIN" and s["utc_day"]==day(now) and
         number(s["captured_ms"]) and 0<=now-s["captured_ms"]<=900000 and
         day(s["captured_ms"])==day(now),"snapshot_stale_or_scope")
    need(type(s["evidence"]) is str and 8<=len(s["evidence"])<=512,"snapshot_evidence")
    for x in (s["used"],s["projected_remaining"]):
        need(type(x) is dict and set(x)==set(LIMIT) and all(map(number,x.values())),
             "counter_schema")
    for k,v in LIMIT.items():
        need(s["used"][k]+s["projected_remaining"][k]+RESERVE[k]<=v*4//5,
             "quota_"+k)
    for k in ("d1_bytes","projected_d1_bytes","spool_bytes","projected_spool_bytes","database_count"):
        need(number(s[k]),"storage_schema")
    need(s["d1_bytes"]+s["projected_d1_bytes"]+4*MIB<=4000000000,"quota_d1_storage")
    need(s["spool_bytes"]+s["projected_spool_bytes"]+4*MIB<=400000000,"quota_spool")
    need(s["database_count"]<=8,"quota_database_count")
    need(free>=12*GIB+64*MIB and ram>=300*MIB and local<64*MIB,"oracle_resources")
def resources(root):
    free=shutil.disk_usage(root).free
    with open("/proc/meminfo") as f:
        ram=int(next(x.split()[1] for x in f if x.startswith("MemAvailable:")))*1024
    local=sum(p.lstat().st_size for p in root.iterdir()
              if p.name.startswith(("edge-168-170","controller-170.sqlite")))
    return free,ram,local
def primary_guard(result,elapsed):
    if not 0<=elapsed<20: return "elapsed_budget"
    if result.get("state") is not None: return "primary_state"
    if result.get("storage_review") is not False: return "primary_storage"
    r,a=result.get("received"),result.get("acknowledged")
    if type(r) is not int or type(a) is not int or not 0<=r<=24: return "primary_unknown"
    if result.get("ack_shortfall") is not False or r!=a: return "primary_ack"
    if r==24: return "primary_saturated"
    return "eligible"
@contextmanager
def lock(root):
    fd=os.open(root/LOCK,os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    try:
        secure_stat(os.fstat(fd))
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        yield
    finally: os.close(fd)

SCHEMA="""
CREATE TABLE scope(id INTEGER PRIMARY KEY CHECK(id=1),lo INTEGER NOT NULL,hi INTEGER NOT NULL,
    last_slot INTEGER NOT NULL,last_lane TEXT NOT NULL);
CREATE TABLE lanes(lane TEXT PRIMARY KEY,polls INTEGER NOT NULL CHECK(polls BETWEEN 0 AND 120),acks INTEGER NOT NULL CHECK(acks BETWEEN 0 AND 40),
    failures INTEGER NOT NULL CHECK(failures BETWEEN 0 AND 3),next_ms INTEGER NOT NULL CHECK(next_ms>=0));
"""
def connect(root):
    p=root/STATE
    secure_stat(p.lstat())
    db=sqlite3.connect(p,timeout=0.20,isolation_level=None)
    db.execute("PRAGMA synchronous=FULL")
    db.execute("PRAGMA journal_mode=DELETE")
    return db
@contextmanager
def txn(root):
    db=connect(root)
    try:
        db.execute("BEGIN IMMEDIATE")
        yield db
        db.execute("COMMIT")
    except BaseException:
        if db.in_transaction: db.execute("ROLLBACK")
        raise
    finally: db.close()
def initialize(root,lo,hi):
    """Explicit owner operation only. No resetting/rolling state in dispatcher."""
    private_dir(root)
    with lock(root):
        fd=os.open(root/STATE,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600)
        os.close(fd)
        db=connect(root)
        try:
            db.executescript("BEGIN IMMEDIATE;"+SCHEMA)
            db.execute("INSERT INTO scope VALUES(1,?,?,-1,'delayed')",(lo,hi))
            db.executemany("INSERT INTO lanes VALUES(?,0,0,0,0)",[(i,) for i in LANES])
            db.execute("COMMIT")
        finally: db.close()
        fd=os.open(root,os.O_RDONLY|os.O_DIRECTORY)
        try: os.fsync(fd)
        finally: os.close(fd)
def select(root,lo,hi,now):
    with txn(root) as db:
        row=db.execute("SELECT lo,hi,last_slot,last_lane FROM scope WHERE id=1").fetchone()
        need(row and row[:2]==(lo,hi),"state_window")
        slot=now//60000
        if slot<=row[2]: return None,"slot_used"
        lanes={x[0]:x[1:] for x in db.execute("SELECT lane,polls,acks,failures,next_ms FROM lanes")}
        need(set(lanes)==set(LANES),"state_lanes")
        if sum(x[0] for x in lanes.values())>=MAX_POLLS: return None,"poll_budget"
        if sum(x[1] for x in lanes.values())>=MAX_ACK_TOTAL: return None,"ack_budget"
        for lane in sorted(LANES,key=lambda x:x==row[3]):
            polls,acks,failures,next_ms=lanes[lane]
            if acks>=MAX_ACK or now<next_ms: continue
            # Pessimistic backoff charged before any operation, even if process dies.
            delay=min(240,60*2**min(failures,2))*1000
            db.execute("UPDATE lanes SET failures=?,next_ms=? WHERE lane=?",
                       (min(failures+1,3),now+delay,lane))
            db.execute("UPDATE scope SET last_slot=?,last_lane=? WHERE id=1",(slot,lane))
            return lane,"selected"
        return None,"lane_budget_or_backoff"
def charge(root,lane,action,lo,hi,slot,now):
    need(action in ("pull","ack") and lane in LANES,"action")
    need(lo<=now<hi+GRACE,"expired")
    with txn(root) as db:
        need(db.execute("SELECT lo,hi,last_slot,last_lane FROM scope WHERE id=1").fetchone()
             ==(lo,hi,slot,lane),"reservation_scope")
        if action=="pull":
            need(db.execute("SELECT SUM(polls) FROM lanes").fetchone()[0]<MAX_POLLS,"poll_budget")
            db.execute("UPDATE lanes SET polls=polls+1 WHERE lane=?",(lane,))
        else:
            need(db.execute("SELECT SUM(acks) FROM lanes").fetchone()[0]<MAX_ACK_TOTAL,"ack_budget")
            c=db.execute("UPDATE lanes SET acks=acks+1 WHERE lane=? AND acks<?",(lane,MAX_ACK))
            need(c.rowcount==1,"ack_budget")
def complete(root,lane):
    with txn(root) as db:
        db.execute("UPDATE lanes SET failures=0,next_ms=0 WHERE lane=?",(lane,))
def guard_transport(t,root,lane,lo,hi,slot,now=ms):
    """Exact transport type preserved for .164/.168; reserve before network call."""
    request=t._request
    attempted=set()
    def guarded(route,body=None):
        need(route in ("/pull","/ack") and route not in attempted and
             (route!="/ack" or "/pull" in attempted),"duplicate_or_invalid_request")
        charge(root,lane,route[1:],lo,hi,slot,now())
        attempted.add(route)
        return request(route,body)
    t._request=guarded
    return t
def token_ok(t):
    return type(t) is str and len(t)==64 and all(c in "0123456789abcdef" for c in t)
def credentials(root,production_token):
    x=read_json(root/CREDENTIALS)
    need(set(x)==set(LANES) and all(map(token_ok,x.values()))
         and len(set(x.values()))==2 and production_token not in x.values(),"credential_scope")
    return x
def load_unified():
    import sys
    sys.path.insert(0,"/srv/remura2/stage-r2-new-168")
    import unified_consumer_168 as u
    return u
def live_lane(root,lane,lo,hi,slot,production_token):
    u=load_unified()
    tokens=credentials(root,production_token)
    a=u.UnifiedArchive(root/"edge-168-170.sqlite",u.C.EDGE,lo,hi)
    t=(u.C.CandidateTransport if lane=="original" else u.DelayedTransport)(tokens[lane])
    guard_transport(t,root,lane,lo,hi,slot)
    sync=u.sync_original_once if lane=="original" else u.sync_delayed_once
    return sync(a,t)
def work(root,production_token,*,now=ms,resource_fn=resources,runner=live_lane,expected_cfg=None):
    private_dir(root)
    with lock(root):
        cfg=read_json(root/CFG)
        need(expected_cfg is None or cfg==expected_cfg,"config_changed")
        lo,hi=window(cfg)
        if not cfg["armed"]: return {"state":"disabled"}
        t=now()
        if not lo<=t<hi+GRACE: return {"state":"not_due","reason":"outside_window"}
        quota(read_json(root/SNAP),t,*resource_fn(root))
        lane,reason=select(root,lo,hi,t)
        if lane is None: return {"state":"not_due","reason":reason}
        result=runner(root,lane,lo,hi,t//60000,production_token)
        r,a=result.get("received"),result.get("deleted")
        need(type(r) is int and type(a) is int and 0<=a<=r<=4
             and result.get("ack_shortfall") is (a!=r),"consumer_receipt")
        if a==r: complete(root,lane)
        return {"state":"polled","lane":lane,"received":r,"acknowledged":a,
                "ack_shortfall":a!=r}
def bounded(fn,seconds=MAX_CHILD):
    """Linux single-threaded oneshot child; timeout includes all candidate disk/network work."""
    ctx=mp.get_context("fork")
    reader,writer=ctx.Pipe(duplex=False)
    def child():
        reader.close()
        try: result=fn()
        except Stop as e: result={"state":"blocked","reason":str(e)}
        except Exception as e: result={"state":"ERROR:"+type(e).__name__}
        try: writer.send(result)
        finally: writer.close()
    process=ctx.Process(target=child,daemon=True)
    deadline=time.monotonic()+seconds
    try:
        process.start()
        writer.close()
        result={"state":"deadline"}
        if reader.poll(max(0,deadline-time.monotonic())):
            try: result=reader.recv()
            except EOFError: result={"state":"child_interrupted"}
        process.join(max(0,deadline-time.monotonic()))
        if process.is_alive():
            process.kill()
            process.join(0.5)
            if process.is_alive(): return {"state":"child_not_reaped"}
            return {"state":"deadline"}
        if process.exitcode!=0: return {"state":"child_interrupted"}
        return result
    finally:
        reader.close(); writer.close()
        if process.pid is not None and process.is_alive(): process.kill()
def dispatch_after_primary(parent,result,started,legacy_factory,*,production_token,
                           root=ROOT,now=ms,clock=time.monotonic):
    from collectors import tv_rc34_canary_146 as old
    from collectors.tv_rc34_canary_151 import run_if_due
    try:
        # Legacy fallback only if unified is explicitly absent or disarmed.
        try:
            cfg=read_json(root/CFG)
        except FileNotFoundError:
            return run_if_due(parent,result,started,legacy_factory)
        lo,hi=window(cfg)
        if not cfg["armed"]:
            return run_if_due(parent,result,started,legacy_factory)
        guard=primary_guard(result,clock()-started)
        if guard!="eligible": return {"state":"not_due","reason":guard}
        try:
            a,b=old.read_window(Path(parent)/old.CONFIG)
            if max(a,lo)<min(b+GRACE,hi+GRACE):
                return {"state":"blocked","reason":"legacy_window_overlap"}
        except FileNotFoundError: pass
        # The primary already ran. No fallback on candidate error or time limit.
        remaining=min(MAX_CHILD,32-(clock()-started))
        if remaining<=0: return {"state":"not_due","reason":"elapsed_budget"}
        return bounded(lambda:work(root,production_token,now=now,expected_cfg=cfg),remaining)
    except Exception as e:
        return {"state":"ERROR:"+type(e).__name__}
