"""R2-NEW.123: Linux-only isolated crash/concurrency rehearsal, never production."""
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import hashlib,json,multiprocessing,os,signal,sqlite3,threading,time
from collectors import tradingview_science_v3 as v
from engine import tv_science_v3_compact_writer_rehearsal as w
from engine import tv_science_v3_compact_projection as p
from engine import tv_science_v3_compact_rotation as r
from engine import tv_science_v3_partitions as parts

VERSION="R2-NEW.123"
FAULTS=("writer_precommit","writer_postcommit_preack","rotation_published","rotation_in_transaction",
        "rotation_postcommit","projection_pre_replace","projection_post_replace","projection_post_dirsync")

def envelope(packets):
    """Packets are (raw, received_ms); no network calls or real transport."""
    return dict(mode="PRODUCTION_INTERCLASS",packets=[dict(sha=hashlib.sha256(raw).hexdigest(),
        received_ms=stamp,body=raw.decode("utf-8"),raw_bytes=len(raw)) for raw,stamp in packets])

def kill_self(*_):
    os.kill(os.getpid(),signal.SIGKILL)

def _fault(ledger,stage,packets,day,today,now,floor):
    if stage.startswith("writer_"):
        spool=w.LocalSpool(envelope(packets))
        if stage=="writer_precommit":
            w.rehearse_once(ledger,spool,floor=floor,before_commit=kill_self)
        else:
            spool._ack=kill_self
            w.rehearse_once(ledger,spool,floor=floor)
    elif stage.startswith("rotation_"):
        hooks={"before_switch":kill_self} if stage=="rotation_published" else {"inside_switch":kill_self} if stage=="rotation_in_transaction" else {}
        ledger.rotate(day,today=today,**hooks)
        if stage=="rotation_postcommit":kill_self()
    else:
        # Only the disposable child's publication target is intercepted.
        replace=p.os.replace;sync=p.p.sync_dir
        if stage in ("projection_pre_replace","projection_post_replace"):
            def replacement(src,dst):
                if Path(dst)!=ledger.root/p.NAME:return replace(src,dst)
                if stage=="projection_pre_replace":kill_self()
                replace(src,dst);kill_self()
            p.os.replace=replacement
        else:
            def dirsync(directory):
                sync(directory)
                if Path(directory)==ledger.root:kill_self()
            p.p.sync_dir=dirsync
        p.publish(ledger,now=now,floor=floor)
    raise RuntimeError("fault boundary not reached")

def crash(ledger,stage,*,packets=(),day=None,today=None,now=None,floor=v.FLOOR,timeout=20):
    """Kill only a forked rehearsal child; on return the actual exit must be SIGKILL."""
    w._Adapter(ledger,floor=floor)
    if stage not in FAULTS or not 1<=timeout<=120:raise ValueError("fault parameters")
    if stage.startswith("writer_") and not packets:raise ValueError("writer packets required")
    if stage.startswith("rotation_") and (day is None or today is None):raise ValueError("rotation day required")
    child=multiprocessing.get_context("fork").Process(target=_fault,args=(ledger,stage,packets,day,today,now,floor))
    start=time.monotonic();child.start();child.join(timeout)
    if child.is_alive():
        child.kill();child.join(5)
        raise TimeoutError("sandbox child did not reach fault")
    code=child.exitcode;child.close()
    if code!=-signal.SIGKILL:raise ValueError("fault did not exit SIGKILL: "+str(code))
    return dict(stage=stage,exitcode=code,seconds=round(time.monotonic()-start,3))

def busy(exc):
    return isinstance(exc,sqlite3.OperationalError) and (getattr(exc,"sqlite_errorcode",-1)&255) in (sqlite3.SQLITE_BUSY,sqlite3.SQLITE_LOCKED)

def measure(root):
    # Scoped sampled files, NOT filesystem wide; concurrent ephemeral files can vanish.
    total=0;n=0
    for directory,dirs,files in os.walk(root,followlinks=False):
        for name in files:
            n+=1
            if n>1000:raise ValueError("scratch inventory limit")
            f=Path(directory)/name
            try:total+=f.lstat().st_blocks*512
            except FileNotFoundError:pass
    return total

