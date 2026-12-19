"""R2-NEW.104: lossless copy-only compaction of a complete bounded pack chain."""
import argparse,hashlib,heapq,json,os,resource,shutil,sqlite3,tempfile,time
from contextlib import ExitStack,closing
from datetime import datetime,timezone
from itertools import zip_longest
from pathlib import Path
from collectors import ctrader_archive_reader as r,ctrader_archive_multipack as m
from collectors import ctrader_spot_pack as spot,ctrader_depth_pack as depth
from collectors import ctrader_archive_chain_rehearsal as chain,ctrader_archive_wal_rehearsal as w
from collectors.ctrader_archive_rotation_rehearsal import backup,check,same
VERSION="R2-NEW.104"
PROVENANCE="""CREATE TABLE consolidation_sources(sha TEXT PRIMARY KEY,metadata TEXT NOT NULL) WITHOUT ROWID;
CREATE TABLE consolidation_sessions(sha TEXT NOT NULL REFERENCES consolidation_sources(sha),role TEXT NOT NULL,session TEXT NOT NULL,original TEXT NOT NULL,PRIMARY KEY(sha,role,session)) WITHOUT ROWID;"""

def roles(kind):
    if kind=="spot":return ("main","extra")
    if kind=="depth":return ("depth",)
    raise ValueError("kind")

def plan(refs,threshold=8):
    count=len(refs);size=sum(Path(p).stat().st_size for p,_ in refs)
    if count<2:return {"action":"keep","pack_count":count,"input_bytes":size}
    if size>spot.CAP:return {"action":"tiered_catalog_required","pack_count":count,"input_bytes":size}
    return {"action":"consolidate" if count>=threshold else "keep","pack_count":count,"input_bytes":size}

def validated_inputs(stack,kind,refs,*,lower=0,predecessor=None,expected_upper=None):
    if not 2<=len(refs)<=m.MAX_PACKS:raise ValueError("chain length")
    seen=set();upper=lower;prev=predecessor;old={role:{} for role in roles(kind)};out=[]
    for path,sha in refs:
        path=Path(path).resolve(strict=True)
        if path in seen or r.sha_file(path)!=sha:raise ValueError("pack SHA/duplicate")
        seen.add(path);db=stack.enter_context(r.ro(path));db.execute("PRAGMA cache_size=-512")
        meta,lo,end,parent=m.pack_meta(db,roles(kind)[0])
        if lo!=upper or parent!=prev:raise ValueError("chain gap/overlap/predecessor")
        for role in roles(kind):
            now=m.session_rows(db,role);m.progress(old[role],now,role);old[role]=now
        out.append((db,sha,meta,lo,end));upper=end;prev=sha
    if expected_upper is not None and upper!=expected_upper:raise ValueError("chain upper bound")
    return out,upper

