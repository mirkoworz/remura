"""R2-NEW.112 — coordinated fixed-path/catalog transition, private sandbox.
Single owner, quiescent writer/reader during pending transition. No live paths.
"""
import argparse, hashlib, json, multiprocessing, os, resource, shutil, signal, sqlite3, time
from contextlib import closing
from itertools import zip_longest
from pathlib import Path
from collectors import ctrader_archive_crash_compaction as cc
from collectors import ctrader_archive_postwrite_recovery as p
from collectors import ctrader_archive_global_reader as g
from collectors import ctrader_archive_period_catalog as c
from collectors import ctrader_archive_multipack as m
from collectors import ctrader_archive_rotation_rehearsal as rr
from collectors import ctrader_archive_reader as r
from collectors import ctrader_spot_pack as spot

VERSION="R2-NEW.112"
POINTER="catalog-active.json"
MANIFEST="catalog.json"
OLD="native.sqlite"
NEW="rotated.sqlite"
POST="post.sqlite"
RESTORED="rehydrated.sqlite"

def cfg(mode,gen,sha=None):
    return {"mode":mode,"generation":gen,"manifest_sha":sha}

def pointer(sb):
    v=cc.read_json(sb.local(POINTER))
    if set(v)!={"mode","generation","manifest_sha"} or type(v["generation"]) is not int or v["generation"]<1:
        raise ValueError("pointer shape")
    if v["mode"]=="native":
        if v["manifest_sha"] is not None:raise ValueError("native pointer")
    elif v["mode"]=="catalog":
        if not c.digest(v["manifest_sha"]):raise ValueError("catalog pointer")
        c.load(sb.local(MANIFEST),v["manifest_sha"])
    else:raise ValueError("pointer mode")
    return v

def verify_catalog(sb,pack_folder,sha):
    if sb.local(MANIFEST).is_symlink():raise ValueError("manifest symlink")
    cat=c.load(sb.local(MANIFEST),sha)
    if sb.role not in c.roles(cat.kind):raise ValueError("manifest role")
    for period in cat.periods:
        for ref in period.packs:c.verified_path(Path(pack_folder),ref)
    return cat

def record(sb,op):
    if op not in ("activate","restore"):raise ValueError("operation")
    return sb.local(op+"-plan.json")

def done_path(sb,op):return sb.local(op+"-done.json")

def get_plan(sb,op,pack_folder):
    q=cc.read_json(record(sb,op))
    if set(q)!={"version","role","op","old","new","source","target","before","after","manifest_sha"} or q["version"]!=VERSION or q["op"]!=op or q["role"]!=sb.role:
        raise ValueError("plan shape")
    a,b=(cfg("native",1),cfg("catalog",2,q["manifest_sha"])) if op=="activate" else (cfg("catalog",2,q["manifest_sha"]),cfg("native",3))
    old,new=(OLD,NEW) if op=="activate" else (POST,RESTORED)
    if (q["old"],q["new"],q["before"],q["after"])!=(old,new,a,b):raise ValueError("plan binding")
    if q["source"]==q["target"]:raise ValueError("indistinguishable generations")
    cc.verify_ref(sb.local(old),q["source"]);cc.verify_ref(sb.local(new),q["target"])
    verify_catalog(sb,pack_folder,q["manifest_sha"])
    return q

def done(sb,op,q):
    f=done_path(sb,op)
    if not f.exists():return None
    d=cc.read_json(f)
    if set(d)!={"plan_sha","device","inode"} or d["plan_sha"]!=r.sha_file(record(sb,op)) or any(type(d[x]) is not int or d[x]<0 for x in ("device","inode")):
        raise ValueError("done binding")
    return d

