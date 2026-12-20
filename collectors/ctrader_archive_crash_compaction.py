"""R2-NEW.108 — offline physical compaction and real process-crash rehearsal.
Only private disposable workspaces, immutable SQLite generations, no live
collector/database switch. Single maintenance owner, no concurrent writers.
"""
import argparse,hashlib,json,os,resource,selectors,shutil,signal,sqlite3,subprocess,sys,tempfile,time
from contextlib import closing
from itertools import zip_longest
from pathlib import Path
from collectors import ctrader_archive_reader as r,ctrader_archive_global_reader as g
from collectors import ctrader_archive_rotation_rehearsal as rr
from collectors import ctrader_archive_multipack as m
from collectors import ctrader_spot_pack as spot

VERSION="R2-NEW.108"
OLD="hot-before.sqlite"
NEW="hot-compacted.sqlite"
STAGE="compact-stage.sqlite"
PLAN="plan.json"
READY="ready.json"
ACTIVE="active.json"
BOUNDARIES=("vacuum_running","candidate_linked","ready_published","pointer_renamed","rollback_renamed")

def canonical(data):
    return (json.dumps(data,sort_keys=True,separators=(",",":"),ensure_ascii=True)+"\n").encode()

def fsync_dir(folder):
    fd=os.open(folder,os.O_RDONLY|os.O_DIRECTORY)
    try:os.fsync(fd)
    finally:os.close(fd)

def sync_file(path):
    with path.open("rb") as f:os.fsync(f.fileno())

def atomic_json(path,data,*,replace=False,hook=None):
    fd,tmp=tempfile.mkstemp(prefix=".atomic-108-",dir=path.parent)
    try:
        with os.fdopen(fd,"wb") as f:
            f.write(canonical(data));f.flush();os.fsync(f.fileno())
        if replace:os.replace(tmp,path)
        else:os.link(tmp,path)
        if hook:hook()
        fsync_dir(path.parent)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)

def read_json(path):
    if path.is_symlink():raise ValueError("metadata symlink")
    with path.open("rb") as f:raw=f.read(4097)
    if len(raw)>4096:raise ValueError("metadata cap")
    data=json.loads(raw)
    if canonical(data)!=raw:raise ValueError("noncanonical metadata")
    return data

def exists(path):
    return path.exists() or path.is_symlink()

def no_sidecars(path):
    if path.is_symlink() or not path.is_file():raise ValueError("invalid generation file")
    for suffix in ("-wal","-shm","-journal"):
        if exists(Path(str(path)+suffix)):raise ValueError("WAL/journal sidecar present")

def file_ref(path):
    no_sidecars(path)
    return {"sha":r.sha_file(path),"bytes":path.stat().st_size}

def verify_ref(path,ref):
    if file_ref(path)!=ref:raise ValueError("generation checksum/size")

def same_db(a,b):
    """Exact schema and ALL table rows, retaining implicit rowid where present."""
    no_sidecars(a);no_sidecars(b)
    with r.ro(a) as src,r.ro(b) as dst:
        rr.check(src);rr.check(dst)
        for pragma in ("user_version","application_id"):
            if src.execute("PRAGMA "+pragma).fetchone()!=dst.execute("PRAGMA "+pragma).fetchone():raise ValueError("database metadata changed")
        rr.other_tables(src,dst,None)

def plan(folder):
    p=read_json(folder/PLAN)
    if set(p)!={"version","source"} or p["version"]!=VERSION:raise ValueError("compaction plan")
    verify_ref(folder/OLD,p["source"])
    return p

def pointer(folder):
    data=read_json(folder/ACTIVE)
    if set(data)!={"generation","file","ref"} or type(data["generation"]) is not int or data["generation"]<1 or data["file"] not in (OLD,NEW):
        raise ValueError("active pointer")
    verify_ref(folder/data["file"],data["ref"])
    return data

def initialize(folder):
    """Workspace already contains prepared hot-before.sqlite; never live paths."""
    folder=Path(folder)
    if any(exists(folder/name) for name in (PLAN,READY,ACTIVE,NEW,STAGE)):raise ValueError("workspace already initialized")
    old=folder/OLD;no_sidecars(old)
    with r.ro(old) as db:rr.check(db)
    os.chmod(old,0o400);sync_file(old);fsync_dir(folder)
    ref=file_ref(old)
    atomic_json(folder/PLAN,{"version":VERSION,"source":ref})
    atomic_json(folder/ACTIVE,{"generation":1,"file":OLD,"ref":ref})
    return ref

