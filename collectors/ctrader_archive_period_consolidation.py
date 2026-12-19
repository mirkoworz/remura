"""R2-NEW.106 — independent-period compaction and transactional pointer rehearsal.
All pointer operations target disposable SQLite copies only, never production.
Files are owner-managed immutable packs; no garbage collection or live adapter.
"""
import argparse, hashlib, heapq, json, os, re, resource, shutil, sqlite3, tempfile, threading, time
from contextlib import ExitStack, closing, contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from itertools import zip_longest
from pathlib import Path
from collectors import ctrader_archive_period_catalog as c, ctrader_archive_consolidation as con
from collectors import ctrader_archive_reader as r, ctrader_archive_multipack as m
from collectors import ctrader_archive_wal_rehearsal as w, ctrader_spot_pack as spot
from collectors.ctrader_archive_rotation_rehearsal import backup, check, same

VERSION="R2-NEW.106"
MANIFEST=re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,199}\.json")

@dataclass(frozen=True)
class ManifestRef:
    name:str
    sha:str

@dataclass(frozen=True)
class Proof:
    before:ManifestRef
    after:ManifestRef
    index:int

def load(folder,ref):
    folder=Path(folder)
    if not MANIFEST.fullmatch(ref.name) or not c.digest(ref.sha):raise ValueError("manifest reference")
    p=folder/ref.name
    if p.is_symlink() or p.resolve(strict=True).parent!=folder.resolve(strict=True):raise ValueError("manifest path")
    return c.load(p,ref.sha)

def consolidate_period(folder,cat,index,dest,*,floor=spot.FLOOR):
    """Reuse exact .104 codec and provenance; keep anchor of the selected period."""
    if type(index) is not int or not 0<=index<len(cat.periods):raise ValueError("period index")
    folder=Path(folder);dest=Path(dest)
    if dest.parent.resolve()!=folder.resolve() or not c.NAME.fullmatch(dest.name):raise ValueError("destination")
    p=cat.periods[index]
    refs=[(c.verified_path(folder,x),x.sha256) for x in p.packs]
    result=con.consolidate(cat.kind,refs,dest,floor=floor,lower=p.lower,
                           predecessor=c.anchor(cat.kind,p.lower),expected_upper=p.upper)
    periods=list(cat.periods);periods[index]=c.Period(p.lower,p.upper,(c.describe(dest),))
    return c.encode_manifest(cat.kind,periods,cat),result

def transition(folder,before,after,index):
    """Validate immutable generation relationship, exact streams, all intermediate
    provenance (including inherited lineage), and unchanged successor references.
    No pointer lock is held during verification.
    """
    folder=Path(folder);a,b=load(folder,before),load(folder,after)
    if type(index) is not int or not 0<=index<len(a.periods):raise ValueError("period index")
    if a.kind!=b.kind or b.generation!=a.generation+1 or b.previous!=a.sha256 or len(a.periods)!=len(b.periods):
        raise ValueError("manifest lineage")
    if a.periods[:index]!=b.periods[:index] or a.periods[index+1:]!=b.periods[index+1:]:raise ValueError("other periods changed")
    old,new=a.periods[index],b.periods[index]
    if (old.lower,old.upper)!=(new.lower,new.upper) or len(old.packs)<2 or len(new.packs)!=1:raise ValueError("period replacement shape")
    refs=[(c.verified_path(folder,x),x.sha256) for x in old.packs]
    outpath=c.verified_path(folder,new.packs[0])
    fd,tmp=tempfile.mkstemp(prefix=".provenance-106-",dir=folder);os.close(fd)
    try:
        with ExitStack() as stack,closing(sqlite3.connect(tmp)) as provenance:
            inputs,upper=con.validated_inputs(stack,a.kind,refs,lower=old.lower,
                         predecessor=c.anchor(a.kind,old.lower),expected_upper=old.upper)
            out=stack.enter_context(r.ro(outpath));check(out)
            meta,lo,hi,anchor=m.pack_meta(out,c.roles(a.kind)[0])
            if (lo,hi,anchor)!=(old.lower,old.upper,c.anchor(a.kind,old.lower)) or meta.get("source_shas")!=[x.sha256 for x in old.packs]:
                raise ValueError("replacement anchor/lineage")
            provenance.execute("PRAGMA foreign_keys=ON");provenance.executescript(con.PROVENANCE)
            for db,sha,*_ in inputs:con.add_provenance(provenance,db,sha,a.kind)
            for table,order in (("consolidation_sources","sha"),("consolidation_sessions","sha,role,session")):
                q="SELECT * FROM "+table+" ORDER BY "+order
                same(provenance.execute(q),out.execute(q),"replacement provenance")
            for role in c.roles(a.kind):
                if m.session_rows(inputs[-1][0],role)!=m.session_rows(out,role):raise ValueError("replacement sessions")
                streams=[m.bounded_cold(db,role,mm,l,u) for db,_,mm,l,u in inputs]
                same(r.ordered(heapq.merge(*streams,key=lambda x:x[:2])),m.bounded_cold(out,role,meta,lo,hi),"replacement stream")
    finally:os.unlink(tmp)
    return Proof(before,after,index)

