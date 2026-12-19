"""R2-NEW.103: isolated multi-pack pointer publication and adaptive WAL rotation."""
import argparse,hashlib,heapq,json,os,resource,shutil,tempfile,threading,time
from contextlib import ExitStack,closing,contextmanager
from datetime import datetime,timezone
from itertools import zip_longest
from pathlib import Path
from collectors import ctrader_archive_reader as r,ctrader_archive_multipack as m
from collectors import ctrader_archive_wal_rehearsal as w,ctrader_archive_adaptive_rehearsal as a
from collectors.ctrader_archive_rotation_rehearsal import backup,check,same
VERSION="R2-NEW.103"

def init(path):
    w.init(path)
    with closing(w.conn(path)) as c:
        with c:c.execute("CREATE TABLE rehearsal_chain(id INTEGER PRIMARY KEY CHECK(id=1),generation INTEGER NOT NULL,refs TEXT NOT NULL)")
        with c:c.execute("INSERT INTO rehearsal_chain VALUES (1,0,'[]')")

def state(c):
    generation,raw=c.execute("SELECT generation,refs FROM rehearsal_chain WHERE id=1").fetchone()
    refs=[tuple(x) for x in json.loads(raw)]
    return generation,refs

def read_state(path):
    with r.ro(path) as c:return state(c)

def pack_stream(pack,sha,role):
    if r.sha_file(Path(pack))!=sha:raise ValueError("pack SHA")
    with r.ro(Path(pack)) as db:
        meta,lo,hi,_=m.pack_meta(db,role)
        yield from m.bounded_cold(db,role,meta,lo,hi)

def append(path,role,expected,new,fault=None):
    """Verify chain adjacency, snapshots and exact hot replicas BEFORE CAS.
    All writers in this sandbox append only; single maintenance owner.
    """
    generation,refs=expected
    if len(refs)>=m.MAX_PACKS or tuple(new) in refs:raise ValueError("chain length/duplicate")
    pathstr,sha=new
    with ExitStack() as stack:
        hot=stack.enter_context(r.ro(path));upper=0;prev=None;old={}
        if state(hot)!=expected:raise ValueError("stale chain")
        for p,digest in refs+[tuple(new)]:
            p=Path(p)
            if r.sha_file(p)!=digest:raise ValueError("pack SHA")
            db=stack.enter_context(r.ro(p))
            meta,lo,end,parent=m.pack_meta(db,role)
            if lo!=upper or parent!=prev:raise ValueError("chain gap/overlap/predecessor")
            now=m.session_rows(db,role);m.progress(old,now,role);r.snapshots(hot,db,role)
            old=now;upper=end;prev=digest
        # The new pack must be an exact subset of currently hot rows. Extra
        # pre-cutoff late arrivals are deliberately NOT removed by date.
        _,_,t,cols,*_=r.spec(role)
        q="SELECT "+cols+" FROM "+t+" WHERE session=? AND seq=?"
        n=0
        for row in m.bounded_cold(db,role,meta,lo,end):
            if hot.execute(q,row[:2]).fetchone()!=row:raise ValueError("new pack not exact hot replica")
            n+=1
    with closing(w.conn(path)) as c:
        with c:
            c.execute("BEGIN IMMEDIATE")
            if state(c)!=expected:raise ValueError("stale chain")
            c.execute("UPDATE rehearsal_chain SET generation=?,refs=? WHERE id=1",(generation+1,json.dumps(refs+[tuple(new)])))
            if fault=="before":raise w.Injected("before chain append")
        if fault=="after":raise w.Injected("after chain append")
    return n

def pop_restored(path,role,expected,fault=None):
    """Retire only last pack after exact native rehydration; CAS transaction."""
    generation,refs=expected
    if not refs:raise ValueError("empty chain")
    pack,sha=refs[-1];_,_,t,cols,*_=r.spec(role)
    q="SELECT "+cols+" FROM "+t+" WHERE session=? AND seq=?"
    with r.ro(path) as hot:
        if state(hot)!=expected:raise ValueError("stale chain")
        for row in pack_stream(pack,sha,role):
            if hot.execute(q,row[:2]).fetchone()!=row:raise ValueError("pack not fully restored")
    with closing(w.conn(path)) as c:
        with c:
            c.execute("BEGIN IMMEDIATE")
            if state(c)!=expected:raise ValueError("stale chain")
            c.execute("UPDATE rehearsal_chain SET generation=?,refs=? WHERE id=1",(generation+1,json.dumps(refs[:-1])))
            if fault=="before":raise w.Injected("before chain retirement")
        if fault=="after":raise w.Injected("after chain retirement")