def ready_record(folder,p):
    record=read_json(folder/READY)
    if set(record)!={"source","target"} or record["source"]!=p["source"]:raise ValueError("ready binding")
    verify_ref(folder/NEW,record["target"])
    return record

def remove_stage(folder):
    """Only unreferenced staging files with fixed names in disposable workspace."""
    for suffix in ("","-journal","-wal","-shm"):
        path=folder/(STAGE+suffix)
        if exists(path):
            if path.is_symlink() or not path.is_file():raise ValueError("unsafe staging artifact")
            path.unlink()
    fsync_dir(folder)

def recover(folder):
    """Inspect durable pointer, never guess based on newest file. Recover a
    linked candidate only after exact validation; discard uncommitted stage
    only with verified old active. No deletion of old or published target.
    """
    folder=Path(folder);p=plan(folder)
    if not exists(folder/ACTIVE):
        # Only the initial plan-only boundary is safely reconstructable.
        if any(exists(folder/x) for x in (READY,NEW,STAGE)):raise ValueError("missing active pointer with artifacts")
        atomic_json(folder/ACTIVE,{"generation":1,"file":OLD,"ref":p["source"]})
    active=pointer(folder)
    if active["file"]==OLD and active["ref"]!=p["source"]:raise ValueError("old pointer binding")
    if exists(folder/READY):
        ready=ready_record(folder,p)
        if active["file"]==NEW and active["ref"]!=ready["target"]:raise ValueError("new pointer binding")
        remove_stage(folder)
        return {"active":active,"status":"new_active" if active["file"]==NEW else "ready","ready":ready}
    if active["file"]!=OLD:raise ValueError("new active without ready record")
    if exists(folder/NEW):
        same_db(folder/OLD,folder/NEW)
        target=file_ref(folder/NEW)
        sync_file(folder/NEW);fsync_dir(folder)
        ready={"source":p["source"],"target":target}
        atomic_json(folder/READY,ready)
        remove_stage(folder)
        return {"active":active,"status":"recovered_ready","ready":ready}
    abandoned=any(exists(folder/(STAGE+s)) for s in ("","-journal","-wal","-shm"))
    if abandoned:remove_stage(folder)
    return {"active":active,"status":"discarded_stage" if abandoned else "old_active","ready":None}

def publish_pointer(folder,expected,file,ref,hook=None):
    """Single serialized maintenance owner: recheck pointer before atomic rename."""
    if pointer(folder)!=expected:raise ValueError("stale pointer")
    verify_ref(folder/file,ref)
    atomic_json(folder/ACTIVE,{"generation":expected["generation"]+1,"file":file,"ref":ref},
                replace=True,hook=hook)

def advance(folder,*,floor=spot.FLOOR,hook=lambda _:None):
    if type(floor) is not int or floor<0:raise ValueError("disk floor")
    folder=Path(folder);info=recover(folder);active=info["active"]
    if active["file"]==NEW:return info
    p=plan(folder);ready=info["ready"]
    if ready is None:
        old=folder/OLD;stage=folder/STAGE;new=folder/NEW
        # Offline only: source pinned by immutability, no WAL or journal allowed.
        reserve=2*p["source"]["bytes"]+16*1024**2
        if shutil.disk_usage(folder).free<floor+reserve:raise ValueError("compaction disk floor")
        fired=False
        def progress():
            nonlocal fired
            if not fired and exists(stage):
                fired=True;hook("vacuum_running")
            return 0
        with closing(sqlite3.connect(old.resolve().as_uri()+"?mode=ro",uri=True)) as db:
            db.set_progress_handler(progress,100)
            db.execute("VACUUM INTO ?",(str(stage),))
        os.chmod(stage,0o400)
        no_sidecars(stage);same_db(old,stage);verify_ref(old,p["source"])
        if shutil.disk_usage(folder).free<floor or stage.stat().st_size>reserve:raise ValueError("compaction output floor/cap")
        sync_file(stage);os.link(stage,new);fsync_dir(folder)
        hook("candidate_linked")
        target=file_ref(new);ready={"source":p["source"],"target":target}
        atomic_json(folder/READY,ready);hook("ready_published")
        remove_stage(folder)
    publish_pointer(folder,active,NEW,ready["target"],hook=lambda:hook("pointer_renamed"))
    return recover(folder)

