"""R2-NEW.111 — fixed-path rotation and post-write rollback, sandbox only.
No service control. Never publishes to live database paths.
"""
import argparse, hashlib, os, resource, shutil, sqlite3, tempfile, time
from contextlib import closing
from pathlib import Path
from collectors import ctrader_archive_reader as r, ctrader_archive_global_reader as g
from collectors import ctrader_archive_period_catalog as c, ctrader_archive_multipack as m
from collectors import ctrader_archive_rotation_rehearsal as rr
from collectors import ctrader_archive_crash_compaction as cc
from collectors import ctrader_spot_pack as spot

VERSION = "R2-NEW.111"
ROLES = ("extra", "depth")  # shared main explicitly deferred
BATCH = 2048

def sessions(db, role):
    _,_,_,_,st,scols,pk,_ = r.spec(role)
    if db.execute("SELECT count(*) FROM "+st).fetchone()[0] > g.MAX_SESSIONS:
        raise ValueError("session cap")
    return {s[0]:s for s in db.execute("SELECT "+scols+" FROM "+st+" ORDER BY "+pk)}

def digest_native(path, role):
    module,*_ = r.spec(role)
    h=hashlib.sha256(); n=0
    with r.ro(path) as db:
        rr.check(db)
        for row in r.validated(r.hot_rows(db,role),sessions(db,role),role):
            h.update(module.canon(row)); n+=1
    return n,h.hexdigest()

class Sandbox:
    """Owns an exclusively created disposable workspace; no externally named active path."""
    def __init__(self,parent,role):
        if role not in ROLES: raise ValueError("role deferred")
        self.role=role
        self.temp=tempfile.TemporaryDirectory(prefix="ctrader-reconcile-111-",dir=parent)
        self.folder=Path(self.temp.name)
        self.current=self.folder/"fixed"/r.spec(role)[1]
        self.current.parent.mkdir(parents=True)
    def __enter__(self): return self
    def __exit__(self,*_): self.temp.cleanup()
    def local(self,name):
        if Path(name).name!=name: raise ValueError("sandbox name")
        return self.folder/name
    def publish(self,candidate,expected):
        """Single quiescent target in sandbox, atomic replace, preserved candidates.
        No assertion of OS-wide quiescence. Caller must have closed every handle.
        """
        candidate=Path(candidate)
        if candidate.parent!=self.folder or candidate.is_symlink(): raise ValueError("candidate outside sandbox")
        ref=cc.file_ref(candidate)
        cc.verify_ref(self.current,expected)
        stage=self.current.with_name(self.current.name+".stage")
        if cc.exists(stage): raise ValueError("existing stage")
        try:
            with candidate.open("rb") as src,stage.open("xb") as dst:
                os.chmod(stage,0o600); shutil.copyfileobj(src,dst,1024*1024)
                dst.flush(); os.fsync(dst.fileno())
            cc.verify_ref(stage,ref)
            cc.verify_ref(self.current,expected)
            os.replace(stage,self.current)
            cc.fsync_dir(self.current.parent)
            cc.verify_ref(self.current,ref)
        finally:
            if stage.exists(): stage.unlink()
        return ref