def init(path,folder,ref):
    """Sandbox only. Pointer lives inside the same WAL snapshot as hot data."""
    cat=load(folder,ref)
    for p in cat.periods:
        for x in p.packs:c.verified_path(Path(folder),x)
    with closing(w.conn(path)) as db:
        db.execute("PRAGMA journal_mode=WAL")
        with db:
            db.execute("CREATE TABLE rehearsal_catalog_pointer(id INTEGER PRIMARY KEY CHECK(id=1),generation INTEGER NOT NULL,manifest TEXT NOT NULL,sha TEXT NOT NULL)")
            db.execute("INSERT INTO rehearsal_catalog_pointer VALUES (1,1,?,?)",(ref.name,ref.sha))

def state(db):
    gen,name,sha=db.execute("SELECT generation,manifest,sha FROM rehearsal_catalog_pointer WHERE id=1").fetchone()
    return gen,ManifestRef(name,sha)

def read_state(path):
    with r.ro(path) as db:return state(db)

def switch(path,folder,expected,proof,*,rollback=False,fault=None):
    """Single maintenance owner; append-only hot writer. Proof is produced by
    transition on immutable files. Rehash changed packs before CAS. No deletion.
    """
    old,new=(proof.after,proof.before) if rollback else (proof.before,proof.after)
    if expected[1]!=old:raise ValueError("unexpected transition direction")
    for ref in (old,new):
        cat=load(folder,ref)
        for pack in cat.periods[proof.index].packs:c.verified_path(Path(folder),pack)
    t=time.monotonic()
    with closing(w.conn(path)) as db:
        with db:
            db.execute("BEGIN IMMEDIATE")
            if state(db)!=expected:raise ValueError("stale catalog pointer")
            db.execute("UPDATE rehearsal_catalog_pointer SET generation=?,manifest=?,sha=? WHERE id=1",
                       (expected[0]+1,new.name,new.sha))
            if fault=="before":raise w.Injected("before catalog commit")
        if fault=="after":raise w.Injected("after catalog commit")
    return round((time.monotonic()-t)*1000,3)

@contextmanager
def snapshot(path,folder,role):
    """Pin pointer and hot rows in one read transaction; old pack files retained."""
    _,_,_,_,st,scols,pk,_=r.spec(role)
    with ExitStack() as stack:
        hot=stack.enter_context(r.ro(path));gen,ref=state(hot)
        cat=load(folder,ref)
        if role not in c.roles(cat.kind) or sum(len(p.packs) for p in cat.periods)>c.MAX_AUDIT_PACKS:raise ValueError("audit role/fan-in")
        ss={s[0]:s for s in hot.execute("SELECT "+scols+" FROM "+st+" ORDER BY "+pk)}
        streams,old=[],{}
        for period in cat.periods:
            a,old=c.period_streams(stack,Path(folder),cat.kind,period,role,hot,old)
            streams.extend(a)
        stats={"cold_only":0,"replicas":0,"hot_pre_cutoff_unpacked":0,"hot_tail":0}
        stream=r.validated(m.merge_hot(r.ordered(heapq.merge(*streams,key=lambda x:x[:2])),
                      r.hot_rows(hot,role),cat.ends[-1],stats),ss,role)
        yield ss,stream,gen,cat.generation,stats