def mutate(path,role,expected,*,restore=False,fault=None):
    _,refs=expected
    if not refs:raise ValueError("empty chain")
    pack,sha=refs[-1];pack=Path(pack)
    def guard(db,p,s):
        if state(db)!=expected or refs[-1]!=(str(p),s):raise ValueError("stale chain")
    return a.adaptive_batches(path,role,pack,sha,restore=restore,fault=fault,
                              stream_factory=pack_stream,pointer_guard=guard)

@contextmanager
def snapshot(path,role):
    _,_,_,_,st,scols,pk,_=r.spec(role)
    with ExitStack() as stack:
        hot=stack.enter_context(r.ro(path));generation,refs=state(hot)
        current={s[0]:s for s in hot.execute("SELECT "+scols+" FROM "+st+" ORDER BY "+pk)}
        streams=[];upper=0;prev=None;old={}
        if len(refs)>m.MAX_PACKS:raise ValueError("pack limit")
        for p,sha in refs:
            p=Path(p)
            if r.sha_file(p)!=sha:raise ValueError("pack SHA")
            db=stack.enter_context(r.ro(p));db.execute("PRAGMA cache_size=-512")
            meta,lo,hi,parent=m.pack_meta(db,role)
            if lo!=upper or parent!=prev:raise ValueError("chain gap/overlap/predecessor")
            now=m.session_rows(db,role);m.progress(old,now,role)
            if r.snapshots(hot,db,role)!=current:raise ValueError("snapshot changed")
            streams.append(m.bounded_cold(db,role,meta,lo,hi))
            old=now;upper=hi;prev=sha
        cold=r.ordered(heapq.merge(*streams,key=lambda x:x[:2]))
        rows=r.validated(r.merge(cold,r.hot_rows(hot,role)),current,role)
        yield current,rows,generation,len(refs)

def verify(path,base,role,cutoff,ready=None,go=None):
    module,*_=r.spec(role);h=hashlib.sha256();n=0
    with snapshot(path,role) as (ss,rows,generation,packs),r.ro(base) as original:
        ix=6 if role=="depth" else 7
        written=ss[w.SIM][ix] if w.SIM in ss else 0
        if ready is not None:
            ready.set()
            if not go.wait(150):raise ValueError("reader barrier timeout")
        def expected():
            yield from r.hot_rows(original,role)
            for i in range(1,written+1):yield w.simrow(role,i,cutoff)
        for actual,exp in zip_longest(rows,expected()):
            if actual!=exp:raise ValueError("snapshot stream mismatch")
            n+=1;h.update(module.canon(actual))
        return {"rows":n,"writer_rows_in_snapshot":written,"generation":generation,"packs":packs,"sha256":h.hexdigest()}