def check_committed(sb,op,q,d):
    # Mutable hot data after commit is NOT compared against its initial SHA.
    # A replaced inode is unexpected, and no data are written on recovery.
    if pointer(sb)!=q["after"]:raise ValueError("committed pointer mismatch")
    if sb.current.is_symlink() or not sb.current.is_file():raise ValueError("committed file")
    st=sb.current.stat()
    if (st.st_dev,st.st_ino)!=(d["device"],d["inode"]):raise ValueError("committed inode changed")
    return {"status":"committed","op":op,"pointer":q["after"],"preserved_mutable_hot":True}

def stage_path(sb):
    return sb.current.with_name(sb.current.name+".stage")

def clear_stage(sb):
    # Current and both preserved refs have already been checked by recover.
    # Only the disposable staging pathname is eligible for cleanup.
    stage=stage_path(sb)
    if cc.exists(stage):
        cc.no_sidecars(stage)
        stage.unlink();cc.fsync_dir(stage.parent)

def switch_file(sb,q,hook):
    op=q["op"];stage=stage_path(sb);candidate=sb.local(q["new"])
    cc.verify_ref(sb.current,q["source"]);cc.verify_ref(candidate,q["target"])
    with candidate.open("rb") as src,stage.open("xb") as dst:
        os.chmod(stage,0o600)
        shutil.copyfileobj(src,dst,1024*1024);dst.flush();os.fsync(dst.fileno())
    cc.verify_ref(stage,q["target"])
    hook(op+"_stage_synced")
    cc.verify_ref(sb.current,q["source"])
    os.replace(stage,sb.current)
    hook(op+"_db_rename")
    cc.fsync_dir(sb.current.parent)
    cc.verify_ref(sb.current,q["target"])
    hook(op+"_db_published")

def recover(sb,pack_folder,hook=lambda _:None):
    """Complete one recorded transition, never infer generation from mtime.
    During pending state any unknown file ref or impossible ordering fails closed.
    """
    op="restore" if record(sb,"restore").exists() else "activate"
    if not record(sb,op).exists():
        if pointer(sb)!=cfg("native",1):raise ValueError("pointer without plan")
        return {"status":"native","pointer":cfg("native",1)}
    if op=="restore":
        prior=get_plan(sb,"activate",pack_folder)
        if done(sb,"activate",prior) is None:raise ValueError("restore without activation commit")
    q=get_plan(sb,op,pack_folder);d=done(sb,op,q)
    if d is not None:
        result=check_committed(sb,op,q,d)
        cc.fsync_dir(sb.folder)  # observed done link may precede directory fsync
        return result
    state=pointer(sb);current=cc.file_ref(sb.current)
    if state not in (q["before"],q["after"]) or current not in (q["source"],q["target"]):
        raise ValueError("unexpected pending state; preserve all files")
    clear_stage(sb)
    if op=="activate":
        # Catalog first: full native + catalog is redundant, never missing cold.
        if state==q["before"] and current!=q["source"]:raise ValueError("impossible activation order")
        if state==q["before"]:
            cc.atomic_json(sb.local(POINTER),q["after"],replace=True,hook=lambda:hook("activate_catalog_rename"))
        if current==q["source"]:
            switch_file(sb,q,hook)
    else:
        # Restore full DB first, then native mode; never remove catalog first.
        if state==q["after"] and current!=q["target"]:raise ValueError("impossible restore order")
        if current==q["source"]:
            switch_file(sb,q,hook)
        if state==q["before"]:
            cc.atomic_json(sb.local(POINTER),q["after"],replace=True,hook=lambda:hook("restore_catalog_rename"))
    cc.verify_ref(sb.current,q["target"])
    if pointer(sb)!=q["after"]:raise ValueError("final pointer mismatch")
    cc.sync_file(sb.current);cc.fsync_dir(sb.current.parent);cc.fsync_dir(sb.folder)
    st=sb.current.stat()
    d={"plan_sha":r.sha_file(record(sb,op)),"device":st.st_dev,"inode":st.st_ino}
    cc.atomic_json(done_path(sb,op),d,hook=lambda:hook(op+"_done_link"))
    return check_committed(sb,op,q,d)