def verify_pinned(pinned,base,role,cutoff):
    ss,rows,gen,catalog_generation,stats=pinned
    module,*_=r.spec(role);h=hashlib.sha256();n=0
    written=ss[w.SIM][6 if role=="depth" else 7] if w.SIM in ss else 0
    with r.ro(base) as original:
        def expected():
            yield from r.hot_rows(original,role)
            for i in range(1,written+1):yield w.simrow(role,i,cutoff)
        for x,y in zip_longest(rows,expected()):
            if x!=y:raise ValueError("pinned stream mismatch")
            h.update(module.canon(x));n+=1
    return {"rows":n,"writer_rows":written,"pointer_generation":gen,"catalog_generation":catalog_generation,"sha256":h.hexdigest(),**stats}

def rehearse(root,lower,split,upper,end):
    """Real extra hot clone, real spot packs from online main+extra backups,
    only target period physically removed on clone before simulated writer.
    Adjacent successor stays anchored to its own start throughout.
    """
    os.umask(0o077);start=time.monotonic();cpu=time.process_time();role="extra"
    if not 0<lower<split<upper<end:raise ValueError("rehearsal windows")
    if shutil.disk_usage(root/"private").free<spot.FLOOR+spot.CAP+4*sum((root/r.spec(x)[1]).stat().st_size for x in ("main","extra")):raise ValueError("space floor")
    with tempfile.TemporaryDirectory(prefix="ctrader-period-concurrent-106-",dir=root/"private") as tmp:
        folder=Path(tmp);native=folder/"native";packs=folder/"packs";packs.mkdir();hashes={}
        for rr in ("main","extra"):
            _,rel,*_=r.spec(rr);hashes[rel]=backup(root/rel,native/rel)
        _,rel,t,cols,*_=r.spec(role);base=native/rel;working=folder/"working"/rel;working.parent.mkdir(parents=True)
        shutil.copyfile(base,working);os.chmod(working,0o600)
        if r.sha_file(working)!=hashes[rel]:raise ValueError("clone SHA")
        first=c.build_period(native,"spot",packs/"prefix.sqlite",0,lower)
        p=packs/"target-a.sqlite";q=packs/"target-b.sqlite"
        m.build_window(native,"spot",p,lower,split,c.anchor("spot",lower))
        x=c.describe(p);m.build_window(native,"spot",q,split,upper,x.sha256)
        target=c.Period(lower,upper,(x,c.describe(q)))
        successor=c.build_period(native,"spot",packs/"successor.sqlite",upper,end)
        cat=c.publish(packs/"catalog-v1.json",c.encode_manifest("spot",[first,target,successor]))
        before=ManifestRef("catalog-v1.json",cat.sha256);init(working,packs,before)
        # Exact source equality before deleting ONLY target rows in disposable clone, writer not yet started.
        with ExitStack() as stack:
            db=stack.enter_context(r.ro(base));streams,_=c.period_streams(stack,packs,"spot",target,role)
            same(db.execute("SELECT "+cols+" FROM "+t+" WHERE received_us>=? AND received_us<? ORDER BY session,seq",(lower,upper)),
                 r.ordered(heapq.merge(*streams,key=lambda x:x[:2])),"target native coverage")
        with closing(w.conn(working)) as db:
            with db:removed=db.execute("DELETE FROM "+t+" WHERE received_us>=? AND received_us<?",(lower,upper)).rowcount
        if removed<=0:raise ValueError("empty real target")
        stats={"written":0,"commits":0,"busy_retries":0,"max_commit_ms":0}
        stop=threading.Event();ready=threading.Event();errors=[]
        writer=threading.Thread(target=w.writer,args=(working,role,end,stop,ready,stats,errors));writer.start()
        phases={};wal_peak=0
        try:
            if not ready.wait(15) or errors:raise ValueError("writer start")
            s1=read_state(working);at_start=stats["written"]
            with snapshot(working,packs,role) as old_reader:
                raw,result=consolidate_period(packs,cat,1,packs/"target-consolidated.sqlite")
                new=c.publish(packs/"catalog-v2.json",raw);after=ManifestRef("catalog-v2.json",new.sha256)
                proof=transition(packs,before,after,1)
                if new.periods[2]!=successor or new.periods[0]!=first:raise ValueError("adjacent period changed")
                try:switch(working,packs,s1,proof,fault="before")
                except w.Injected:pass
                if read_state(working)!=s1:raise ValueError("precommit rollback")
                try:switch(working,packs,s1,proof,fault="after")
                except w.Injected:pass
                s2=read_state(working)
                if s2!=(2,after):raise ValueError("postcommit durability")
                try:switch(working,packs,s1,proof)
                except ValueError as exc:
                    if "stale catalog pointer" not in str(exc):raise
                else:raise ValueError("stale CAS accepted")
                phases["old_reader"]=verify_pinned(old_reader,base,role,end)
                wal=Path(str(working)+"-wal");wal_peak=max(wal_peak,wal.stat().st_size)
            at_switch=stats["written"]
            with snapshot(working,packs,role) as new_reader:
                try:switch(working,packs,s2,proof,rollback=True,fault="before")
                except w.Injected:pass
                if read_state(working)!=s2:raise ValueError("rollback precommit")
                try:switch(working,packs,s2,proof,rollback=True,fault="after")
                except w.Injected:pass
                if read_state(working)!=(3,before):raise ValueError("rollback postcommit")
                phases["new_reader"]=verify_pinned(new_reader,base,role,end)
                wal_peak=max(wal_peak,wal.stat().st_size)
            if stats["written"]<=at_switch or at_switch<=at_start:raise ValueError("no concurrent writer progress")
        finally:stop.set();writer.join(20)
        if writer.is_alive() or errors:raise ValueError("writer failure "+str(errors))
        with snapshot(working,packs,role) as final:phases["rollback_reader"]=verify_pinned(final,base,role,end)
        if phases["rollback_reader"]["writer_rows"]!=stats["written"] or phases["rollback_reader"]["hot_pre_cutoff_unpacked"]!=2:raise ValueError("late/writer mismatch")
        if [phases[x]["pointer_generation"] for x in ("old_reader","new_reader","rollback_reader")]!=[1,2,3]:raise ValueError("reader generation")
        if [phases[x]["catalog_generation"] for x in ("old_reader","new_reader","rollback_reader")]!=[1,2,1]:raise ValueError("catalog generation")
        with closing(w.conn(working)) as db:check(db);db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        if any(r.sha_file(native/rel)!=sha for rel,sha in hashes.items()):raise ValueError("baseline changed")
        if c.load(packs/before.name,before.sha)!=cat or c.load(packs/after.name,after.sha)!=new:raise ValueError("manifest changed")
        return {"version":VERSION,"result":result,"removed_target_clone_only":removed,"phases":phases,"writer":stats,"writer_at_start":at_start,"writer_after_switch":at_switch,
                "faults":["switch_precommit","switch_postcommit","rollback_precommit","rollback_postcommit"],"stale_CAS_refused":True,
                "successor_unchanged":True,"predecessor_unchanged":True,"sampled_wal_peak_bytes":wal_peak,
                "seconds":round(time.monotonic()-start,3),"cpu_seconds":round(time.process_time()-cpu,3),"max_rss_kib":resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                "live_rotation":False}

def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument("--root",type=Path,required=True)
    for name in ("lower","split","upper","end"):parser.add_argument("--"+name,required=True)
    a=parser.parse_args()
    def utc(s):return int(datetime.strptime(s,"%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp()*1e6)
    print(json.dumps(rehearse(a.root,*[utc(getattr(a,n)) for n in ("lower","split","upper","end")]),sort_keys=True),flush=True)

if __name__=="__main__":main()