def add_provenance(dst,src,sha,kind):
    def exact(table,columns,row,keys):
        dst.execute("INSERT OR IGNORE INTO "+table+" VALUES ("+",".join("?" for _ in row)+")",row)
        where=" AND ".join(k+"=?" for k in keys)
        if dst.execute("SELECT "+columns+" FROM "+table+" WHERE "+where,row[:len(keys)]).fetchone()!=row:
            raise ValueError("provenance conflict")
    names={x[0] for x in src.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if ("consolidation_sources" in names)!=("consolidation_sessions" in names):raise ValueError("incomplete provenance")
    if "consolidation_sources" in names:
        for row in src.execute("SELECT sha,metadata FROM consolidation_sources"):
            exact("consolidation_sources","sha,metadata",row,("sha",))
        for row in src.execute("SELECT sha,role,session,original FROM consolidation_sessions"):
            exact("consolidation_sessions","sha,role,session,original",row,("sha","role","session"))
    metadata=json.dumps(src.execute("SELECT key,value FROM metadata ORDER BY key").fetchall(),separators=(",",":"))
    exact("consolidation_sources","sha,metadata",(sha,metadata),("sha",))
    if kind=="spot":rows=src.execute("SELECT role,session,original FROM sessions")
    else:rows=src.execute("SELECT 'depth',id,original FROM sessions")
    for row in rows:exact("consolidation_sessions","sha,role,session,original",(sha,*row),("sha","role","session"))

def consolidate(kind,refs,dest,*,floor=spot.FLOOR,lower=0,predecessor=None,expected_upper=None):
    """Complete bounded chain; default legacy prefix. Preserve all old files."""
    roles(kind)
    if type(lower) is not int or lower<0 or lower%spot.DAY:raise ValueError("chain lower bound")
    if (lower==0 and predecessor is not None) or (lower!=0 and (not isinstance(predecessor,str) or len(predecessor)!=64 or any(x not in '0123456789abcdef' for x in predecessor))):raise ValueError("chain anchor")
    refs=list(refs);dest=Path(dest);module=spot if kind=="spot" else depth
    if dest.exists() or plan(refs)["input_bytes"]>spot.CAP:raise ValueError("destination or pack cap")
    if shutil.disk_usage(dest.parent).free<floor+spot.CAP:raise ValueError("space floor")
    fd,tmp=tempfile.mkstemp(prefix=".ctrader-consolidation-",dir=dest.parent);os.close(fd);start=time.monotonic()
    try:
        with ExitStack() as stack,closing(sqlite3.connect(tmp)) as new:
            inputs,upper=validated_inputs(stack,kind,refs,lower=lower,predecessor=predecessor,expected_upper=expected_upper)
            new.execute("PRAGMA foreign_keys=ON");new.executescript(module.SCHEMA+PROVENANCE)
            latest=inputs[-1][0]
            with new:
                if kind=="spot":new.executemany("INSERT INTO sessions VALUES (?,?,?)",latest.execute("SELECT role,session,original FROM sessions"))
                else:new.executemany("INSERT INTO sessions VALUES (?,?)",latest.execute("SELECT id,original FROM sessions"))
                for db,sha,meta,lo,hi in inputs:
                    add_provenance(new,db,sha,kind)
                    # Preserve compressed block bytes and all index metadata.
                    q="SELECT role,session,first_seq,last_seq,utc_day,first_received,last_received,n,raw_bytes,sha256,payload FROM blocks" if kind=="spot" else "SELECT session,first_seq,last_seq,utc_day,first_received,last_received,n,raw_bytes,sha256,payload FROM blocks"
                    new.executemany("INSERT INTO blocks VALUES ("+",".join("?" for _ in range(11 if kind=="spot" else 10))+")",db.execute(q))
                    if os.stat(tmp).st_size>spot.CAP:raise ValueError("pack cap")
            report={}
            for role in roles(kind):
                streams=[m.bounded_cold(db,role,meta,lo,hi) for db,_,meta,lo,hi in inputs]
                expected=r.ordered(heapq.merge(*streams,key=lambda x:x[:2]))
                actual=module.unpack(new,role) if kind=="spot" else module.unpack(new)
                digest=hashlib.sha256();n=0;days={}
                for x,y in zip_longest(expected,r.ordered(actual)):
                    if x!=y:raise ValueError("consolidated stream disagreement")
                    digest.update(module.canon(x));n+=1
                    day=x[2]//spot.DAY;days[day]=days.get(day,0)+1
                where=" WHERE role=?" if kind=="spot" else ""
                blocks=new.execute("SELECT count(*) FROM blocks"+where,(role,) if kind=="spot" else ()).fetchone()[0]
                report[role]={"ticks" if kind=="spot" else "events":n,"sessions":len(m.session_rows(new,role)),"blocks":blocks,
                              "days":sorted([d,v] for d,v in days.items()),"canonical_stream_sha256":digest.hexdigest()}
            with new:
                meta={"version":module.VERSION,"chain_version":m.VERSION,"lower_bound_received_us_inclusive":lower,
                      "cutoff_received_us_exclusive":upper,"previous_pack_sha256":predecessor,"consolidation_version":VERSION,
                      "source_shas":[sha for _,sha,_,_,_ in inputs],"created_at":datetime.now(timezone.utc).isoformat(),
                      "report":report if kind=="spot" else report["depth"]}
                new.executemany("INSERT INTO metadata VALUES (?,?)",[(k,json.dumps(v,sort_keys=True)) for k,v in meta.items()])
            check(new)
            history=new.execute("SELECT count(*) FROM consolidation_sources").fetchone()[0]
            snapshots=new.execute("SELECT count(*) FROM consolidation_sessions").fetchone()[0]
        if os.stat(tmp).st_size>spot.CAP:raise ValueError("pack cap")
        with open(tmp,'rb') as f:os.fsync(f.fileno())
        os.link(tmp,dest)
        dfd=os.open(dest.parent,os.O_RDONLY|os.O_DIRECTORY)
        try:os.fsync(dfd)
        finally:os.close(dfd)
        return {"sha256":r.sha_file(dest),"bytes":dest.stat().st_size,"input_bytes":sum(Path(p).stat().st_size for p,_ in refs),
                "source_history":history,"source_session_snapshots":snapshots,"report":report,"seconds":round(time.monotonic()-start,3)}
    finally:os.unlink(tmp)

def replace_chain(path,role,expected,new,fault=None):
    """Only sandbox pointer CAS. Validate identical complete cold streams,
    cutoff and final session metadata; originals remain available to readers.
    """
    generation,refs=expected;kind="depth" if role=="depth" else "spot"
    p,sha=new
    with ExitStack() as stack:
        inputs,upper=validated_inputs(stack,kind,refs)
        if r.sha_file(Path(p))!=sha:raise ValueError("replacement SHA")
        out=stack.enter_context(r.ro(Path(p)))
        meta,lo,hi,parent=m.pack_meta(out,role)
        if lo!=0 or hi!=upper or parent is not None:raise ValueError("replacement interval")
        if meta.get("source_shas")!=[d for _,d,_,_,_ in inputs]:raise ValueError("replacement lineage")
        for rr in roles(kind):
            if m.session_rows(out,rr)!=m.session_rows(inputs[-1][0],rr):raise ValueError("replacement sessions")
            streams=[m.bounded_cold(db,rr,mm,l,u) for db,_,mm,l,u in inputs]
            same(r.ordered(heapq.merge(*streams,key=lambda x:x[:2])),m.bounded_cold(out,rr,meta,lo,hi),"replacement stream")
    with closing(w.conn(path)) as c:
        with c:
            c.execute("BEGIN IMMEDIATE")
            if chain.state(c)!=expected:raise ValueError("stale chain")
            c.execute("UPDATE rehearsal_chain SET generation=?,refs=? WHERE id=1",(generation+1,json.dumps([tuple(new)])))
            if fault=="before":raise w.Injected("before replacement")
        if fault=="after":raise w.Injected("after replacement")

def rollback_pointer(path,expected,old,new):
    # The exact equivalence was validated in replace_chain. Recheck original
    # file digests; only a serialized sandbox owner may revert pointer.
    if old[0]+1!=expected[0]:raise ValueError("rollback generation")
    for p,s in old[1]+[new]:
        if r.sha_file(Path(p))!=s:raise ValueError("rollback SHA")
    with r.ro(Path(new[0])) as db:
        metadata={k:json.loads(v) for k,v in db.execute("SELECT key,value FROM metadata")}
        if metadata.get("source_shas")!=[s for _,s in old[1]]:raise ValueError("rollback lineage")
    with closing(w.conn(path)) as db:
        with db:
            db.execute("BEGIN IMMEDIATE")
            if chain.state(db)!=expected or expected[1]!=[new]:raise ValueError("stale rollback")
            db.execute("UPDATE rehearsal_chain SET generation=?,refs=? WHERE id=1",(expected[0]+1,json.dumps(old[1])))

def rehearsal(root,split,end):
    os.umask(0o077);start=time.monotonic();cpu=time.process_time()
    with tempfile.TemporaryDirectory(prefix="ctrader-consolidation-104-",dir=root/"private") as tmp:
        folder=Path(tmp);results={};chains={};newrefs={}
        for kind in ("spot","depth"):
            p=folder/(kind+"-1.sqlite");q=folder/(kind+"-2.sqlite");z=folder/(kind+"-merged.sqlite")
            x=m.build_window(root,kind,p,0,split);y=m.build_window(root,kind,q,split,end,x["sha256"])
            refs=[(str(p),x["sha256"]),(str(q),y["sha256"])]
            result=consolidate(kind,refs,z);chains[kind]=refs;newrefs[kind]=(str(z),result["sha256"]);results[kind]=result
        # Real extra copy with physical hot historical rows absent: use exact
        # old-chain comparison before deleting only in this isolated clone.
        role="extra";_,rel,t,cols,*_=r.spec(role);base=folder/"baseline"/rel;path=folder/"working"/rel
        backup_sha=backup(root/rel,base);path.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(base,path);os.chmod(path,0o600)
        if r.sha_file(path)!=backup_sha:raise ValueError("clone SHA")
        oldrefs=chains["spot"];new=newrefs["spot"]
        with ExitStack() as stack:
            ins,_=validated_inputs(stack,"spot",oldrefs);db=stack.enter_context(r.ro(base))
            streams=[m.bounded_cold(p,role,meta,lo,hi) for p,_,meta,lo,hi in ins]
            same(db.execute("SELECT "+cols+" FROM "+t+" WHERE received_us<? ORDER BY session,seq",(end,)),
                 r.ordered(heapq.merge(*streams,key=lambda x:x[:2])),"native closed coverage")
        chain.init(path)
        # Pointer and physical test deletion in a single transaction on the clone.
        with closing(w.conn(path)) as c:
            with c:
                c.execute("UPDATE rehearsal_chain SET generation=1,refs=? WHERE id=1",(json.dumps(oldrefs),))
                removed=c.execute("DELETE FROM "+t+" WHERE received_us<?",(end,)).rowcount
        s1=chain.read_state(path)
        # Old reader pins generation1. Replacement happens before it consumes
        # the stream, and old files stay untouched.
        with chain.snapshot(path,role) as (ss,rows,g,n),r.ro(base) as orig:
            if (g,n)!=(1,2):raise ValueError("old generation")
            try:replace_chain(path,role,s1,new,fault="before")
            except w.Injected:pass
            if chain.read_state(path)!=s1:raise ValueError("precommit replacement")
            try:replace_chain(path,role,s1,new,fault="after")
            except w.Injected:pass
            s2=chain.read_state(path)
            if s2!=(2,[new]):raise ValueError("postcommit replacement")
            same(rows,r.hot_rows(orig,role),"old pinned reader")
        new_verified=chain.verify(path,base,role,end)
        rollback_pointer(path,s2,s1,new)
        rolled=chain.verify(path,base,role,end)
        if (new_verified["generation"],new_verified["packs"],rolled["generation"],rolled["packs"])!=(2,1,3,2) or new_verified["sha256"]!=rolled["sha256"]:raise ValueError("rollback mismatch")
        with closing(w.conn(path)) as c:check(c)
        if r.sha_file(base)!=backup_sha:raise ValueError("baseline changed")
        return {"version":VERSION,"results":results,"pointer":{"removed_clone_only":removed,"old_reader_exact":True,
                "new":new_verified,"rollback":rolled,"faults":["replace_precommit","replace_postcommit"],"old_packs_retained":True},
                "seconds":round(time.monotonic()-start,3),"cpu_seconds":round(time.process_time()-cpu,3),
                "max_rss_kib":resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,"live_rotation":False}
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--root",type=Path,required=True)
    p.add_argument("--split",required=True);p.add_argument("--end",required=True)
    a=p.parse_args()
    def utc(s):return int(datetime.strptime(s,"%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp()*1e6)
    print(json.dumps(rehearsal(a.root,utc(a.split),utc(a.end)),sort_keys=True),flush=True)
if __name__=="__main__":main()
