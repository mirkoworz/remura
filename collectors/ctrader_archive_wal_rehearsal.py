"""R2-NEW.101: sandbox-only WAL rotation, resumable batches and fault rehearsal."""
import argparse,hashlib,json,os,resource,shutil,sqlite3,tempfile,threading,time
from contextlib import closing,contextmanager
from itertools import islice,zip_longest
from pathlib import Path
from collectors import ctrader_archive_reader as r,ctrader_archive_multipack as m
from collectors.ctrader_archive_rotation_rehearsal import backup,check,same
VERSION="R2-NEW.101"
BATCH=512
SIM="zz-rehearsal-101"
class Injected(RuntimeError):pass

def conn(path):
    c=sqlite3.connect(path,timeout=10)
    c.execute("PRAGMA foreign_keys=ON")
    return c

def init(path):
    with closing(conn(path)) as c:
        c.execute("PRAGMA journal_mode=WAL")
        with c:c.execute("CREATE TABLE rehearsal_pointer(id INTEGER PRIMARY KEY CHECK(id=1), pack TEXT, sha TEXT)")
        with c:c.execute("INSERT INTO rehearsal_pointer VALUES (1,NULL,NULL)")

def simrow(role,n,cutoff):
    receipt=cutoff-100+n if n<=2 else cutoff+n
    if role=="depth":return (SIM,n,receipt,'{"up":[],"gone":[]}')
    return (SIM,n,receipt,receipt//1000,receipt//1000,"simulation",100000+n%100,100002+n%100,2,0)

def writer(path,role,cutoff,stop,ready,stats,errors):
    _,_,t,cols,st,_,pk,count=r.spec(role)
    n=0
    try:
        with closing(conn(path)) as c:
            c.execute("PRAGMA busy_timeout=100")
            while not stop.is_set():
                start=time.monotonic()
                try:
                    with c:
                        c.execute("BEGIN IMMEDIATE")
                        if n==0:
                            if role=="depth":c.execute("INSERT INTO sessions VALUES (?,?,?,?,?,?,?,?,?)",(SIM,"simulation","REHEARSAL",cutoff-1000,None,"recording",0,None,1))
                            else:c.execute("INSERT INTO ctrader_sessions VALUES (?,?,?,?,?,?,?,?)",(SIM,"simulation","REHEARSAL",cutoff-1000,cutoff-999,None,"recording",0))
                        batch=[simrow(role,i,cutoff) for i in range(n+1,n+9)]
                        c.executemany("INSERT INTO "+t+" ("+cols+") VALUES ("+",".join("?" for _ in cols.split(","))+")",batch)
                        if role=="depth":c.execute("UPDATE sessions SET events=?,last_received_us=? WHERE id=?",(n+8,batch[-1][2],SIM))
                        else:c.execute("UPDATE ctrader_sessions SET ticks=? WHERE session=?",(n+8,SIM))
                    n+=8;stats["written"]=n;stats["commits"]+=1
                    stats["max_commit_ms"]=max(stats["max_commit_ms"],round((time.monotonic()-start)*1000,3))
                    ready.set()
                except sqlite3.OperationalError as e:
                    if "locked" not in str(e).lower() and "busy" not in str(e).lower():raise
                    stats["busy_retries"]+=1
                stop.wait(.025)
    except BaseException as e:errors.append(repr(e));ready.set()

def pack_stream(pack,sha,role):
    if r.sha_file(pack)!=sha:raise ValueError("pack SHA")
    with r.ro(pack) as db:
        meta,lo,hi,prev=m.pack_meta(db,role)
        if lo!=0 or prev is not None:raise ValueError("first pack only")
        yield from m.bounded_cold(db,role,meta,lo,hi)

def publish(path,pack,sha,fail=False):
    with closing(conn(path)) as c:
        with c:
            c.execute("BEGIN IMMEDIATE")
            c.execute("UPDATE rehearsal_pointer SET pack=?,sha=? WHERE id=1",(str(pack),sha))
            if fail:raise Injected("before pointer commit")

def pointer(path):
    with r.ro(path) as c:return c.execute("SELECT pack,sha FROM rehearsal_pointer WHERE id=1").fetchone()

@contextmanager
def snapshot(path,role):
    _,_,_,_,st,scols,pk,_=r.spec(role)
    with r.ro(path) as hot:
        p,sha=hot.execute("SELECT pack,sha FROM rehearsal_pointer WHERE id=1").fetchone() # pins WAL snapshot
        if p is None:
            ss={s[0]:s for s in hot.execute("SELECT "+scols+" FROM "+st+" ORDER BY "+pk)}
            yield ss,r.validated(r.hot_rows(hot,role),ss,role),False
        else:
            p=Path(p)
            if r.sha_file(p)!=sha:raise ValueError("pack SHA")
            with r.ro(p) as pack:
                meta,lo,hi,prev=m.pack_meta(pack,role)
                if lo!=0 or prev is not None:raise ValueError("first pack only")
                ss=r.snapshots(hot,pack,role)
                rows=r.validated(r.merge(m.bounded_cold(pack,role,meta,lo,hi),r.hot_rows(hot,role)),ss,role)
                yield ss,rows,True

def verify(path,base,role,cutoff,started=None):
    mod,*_=r.spec(role);h=hashlib.sha256();n=0
    with snapshot(path,role) as (ss,rows,active),r.ro(base) as original:
        ix=6 if role=="depth" else 7
        written=ss[SIM][ix] if SIM in ss else 0
        def expected():
            yield from r.hot_rows(original,role)
            for i in range(1,written+1):yield simrow(role,i,cutoff)
        for a,b in zip_longest(rows,expected()):
            if a!=b:raise ValueError("snapshot stream mismatch")
            h.update(mod.canon(a));n+=1
            if n==1 and started is not None:started.set()
        return {"rows":n,"writer_rows_in_snapshot":written,"archive_active":active,"sha256":h.hexdigest()}

def change_batches(path,role,pack,sha,restore=False,fault=None):
    _,_,t,cols,*_=r.spec(role)
    select="SELECT "+cols+" FROM "+t+" WHERE session=? AND seq=?"
    delete="DELETE FROM "+t+" WHERE session=? AND seq=?"
    insert="INSERT INTO "+t+" ("+cols+") VALUES ("+",".join("?" for _ in cols.split(","))+")"
    stream=iter(pack_stream(pack,sha,role));total=changed=0;worst=0;wal_peak=0
    with closing(conn(path)) as c:
        while True:
            batch=list(islice(stream,BATCH))
            if not batch:break
            start=time.monotonic()
            with c:
                c.execute("BEGIN IMMEDIATE")
                active=c.execute("SELECT pack,sha FROM rehearsal_pointer WHERE id=1").fetchone()
                if active!=(str(pack),sha):raise ValueError("pointer mismatch")
                for row in batch:
                    cur=c.execute(select,row[:2]).fetchone()
                    if cur is not None and cur!=row:raise ValueError("identity conflict")
                    if restore and cur is None:c.execute(insert,row);changed+=1
                    elif not restore and cur is not None:c.execute(delete,row[:2]);changed+=1
                if fault=="before":raise Injected("before batch commit")
            total+=len(batch);worst=max(worst,(time.monotonic()-start)*1000)
            wal=Path(str(path)+"-wal")
            if wal.exists():wal_peak=max(wal_peak,wal.stat().st_size)
            if fault=="after":raise Injected("after batch commit")
    return {"pack_rows":total,"changed":changed,"max_batch_ms":round(worst,3),"wal_peak_bytes_sampled":wal_peak}

def run_role(root,folder,role,pack,sha,*,change_batches_fn=None):
    change = change_batches_fn or change_batches
    _,rel,t,cols,*_=r.spec(role)
    source=root/rel;base=folder/"baseline"/rel;path=folder/"working"/rel
    backup_sha=backup(source,base)
    path.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(base,path);os.chmod(path,0o600)
    if r.sha_file(path)!=backup_sha:raise ValueError("clone SHA")
    with r.ro(pack) as db:_,lo,cutoff,prev=m.pack_meta(db,role)
    if lo!=0 or prev is not None:raise ValueError("first pack only")
    with r.ro(base) as b:
        if b.execute("SELECT count(*) FROM "+t+" WHERE session=?",(SIM,)).fetchone()[0]:raise ValueError("simulation ID collision")
        same(b.execute("SELECT "+cols+" FROM "+t+" WHERE received_us<? ORDER BY session,seq",(cutoff,)),pack_stream(pack,sha,role),"initial closed rows mismatch")
    init(path)
    stats={"written":0,"commits":0,"busy_retries":0,"max_commit_ms":0}
    stop=threading.Event();ready=threading.Event();started=threading.Event();errors=[];read_result=[]
    w=threading.Thread(target=writer,args=(path,role,cutoff,stop,ready,stats,errors))
    w.start();rt=None;start=time.monotonic()
    def read_worker():
        try:read_result.append(verify(path,base,role,cutoff,started))
        except BaseException as e:errors.append(repr(e));started.set()
    try:
        if not ready.wait(15) or errors:raise ValueError("writer start failed")
        try:publish(path,pack,sha,True)
        except Injected:pass
        if pointer(path)!=(None,None):raise ValueError("pointer rollback")
        publish(path,pack,sha)
        rt=threading.Thread(target=read_worker);rt.start()
        if not started.wait(30) or errors:raise ValueError("reader start failed")
        writer_at_rotation=stats["written"]
        first=next(pack_stream(pack,sha,role),None)
        if first is None:raise ValueError("empty rehearsal pack")
        def first_present():
            with r.ro(path) as c:
                return c.execute("SELECT "+cols+" FROM "+t+" WHERE session=? AND seq=?",first[:2]).fetchone()
        if first_present()!=first:raise ValueError("first row absent before deletion")
        try:change(path,role,pack,sha,fault="before")
        except Injected:pass
        if first_present()!=first:raise ValueError("precommit delete not rolled back")
        try:change(path,role,pack,sha,fault="after")
        except Injected:pass
        if first_present() is not None:raise ValueError("postcommit delete not durable")
        before_resume=stats["written"]
        deleted=change(path,role,pack,sha)
        rt.join(120)
        if rt.is_alive() or errors or not read_result:raise ValueError("concurrent reader failed "+str(errors))
        if stats["written"]<=writer_at_rotation:raise ValueError("no concurrent writer progress")
        after_rotation=verify(path,base,role,cutoff)
        with r.ro(path) as c:
            late=c.execute("SELECT count(*) FROM "+t+" WHERE session=? AND received_us<?",(SIM,cutoff)).fetchone()[0]
            historical_left=c.execute("SELECT count(*) FROM "+t+" WHERE session<>? AND received_us<?",(SIM,cutoff)).fetchone()[0]
        if late!=2 or historical_left!=0:raise ValueError("late/rotation mismatch")
        try:change(path,role,pack,sha,restore=True,fault="after")
        except Injected:pass
        if first_present()!=first:raise ValueError("postcommit restore not durable")
        restored=change(path,role,pack,sha,restore=True)
        # Rotation owner serializes the operation; writer appends only. After
        # exact rehydration, switching off the pointer cannot hide any row.
        with closing(conn(path)) as c:
            with c:c.execute("UPDATE rehearsal_pointer SET pack=NULL,sha=NULL WHERE id=1")
        final_online=verify(path,base,role,cutoff)
    finally:
        stop.set();w.join(20)
        if rt is not None:rt.join(20)
    if w.is_alive() or errors:raise ValueError("worker failed "+str(errors))
    final=verify(path,base,role,cutoff)
    if final["archive_active"] or final["writer_rows_in_snapshot"]!=stats["written"]:raise ValueError("rollback/writer loss")
    with closing(conn(path)) as c:
        check(c);c.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    if r.sha_file(base)!=backup_sha:raise ValueError("baseline changed")
    return {"role":role,"writer":stats,"writer_at_rotation":writer_at_rotation,"writer_before_resume":before_resume,
            "reader_during_rotation":read_result[0],"after_rotation":after_rotation,"final_online":final_online,
            "final_native":final,"late_rows_preserved":late,"historical_rows_remaining_hot":historical_left,
            "delete_resume":deleted,"restore_resume":restored,"faults":["pointer_precommit","delete_precommit","delete_postcommit","restore_postcommit"],"seconds":round(time.monotonic()-start,3)}

def rehearse(root,spot,spot_sha,depth,depth_sha):
    os.umask(0o077);size=sum((root/r.spec(role)[1]).stat().st_size for role in r.ROLES)
    if shutil.disk_usage(root/"private").free<12*1024**3+5*size:raise ValueError("space floor")
    results=[];start=time.monotonic();cpu=time.process_time()
    with tempfile.TemporaryDirectory(prefix="ctrader-wal-101-",dir=root/"private") as tmp:
        for role in r.ROLES:
            p,sha=(depth,depth_sha) if role=="depth" else (spot,spot_sha)
            results.append(run_role(root,Path(tmp),role,p,sha))
            print(json.dumps(results[-1],sort_keys=True),flush=True)
    return {"version":VERSION,"roles":results,"seconds":round(time.monotonic()-start,3),"cpu_seconds":round(time.process_time()-cpu,3),"max_rss_kib":resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,"live_rotation":False}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--root",type=Path,required=True)
    p.add_argument("--spot-pack",type=Path,required=True);p.add_argument("--spot-sha256",required=True)
    p.add_argument("--depth-pack",type=Path,required=True);p.add_argument("--depth-sha256",required=True)
    a=p.parse_args()
    print(json.dumps(rehearse(a.root,a.spot_pack,a.spot_sha256,a.depth_pack,a.depth_sha256),sort_keys=True),flush=True)
if __name__=="__main__":main()