def rollback(folder,*,hook=lambda _:None):
    folder=Path(folder);info=recover(folder);active=info["active"]
    if active["file"]==OLD:return info
    p=plan(folder)
    publish_pointer(folder,active,OLD,p["source"],hook=lambda:hook("rollback_renamed"))
    return recover(folder)

def kill_at(folder,boundary,*,floor=spot.FLOOR,timeout=180):
    """Kill ONLY the Python subprocess created here at its explicit barrier.
    No process lookup, host PID targeting, killall, or collector management.
    """
    if boundary not in BOUNDARIES:raise ValueError("crash boundary")
    cmd=[sys.executable,"-m","collectors.ctrader_archive_crash_compaction","--worker",str(folder),
         "--boundary",boundary,"--floor",str(floor)]
    with subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=subprocess.PIPE,stdin=subprocess.PIPE,
                          text=True,bufsize=1) as child:
        try:
            with selectors.DefaultSelector() as sel:
                sel.register(child.stdout,selectors.EVENT_READ)
                if not sel.select(timeout):raise TimeoutError("child barrier timeout")
                line=child.stdout.readline().strip()
            if line!="BARRIER "+boundary:
                raise ValueError("unexpected child barrier "+line+" "+(child.stderr.read() if child.poll() is not None else ""))
            stage=folder/STAGE;stage_bytes=stage.stat().st_size if stage.exists() else None
            child.kill();code=child.wait(timeout=15)
            if code!=-signal.SIGKILL:raise ValueError("child not SIGKILLed")
            return {"boundary":boundary,"exit_code":code,"stage_bytes":stage_bytes}
        finally:
            if child.poll() is None:child.kill();child.wait(timeout=15)

def worker(folder,boundary,floor):
    def hook(name):
        if name==boundary:
            print("BARRIER "+name,flush=True)
            # Parent shuts down this exact child without unwinding context.
            sys.stdin.read()
            raise RuntimeError("parent did not kill worker")
    if boundary=="rollback_renamed":rollback(folder,hook=hook)
    else:advance(folder,floor=floor,hook=hook)
    raise RuntimeError("requested crash boundary not reached")

def prepare(root,folder,role,pack,sha):
    """Online backup, exact closed coverage, delete only in offline clone.
    Refuse any mismatched or additional closed rows (late arrival guard).
    """
    module,rel,t,cols,*_=r.spec(role);native=folder/"native.sqlite";old=folder/OLD
    backup_sha=rr.backup(Path(root)/rel,native)
    shutil.copyfile(native,old);os.chmod(old,0o600)
    if r.sha_file(old)!=backup_sha:raise ValueError("copy SHA")
    if r.sha_file(pack)!=sha:raise ValueError("cold pack SHA")
    with r.ro(pack) as cold,r.ro(native) as base:
        meta,lo,end,parent=m.pack_meta(cold,role)
        if lo!=0 or parent is not None:raise ValueError("legacy prefix required")
        r.snapshots(base,cold,role)
        q="SELECT "+cols+" FROM "+t+" WHERE received_us<? ORDER BY session,seq"
        rr.same(base.execute(q,(end,)),m.bounded_cold(cold,role,meta,lo,end),"closed coverage mismatch")
        with closing(sqlite3.connect(old)) as db:
            db.execute("PRAGMA foreign_keys=ON")
            with db:removed=db.execute("DELETE FROM "+t+" WHERE received_us<?",(end,)).rowcount
            rr.check(db);rr.other_tables(base,db,t)
            rr.same(r.hot_rows(base,role,end),r.hot_rows(db,role),"hot tail mismatch")
    no_sidecars(old)
    return native,backup_sha,end,removed

def verify_merged(folder,role,pack,sha,native,active):
    """Exact cold+active compacted hot vs complete original native copy."""
    module,*_=r.spec(role);h=hashlib.sha256();n=0
    hotpath=folder/active["file"]
    with r.ro(hotpath) as hot,r.ro(pack) as cold,r.ro(native) as base:
        meta,lo,end,_=m.pack_meta(cold,role);ss=r.snapshots(hot,cold,role)
        stream=r.validated(r.merge(m.bounded_cold(cold,role,meta,lo,end),r.hot_rows(hot,role)),ss,role)
        for a,b in zip_longest(stream,r.hot_rows(base,role)):
            if a!=b:raise ValueError("compacted unified data mismatch")
            h.update(module.canon(a));n+=1
        rr.other_tables(base,hot,r.spec(role)[2])
    if r.sha_file(pack)!=sha:raise ValueError("pack changed")
    return {"rows":n,"sha256":h.hexdigest()}