def concurrent(ledger,batches,*,day,today,now=None,floor=v.FLOOR,seconds=35):
    """Bounded local writer/projection/rotation overlap, no live switch.
    Rotation snapshot is published before first writer batch; pointer switch waits for that commit.
    Retry transient lock failures only; preserve all successful commits.
    """
    w._Adapter(ledger,floor=floor)
    if not 2<=len(batches)<=64 or any(not 1<=len(b)<=8 for b in batches) or not 5<=seconds<=120:
        raise ValueError("rehearsal budget")
    lo,hi=parts.bounds(day)
    with closing(ledger.connect()) as c:
        if not c.execute("SELECT 1 FROM packets WHERE received_us>=? AND received_us<? AND cold_partition IS NULL LIMIT 1",(lo,hi)).fetchone():
            raise ValueError("no hot rotation rows")
        initial=c.execute("SELECT count(*) FROM packets").fetchone()[0]
    published=threading.Event();first_commit=threading.Event();writer_done=threading.Event();rotation_done=threading.Event()
    start=time.monotonic();end=start+seconds
    metrics={"writer_busy":0,"rotation_busy":0,"projection_busy":0,"projection_inventory_retries":0,
             "writer_acked":0,"writer_duplicates":0,"writer_new":0,"writer_conflicts":0,
             "rotated":0,"max_writer_attempt_ms":0,"max_writer_batch_ms":0,"max_projection_ms":0,"max_rotation_ms":0,
             "sampled_peak_allocated":measure(ledger.root)}
    views=[];batch_ms=[];mutex=threading.Lock()
    def sample():
        size=measure(ledger.root)
        with mutex:metrics["sampled_peak_allocated"]=max(size,metrics["sampled_peak_allocated"])
    def check_time():
        if time.monotonic()>=end:raise TimeoutError("rehearsal deadline")
    def update_max(key,start):
        with mutex:metrics[key]=max(metrics[key],round((time.monotonic()-start)*1000,3))
    def writer():
        try:
            if not published.wait(min(8,seconds)):raise TimeoutError("pack publication wait")
            for batch in batches:
                check_time();began=time.monotonic()
                for attempt in range(5):
                    check_time();attempt_start=time.monotonic()
                    try:
                        spool=w.LocalSpool(envelope(batch));out=w.rehearse_once(ledger,spool,floor=floor)
                        if out["acknowledged"]!=len(batch) or len(spool.acks)!=len(batch):raise ValueError("incomplete fake ACK")
                        metrics["writer_acked"]+=out["acknowledged"]
                        metrics["writer_duplicates"]+=out["results"].count("duplicate")
                        metrics["writer_new"]+=sum(x!="duplicate" for x in out["results"])
                        metrics["writer_conflicts"]+=out["results"].count("archived_conflict")
                        first_commit.set()
                        break
                    except sqlite3.OperationalError as exc:
                        if not busy(exc):raise
                        metrics["writer_busy"]+=1
                        if attempt==4:raise
                        time.sleep(.025)
                    finally:update_max("max_writer_attempt_ms",attempt_start)
                update_max("max_writer_batch_ms",began)
                batch_ms.append(round((time.monotonic()-began)*1000,3))
                sample();time.sleep(.01)
        finally:writer_done.set()
    def rotate():
        def hook():
            published.set()
            if not first_commit.wait(min(8,seconds)):raise TimeoutError("first commit wait")
        try:
            for attempt in range(4):
                check_time();began=time.monotonic()
                try:
                    metrics["rotated"]+=ledger.rotate(day,today=today,before_switch=hook)
                    break
                except sqlite3.OperationalError as exc:
                    if not busy(exc):raise
                    metrics["rotation_busy"]+=1
                    if attempt==3:raise
                    time.sleep(.025)
                finally:update_max("max_rotation_ms",began)
        finally:rotation_done.set()
    def projector():
        if not published.wait(min(8,seconds)):raise TimeoutError("pack publication wait")
        # A view may fail closed while the filesystem publishes a new pack.
        for _ in range(40):
            check_time();began=time.monotonic()
            try:
                view=p.publish(ledger,floor=floor,now=now)
                views.append((view["counts"]["logical"],view["counts"]["cold"],view["snapshot_id"],view["pack_generation"]))
            except sqlite3.OperationalError as exc:
                if not busy(exc):raise
                metrics["projection_busy"]+=1
            except ValueError as exc:
                if str(exc)!="storage inventory changed":raise
                metrics["projection_inventory_retries"]+=1
            finally:update_max("max_projection_ms",began)
            sample()
            if writer_done.is_set() and rotation_done.is_set():break
            time.sleep(.04)
    with ThreadPoolExecutor(max_workers=3) as pool:
        futures=[pool.submit(fn) for fn in (writer,rotate,projector)]
        for future in futures:future.result(timeout=seconds+15)
    final=p.publish(ledger,floor=floor,now=now);sample()
    counts=final["counts"]
    if counts["logical"]!=initial+metrics["writer_new"]:
        # Postcommit local ACK retry might classify a successful insert as duplicate:
        # fail closed here rather than silently miscount, reference remains authoritative.
        raise ValueError("writer count reconciliation")
    if any(x[0]>counts["logical"] for x in views) or any(x[0]>y[0] for x,y in zip(views,views[1:])):
        raise ValueError("projection monotonicity")
    metrics.update(initial=initial,final=counts,projection_successes=len(views),projection_distinct_generations=len({x[3] for x in views}),
        projection_distinct_snapshots=len({x[2] for x in views}),
        max_three_batch_local_ms=round(max(sum(batch_ms[n:n+3]) for n in range(0,len(batch_ms),3)),3),
        seconds=round(time.monotonic()-start,3),cutover_authorized=False)
    return metrics