def rehearsal(root,split,end):
    os.umask(0o077);role="extra";_,rel,t,_,*_=r.spec(role)
    size=(root/rel).stat().st_size
    if shutil.disk_usage(root/"private").free<12*1024**3+5*size:raise ValueError("space floor")
    start=time.monotonic();cpu=time.process_time()
    with tempfile.TemporaryDirectory(prefix="ctrader-multipack-wal-103-",dir=root/"private") as tmp:
        folder=Path(tmp);base=folder/"baseline"/rel;path=folder/"working"/rel
        backup_sha=backup(root/rel,base)
        path.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(base,path);os.chmod(path,0o600)
        if r.sha_file(path)!=backup_sha:raise ValueError("clone SHA")
        p=folder/"spot1.sqlite";q=folder/"spot2.sqlite"
        first=m.build_window(root,"spot",p,0,split)
        second=m.build_window(root,"spot",q,split,end,first["sha256"])
        x=(str(p),first["sha256"]);y=(str(q),second["sha256"])
        init(path)
        stats={"written":0,"commits":0,"busy_retries":0,"max_commit_ms":0}
        stop=threading.Event();writer_ready=threading.Event();errors=[]
        writer=threading.Thread(target=w.writer,args=(path,role,end,stop,writer_ready,stats,errors));writer.start()
        readers=[];pinned=[]
        def pin():
            ready=threading.Event();go=threading.Event();out=[]
            def run():
                try:out.append(verify(path,base,role,end,ready,go))
                except BaseException as e:errors.append(repr(e));ready.set()
            th=threading.Thread(target=run);th.start();readers.append((th,go))
            if not ready.wait(30) or errors:raise ValueError("reader pin failed")
            return th,go,out
        def finish(item):
            th,go,out=item;go.set();th.join(150)
            if th.is_alive() or errors or len(out)!=1:raise ValueError("reader failed "+str(errors))
            pinned.append(out[0])
        try:
            if not writer_ready.wait(15) or errors:raise ValueError("writer start failed")
            s0=read_state(path)
            append(path,role,s0,x);s1=read_state(path)
            d1=mutate(path,role,s1)
            reader1=pin() # one pack, then append second while reader pinned
            try:append(path,role,s1,y,fault="before")
            except w.Injected:pass
            if read_state(path)!=s1:raise ValueError("append precommit rollback")
            try:append(path,role,s1,y,fault="after")
            except w.Injected:pass
            s2=read_state(path)
            if s2!=(s1[0]+1,s1[1]+[y]):raise ValueError("append postcommit durability")
            reader1[1].set()
            try:mutate(path,role,s2,fault="after")
            except w.Injected:pass
            d2=mutate(path,role,s2);finish(reader1)
            full=verify(path,base,role,end)
            with r.ro(path) as c:
                late=c.execute("SELECT count(*) FROM "+t+" WHERE session=? AND received_us<?",(w.SIM,end)).fetchone()[0]
                old=c.execute("SELECT count(*) FROM "+t+" WHERE session<>? AND received_us<?",(w.SIM,end)).fetchone()[0]
            if late!=2 or old!=0:raise ValueError("late/rotation mismatch")
            try:pop_restored(path,role,s2)
            except ValueError as e:
                if "not fully restored" not in str(e):raise
            else:raise ValueError("unrestored pack retired")
            try:mutate(path,role,s2,restore=True,fault="after")
            except w.Injected:pass
            u2=mutate(path,role,s2,restore=True)
            reader2=pin() # two packs, then pop last when fully restored
            try:pop_restored(path,role,s2,fault="before")
            except w.Injected:pass
            if read_state(path)!=s2:raise ValueError("retire precommit rollback")
            try:pop_restored(path,role,s2,fault="after")
            except w.Injected:pass
            s3=read_state(path)
            if s3!=(s2[0]+1,s1[1]):raise ValueError("retire postcommit durability")
            reader2[1].set()
            u1=mutate(path,role,s3,restore=True);pop_restored(path,role,s3);finish(reader2)
            s4=read_state(path)
            if s4!=(4,[]):raise ValueError("final chain not empty")
        finally:
            stop.set()
            for th,go in readers:go.set();th.join(150)
            writer.join(20)
        if writer.is_alive() or errors:raise ValueError("workers failed "+str(errors))
        final=verify(path,base,role,end)
        if final["writer_rows_in_snapshot"]!=stats["written"] or final["packs"] or len(pinned)!=2 or [v["packs"] for v in pinned]!=[1,2]:raise ValueError("final verification")
        with closing(w.conn(path)) as c:check(c);c.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        if r.sha_file(base)!=backup_sha:raise ValueError("baseline changed")
        return {"version":VERSION,"writer":stats,"full_chain":full,"pinned_readers":pinned,"final":final,
                "late_preserved":late,"old_rows_remaining_hot":old,"delete":[d1,d2],"restore":[u2,u1],
                "pack_bytes":first["bytes"]+second["bytes"],"faults":["append_precommit","append_postcommit","delete_postcommit","restore_postcommit","retire_precommit","retire_postcommit"],"unrestored_retire_refused":True,
                "seconds":round(time.monotonic()-start,3),"cpu_seconds":round(time.process_time()-cpu,3),
                "max_rss_kib":resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,"live_rotation":False}
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--root",type=Path,required=True)
    p.add_argument("--split",required=True);p.add_argument("--end",required=True)
    args=p.parse_args()
    def utc(s):return int(datetime.strptime(s,"%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp()*1e6)
    print(json.dumps(rehearsal(args.root,utc(args.split),utc(args.end)),sort_keys=True),flush=True)
if __name__=="__main__":main()