def reconcile(sb, folder, cat, old, post, *, floor=spot.FLOOR):
    """Rehydrate new generation; retain ALL committed data in post snapshot.
    Old full native must be exact subsequence and its session metadata progress.
    No publication on any mismatch. Post and original immutable throughout.
    """
    role=sb.role
    old,post=Path(old),Path(post)
    if old.parent!=sb.folder or post.parent!=sb.folder or old==post:
        raise ValueError("snapshot outside sandbox")
    oldref,postref=cc.file_ref(old),cc.file_ref(post)
    if shutil.disk_usage(sb.folder).free < floor+2*(oldref["bytes"]+postref["bytes"])+16*1024**2:
        raise ValueError("reconcile space floor")
    module,rel,table,cols,*_ = r.spec(role)
    candidate=sb.local("rehydrated.sqlite")
    if cc.exists(candidate): raise ValueError("candidate exists")
    # Open archive against another fixed-root path holding only the pinned post copy.
    pinned=sb.folder/"pinned"/rel
    pinned.parent.mkdir(parents=True)
    if pinned.exists(): raise ValueError("pinned snapshot exists")
    shutil.copyfile(post,pinned); os.chmod(pinned,0o400)
    cc.verify_ref(pinned,postref)
    shutil.copyfile(post,candidate); os.chmod(candidate,0o600)
    prefix=added=inserted=total=0
    digest=hashlib.sha256()
    try:
        with r.ro(old) as old_db, g.open_archive(sb.folder/"pinned",folder,cat,role,sb.folder,scope="global",floor=floor) as (rows,stats,hot), closing(sqlite3.connect(candidate)) as dst:
            rr.check(old_db); rr.same(rr.schema(old_db),rr.schema(hot),"schema changed after switch")
            olds,news=sessions(old_db,role),sessions(hot,role)
            m.progress(olds,news,role)
            old_stream=iter(r.validated(r.hot_rows(old_db,role),olds,role))
            hot_stream=iter(r.ordered(r.hot_rows(hot,role)))
            prev=next(old_stream,None); present=next(hot_stream,None)
            sql="INSERT INTO "+table+" ("+cols+") VALUES ("+",".join("?" for _ in cols.split(","))+")"
            batch=[]
            dst.execute("PRAGMA foreign_keys=ON")
            with dst:
                for row in rows:
                    if prev is not None and prev[:2] < row[:2]: raise ValueError("old identity missing")
                    if prev is not None and prev[:2] == row[:2]:
                        if prev!=row: raise ValueError("old identity conflict")
                        prefix+=1; prev=next(old_stream,None)
                    else: added+=1
                    if present is not None and present[:2] < row[:2]: raise ValueError("hot identity absent")
                    if present is not None and present[:2] == row[:2]:
                        if present!=row: raise ValueError("hot identity conflict")
                        present=next(hot_stream,None)
                    else:
                        batch.append(row); inserted+=1
                        if len(batch)>=BATCH:
                            dst.executemany(sql,batch); batch.clear()
                    digest.update(module.canon(row)); total+=1
                if prev is not None or present is not None or not stats["global_complete"]:
                    raise ValueError("incomplete merge")
                dst.executemany(sql,batch)
            rr.check(dst)
            rr.other_tables(hot,dst,table)
            for pragma in ("user_version","application_id"):
                if dst.execute("PRAGMA "+pragma).fetchone()!=hot.execute("PRAGMA "+pragma).fetchone():
                    raise ValueError("pragma changed")
        if digest_native(candidate,role)!=(total,digest.hexdigest()):
            raise ValueError("rehydrated digest mismatch")
        cc.verify_ref(old,oldref); cc.verify_ref(post,postref); cc.verify_ref(pinned,postref)
        cc.sync_file(candidate); cc.fsync_dir(sb.folder)
        return candidate,{"prefix_rows":prefix,"new_rows":added,"rehydrated_rows":inserted,"total_rows":total,
                         "sha256":digest.hexdigest(),"new_sessions":len(news)-len(olds),
                         "global_audit":True,"nonrotated_tables_latest_exact":True}
    except BaseException:
        # Keep construction failures private in this disposable sandbox; never publish.
        raise

def simulated_writes(path,role,cutoff):
    """Synthetic rehearsal ONLY. Identical deterministic append on full and rotated."""
    _,_,table,_,st,_,pk,count=r.spec(role)
    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA journal_mode=WAL")
        with db:
            ss=sessions(db,role)
            ended=4 if role=="depth" else 5
            available=[s for s in ss.values() if s[ended] is None and (s[5]=="recording" if role=="depth" else s[6]=="streaming")]
            if available:
                s=max(available,key=lambda x:(x[3],x[0])); sid=s[0]; seq=s[count]+1
                received=max(cutoff+100,s[3]+1,(s[7] or 0)+1 if role=="depth" else 0)
                if role=="depth":
                    db.execute("INSERT INTO events VALUES (?,?,?,?)",(sid,seq,received,'{"up":[],"gone":[]}'))
                    db.execute("UPDATE sessions SET events=?,last_received_us=? WHERE id=?",(seq,received,sid))
                else:
                    db.execute("INSERT INTO ctrader_ticks VALUES (?,?,?,?,?,?,?,?,?,?)",(sid,seq,received,None,None,"missing",110000,None,None,0))
                    db.execute("UPDATE ctrader_sessions SET ticks=? WHERE session=?",(seq,sid))
            for sid,n in (("zz-rehearsal-111-new",2),("zz-rehearsal-111-zero",0)):
                first=cutoff-10 if role=="extra" else cutoff+10
                last=cutoff+20
                if role=="depth":
                    db.execute("INSERT INTO sessions VALUES (?,?,?,?,?,?,?,?,?)",(sid,"ctrader_fp_depth","EURUSD",first-1,None,"recording",n,last if n else None,0))
                    for i,t in enumerate((first,last)[:n],1):db.execute("INSERT INTO events VALUES (?,?,?,?)",(sid,i,t,'{"up":[],"gone":[]}'))
                else:
                    db.execute("INSERT INTO ctrader_sessions VALUES (?,?,?,?,?,?,?,?)",(sid,"ctrader_fp_extra_live","XAUUSD",first-1,first-1,None,"streaming",n))
                    for i,t in enumerate((first,last)[:n],1):db.execute("INSERT INTO ctrader_ticks VALUES (?,?,?,?,?,?,?,?,?,?)",(sid,i,t,None,None,"missing",None,110001,None,0))
            if role=="extra":
                db.execute("INSERT INTO budgets(provider,day,cap,used) VALUES (?,?,?,?)",("rehearsal-111","2099-01-01",10,1))
        result=db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
        if result[0]!=0: raise ValueError("sandbox WAL checkpoint busy")
        if db.execute("PRAGMA journal_mode=DELETE").fetchone()[0]!="delete": raise ValueError("sandbox journal mode")
    cc.no_sidecars(path)
    return 2+bool(available)