def consumer_config(sb,pack_folder):
    """Sandbox admission only. A pending journal is not a committed snapshot."""
    op="restore" if record(sb,"restore").exists() else "activate"
    if record(sb,op).exists():
        q=get_plan(sb,op,pack_folder);d=done(sb,op,q)
        if d is None:raise ValueError("transition pending")
        return check_committed(sb,op,q,d)["pointer"]
    if pointer(sb)!=cfg("native",1):raise ValueError("unplanned pointer")
    return cfg("native",1)

def initialize(sb,pack_folder,raw):
    if sb.local(POINTER).exists() or sb.local(MANIFEST).exists():raise ValueError("already initialized")
    cat=c.publish(sb.local(MANIFEST),raw)
    verify_catalog(sb,pack_folder,cat.sha256)
    cc.atomic_json(sb.local(POINTER),cfg("native",1))
    return cat

def audit_initial(sb,pack_folder,cat,*,floor=spot.FLOOR):
    """Before intent: verify complete old vs catalog + candidate, exact tables."""
    old=sb.local(OLD);new=sb.local(NEW)
    cc.no_sidecars(old);cc.no_sidecars(new)
    root=sb.folder/"candidate-root";path=root/r.spec(sb.role)[1]
    path.parent.mkdir(parents=True)
    shutil.copyfile(new,path)
    module,*_=r.spec(sb.role);n=0;h=hashlib.sha256()
    with r.ro(old) as db,g.open_archive(root,pack_folder,cat,sb.role,sb.folder,scope="global",floor=floor) as (rows,stats,hot):
        rr.check(db);rr.check(hot)
        rr.other_tables(db,hot,r.spec(sb.role)[2])
        for pragma in ("user_version","application_id"):
            if db.execute("PRAGMA "+pragma).fetchone()!=hot.execute("PRAGMA "+pragma).fetchone():raise ValueError("pragma changed")
        for a,b in zip_longest(r.hot_rows(db,sb.role),rows):
            if a!=b:raise ValueError("activation data mismatch")
            n+=1;h.update(module.canon(a))
        if not stats["global_complete"]:raise ValueError("audit incomplete")
    return {"rows":n,"sha256":h.hexdigest()}

def intent(sb,op,pack_folder,cat,*,floor=spot.FLOOR,hook=lambda _:None):
    if record(sb,op).exists():raise ValueError("intent exists")
    if op=="activate":
        if consumer_config(sb,pack_folder)!=cfg("native",1):raise ValueError("not native")
        old,new=OLD,NEW
        before,after=cfg("native",1),cfg("catalog",2,cat.sha256)
        evidence=audit_initial(sb,pack_folder,cat,floor=floor)
    elif op=="restore":
        if consumer_config(sb,pack_folder)!=cfg("catalog",2,cat.sha256):raise ValueError("not catalog committed")
        old,new=POST,RESTORED
        before,after=cfg("catalog",2,cat.sha256),cfg("native",3)
        cc.no_sidecars(sb.current)
        # Exact byte copy only after sandbox writer closes and WAL is absent.
        if sb.local(POST).exists():raise ValueError("post exists")
        shutil.copyfile(sb.current,sb.local(POST));os.chmod(sb.local(POST),0o400)
        _,evidence=p.reconcile(sb,pack_folder,cat,sb.local(OLD),sb.local(POST),floor=floor)
    else:raise ValueError("operation")
    source,target=cc.file_ref(sb.local(old)),cc.file_ref(sb.local(new))
    if source==target:raise ValueError("no physical transition")
    cc.verify_ref(sb.current,source)
    verify_catalog(sb,pack_folder,cat.sha256)
    for name in (old,new):
        os.chmod(sb.local(name),0o400);cc.sync_file(sb.local(name))
    cc.fsync_dir(sb.folder)
    q={"version":VERSION,"role":sb.role,"op":op,"old":old,"new":new,"source":source,"target":target,
       "before":before,"after":after,"manifest_sha":cat.sha256}
    cc.atomic_json(record(sb,op),q)
    hook(op+"_intent_durable")
    return evidence