def rehearse(root):
    root=Path(root);private=root/"private";begin=time.monotonic();cpu=time.process_time();os.umask(0o077)
    results=[];base_bytes=compact_bytes=0
    with tempfile.TemporaryDirectory(prefix="ctrader-crash-compaction-108-",dir=private) as tmp:
        for role in r.ROLES:
            folder=Path(tmp)/role;folder.mkdir()
            kind="depth" if role=="depth" else "spot";name,sha=g.LEGACY[kind];pack=private/name
            if shutil.disk_usage(private).free<spot.FLOOR+5*(root/r.spec(role)[1]).stat().st_size:raise ValueError("backup disk floor")
            start=time.monotonic();native,native_sha,end,removed=prepare(root,folder,role,pack,sha)
            oldref=initialize(folder);faults=[]
            # Extra has the largest spot stream. Actual child SIGKILL at the
            # linked candidate and pointer rename (before directory fsync),
            # then during rollback rename. Synthetic tests include mid-VACUUM.
            if role=="extra":
                faults.append(kill_at(folder,"candidate_linked"))
                status=recover(folder)
                if status["status"]!="recovered_ready" or status["active"]["file"]!=OLD:raise ValueError("candidate crash recovery")
                faults.append(kill_at(folder,"pointer_renamed"))
                status=recover(folder)
                if status["status"]!="new_active":raise ValueError("pointer crash recovery")
            else:status=advance(folder)
            active=status["active"]
            if active["file"]!=NEW or active["generation"]!=2:raise ValueError("compaction active generation")
            verified=verify_merged(folder,role,pack,sha,native,active)
            if role=="extra":
                faults.append(kill_at(folder,"rollback_renamed"))
                rolled=recover(folder)
            else:rolled=rollback(folder)
            if rolled["active"]!={"generation":3,"file":OLD,"ref":oldref}:raise ValueError("rollback pointer")
            if r.sha_file(native)!=native_sha:raise ValueError("original native changed")
            verify_ref(folder/OLD,oldref)
            if not (folder/NEW).exists():raise ValueError("published candidate lost")
            result={"role":role,"native_bytes":native.stat().st_size,"before_bytes":oldref["bytes"],"compacted_bytes":active["ref"]["bytes"],
                    "removed_copy_only":removed,"verified":verified,"rollback_exact":True,"crashes":faults,
                    "seconds":round(time.monotonic()-start,3)}
            base_bytes+=result["native_bytes"];compact_bytes+=result["compacted_bytes"];results.append(result)
            shutil.rmtree(folder)
    pack_bytes=sum((private/name).stat().st_size for name,_ in g.LEGACY.values())
    return {"version":VERSION,"roles":results,"native_bytes":base_bytes,"compacted_hot_bytes":compact_bytes,"pack_bytes":pack_bytes,
            "combined_candidate_bytes":compact_bytes+pack_bytes,"candidate_saved_bytes":base_bytes-compact_bytes-pack_bytes,
            "seconds":round(time.monotonic()-begin,3),"cpu_seconds":round(time.process_time()-cpu,3),
            "max_rss_kib":resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            "child_cpu_seconds":round(resource.getrusage(resource.RUSAGE_CHILDREN).ru_utime+resource.getrusage(resource.RUSAGE_CHILDREN).ru_stime,3),
            "child_max_rss_kib":resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss,"live_rotation":False}

def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument("--root",type=Path)
    parser.add_argument("--worker",type=Path);parser.add_argument("--boundary",choices=BOUNDARIES)
    parser.add_argument("--floor",type=int,default=spot.FLOOR);a=parser.parse_args()
    if a.worker:worker(a.worker,a.boundary,a.floor)
    elif a.root:print(json.dumps(rehearse(a.root),sort_keys=True),flush=True)
    else:parser.error("--root or --worker required")

if __name__=="__main__":main()