def rehearsal(root):
    root=Path(root);private=root/"private";os.umask(0o077)
    begin=time.monotonic();cpu=time.process_time();reports=[]
    for role in ROLES:
        _,rel,*_=r.spec(role)
        if shutil.disk_usage(private).free < spot.FLOOR+7*(root/rel).stat().st_size:raise ValueError("rehearsal floor")
        kind="depth" if role=="depth" else "spot"
        name,sha=g.LEGACY[kind]; pack=private/name
        with Sandbox(private,role) as sb:
            # Existing vetted prepare routine, fresh clone needed for new fixed-path test.
            native,native_sha,end,removed=cc.prepare(root,sb.folder,role,pack,sha)
            cc.no_sidecars(native); os.chmod(native,0o400)
            with r.ro(pack) as db:_,lo,end,_=m.pack_meta(db,role)
            ref=c.describe(pack)
            if ref.sha256!=sha:raise ValueError("legacy digest")
            cat=c.decode_manifest(c.encode_manifest(kind,[c.Period(lo,end,(ref,))]))
            rotated=sb.local("rotated.sqlite")
            with closing(sqlite3.connect(sb.folder/cc.OLD)) as db:
                db.execute("VACUUM INTO ?",(str(rotated),))
            cc.no_sidecars(rotated)
            shutil.copyfile(native,sb.current);os.chmod(sb.current,0o600)
            initial=cc.file_ref(sb.current)
            rotatedref=sb.publish(rotated,initial)
            # Explicitly compare against an independent unrotated reference with same simulated commits.
            reference=sb.local("reference.sqlite");shutil.copyfile(native,reference);os.chmod(reference,0o600)
            count=simulated_writes(sb.current,role,end)
            if simulated_writes(reference,role,end)!=count:raise ValueError("simulation mismatch")
            post=sb.local("post.sqlite");postsha=rr.backup(sb.current,post);os.chmod(post,0o400)
            currentref=cc.file_ref(sb.current)
            if currentref==rotatedref:raise ValueError("no post-switch commits")
            recovered,result=reconcile(sb,private,cat,native,post)
            if result["new_rows"]!=count or result["new_sessions"]!=2:raise ValueError("new identity count")
            cc.same_db(reference,recovered)
            recoveredref=sb.publish(recovered,currentref)
            cc.same_db(reference,sb.current)
            if r.sha_file(native)!=native_sha or r.sha_file(post)!=postsha or cc.file_ref(rotated)!=rotatedref:
                raise ValueError("preserved generation changed")
            reports.append({"role":role,**result,"cold_removed_on_copy":removed,"fixed_path_restore_exact":True,
                            "independent_reference_exact":True,"old_and_post_preserved":True,
                            "restored_bytes":recoveredref["bytes"],"synthetic_new_commits":count})
    return {"version":VERSION,"roles":reports,"seconds":round(time.monotonic()-begin,3),
            "cpu_seconds":round(time.process_time()-cpu,3),"max_rss_kib":resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            "sandbox_only":True,"live_rotation":False}

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--root",type=Path,required=True)
    import json
    print(json.dumps(rehearsal(p.parse_args().root),sort_keys=True),flush=True)