def kill_at(sb,pack_folder,boundary,timeout=60):
    """Child process only kills itself at explicit fault boundary; parent verifies."""
    def worker():
        def fault(name):
            if name==boundary:os.kill(os.getpid(),signal.SIGKILL)
        recover(sb,pack_folder,fault)
    child=multiprocessing.get_context("fork").Process(target=worker)
    child.start();child.join(timeout)
    if child.is_alive():
        child.terminate();child.join()
        raise ValueError("fault child timeout")
    if child.exitcode!=-signal.SIGKILL:raise ValueError("fault boundary not reached")
    return {"boundary":boundary,"exitcode":child.exitcode}

def rehearsal(root):
    root=Path(root);private=root/"private";os.umask(0o077)
    begin=time.monotonic();cpu=time.process_time();role="extra"
    if shutil.disk_usage(private).free<spot.FLOOR+8*(root/r.spec(role)[1]).stat().st_size:raise ValueError("floor")
    name,sha=g.LEGACY["spot"];pack=private/name
    with p.Sandbox(private,role) as sb:
        native,native_sha,end,removed=cc.prepare(root,sb.folder,role,pack,sha)
        with r.ro(pack) as db:_,lo,end,_=m.pack_meta(db,role)
        ref=c.describe(pack)
        if ref.sha256!=sha:raise ValueError("legacy digest")
        raw=c.encode_manifest("spot",[c.Period(lo,end,(ref,))])
        cat=initialize(sb,private,raw)
        with closing(sqlite3.connect(sb.local(cc.OLD))) as db:db.execute("VACUUM INTO ?",(str(sb.local(NEW)),))
        shutil.copyfile(native,sb.current);os.chmod(sb.current,0o600)
        initial=intent(sb,"activate",private,cat)
        faults=[]
        def interrupt_then_recover(boundary):
            faults.append(kill_at(sb,private,boundary))
            try:consumer_config(sb,private)
            except ValueError as exc:
                if "pending" not in str(exc):raise
            else:raise ValueError("admitted pending reader")
            return recover(sb,private)
        a=interrupt_then_recover("activate_catalog_rename")
        if a["pointer"]!=cfg("catalog",2,cat.sha256):raise ValueError("activation")
        reference=sb.local("reference.sqlite")
        shutil.copyfile(native,reference);os.chmod(reference,0o600)
        n=p.simulated_writes(sb.current,role,end)
        if p.simulated_writes(reference,role,end)!=n:raise ValueError("reference commits")
        current=cc.file_ref(sb.current)
        if recover(sb,private)["status"]!="committed" or cc.file_ref(sb.current)!=current:raise ValueError("post-write recovery must not overwrite")
        restored=intent(sb,"restore",private,cat)
        b=interrupt_then_recover("restore_db_rename")
        if b["pointer"]!=cfg("native",3):raise ValueError("restore")
        cc.same_db(reference,sb.current)
        if recover(sb,private)!=b or r.sha_file(native)!=native_sha or restored["new_rows"]!=n:raise ValueError("final reference")
        return {"version":VERSION,"role":role,"initial":initial,"restored":restored,"removed_copy_only":removed,
                "faults":faults,"fault_type":"SIGKILL isolated child",
                "postwrite_no_overwrite":True,"independent_reference_exact":True,"live_rotation":False,
                "seconds":round(time.monotonic()-begin,3),"cpu_seconds":round(time.process_time()-cpu,3),
                "rss_kib":resource.getrusage(resource.RUSAGE_SELF).ru_maxrss}

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument("--root",type=Path,required=True)
    print(json.dumps(rehearsal(parser.parse_args().root),sort_keys=True),flush=True)
