"""R2-NEW.107 — bounded fan-in global archive audit and receipt-range query.
Read-only native snapshot and immutable manifest; temporary compressed sorted
runs are disposable. No live adapter, pointer mutation, or rotation.
"""
import argparse,gzip,hashlib,heapq,json,os,resource,shutil,tempfile,time
from contextlib import ExitStack,contextmanager
from dataclasses import dataclass
from datetime import datetime,timezone
from itertools import zip_longest
from pathlib import Path
from collectors import ctrader_archive_period_catalog as c,ctrader_archive_multipack as m
from collectors import ctrader_archive_reader as r,ctrader_spot_pack as spot
from collectors.ctrader_archive_rotation_rehearsal import backup

VERSION="R2-NEW.107"
FANIN=4
MAX_FANIN=8
SCRATCH_CAP=1024**3
MAX_SESSIONS=50000
MAX_LINE=8*1024**2
MAX_RESULT_BYTES=8*1024**2
MAX_RESULT_ROWS=1000

@dataclass(frozen=True)
class Run:
    path:Path
    size:int
    rows:int
    sha:str

class Scratch:
    """Strict logical compressed-byte budget, best-effort filesystem floor."""
    def __init__(self,folder,cap,floor):
        self.folder=folder;self.cap=cap;self.floor=floor;self.used=0;self.peak=0;self.serial=0
    def reserve(self,n):
        if self.used+n>self.cap:raise ValueError("scratch byte cap")
        if shutil.disk_usage(self.folder).free<self.floor+n:raise ValueError("scratch disk floor")
        self.used+=n;self.peak=max(self.peak,self.used)
    def name(self):
        self.serial+=1;return self.folder/f"run-{self.serial:08d}.jsonl.gz"
    def remove(self,run):
        run.path.unlink();self.used-=run.size
        if self.used<0:raise ValueError("scratch accounting")

class Guard:
    def __init__(self,file,budget):
        self.file=file;self.budget=budget;self.name=str(file.name)
    def write(self,data):
        self.budget.reserve(len(data));n=self.file.write(data)
        if n!=len(data):raise OSError("short scratch write")
        return n
    def tell(self):return self.file.tell()
    def flush(self):return self.file.flush()

def write_run(budget,rows,module):
    path=budget.name();h=hashlib.sha256();n=0;before=budget.used
    with path.open("xb") as f:
        os.chmod(path,0o600)
        with gzip.GzipFile(filename="",mode="wb",fileobj=Guard(f,budget),compresslevel=1,mtime=0) as out:
            for row in r.ordered(rows):
                line=module.canon(row)
                if len(line)>MAX_LINE:raise ValueError("scratch row cap")
                h.update(line);n+=1;out.write(line)
    size=path.stat().st_size
    if budget.used-before!=size:raise ValueError("scratch size accounting")
    return Run(path,size,n,h.hexdigest())

def run_rows(file,run,module):
    h=hashlib.sha256();n=0
    while True:
        line=file.readline(MAX_LINE+1)
        if not line:break
        if len(line)>MAX_LINE or not line.endswith(b"\n"):raise ValueError("scratch record framing")
        row=tuple(json.loads(line))
        if module.canon(row)!=line:raise ValueError("scratch noncanonical row")
        h.update(line);n+=1;yield row
    if n!=run.rows or h.hexdigest()!=run.sha:raise ValueError("scratch stream digest")

def merge_runs(stack,runs,module):
    streams=[]
    for run in runs:
        if run.path.stat().st_size!=run.size:raise ValueError("scratch file size")
        f=stack.enter_context(gzip.open(run.path,"rb"))
        streams.append(run_rows(f,run,module))
    return r.ordered(heapq.merge(*streams,key=lambda x:x[:2]))

def session_count(db,role,pack=False):
    if pack:
        q="SELECT count(*) FROM sessions"+(" WHERE role=?" if role!="depth" else "")
        return db.execute(q,(role,) if role!="depth" else ()).fetchone()[0]
    _,_,_,_,st,*_=r.spec(role)
    return db.execute("SELECT count(*) FROM "+st).fetchone()[0]

def pack_group(stack,folder,cat,role,entries,ss,state,max_sessions):
    streams=[]
    for period,index,ref in entries:
        path=c.verified_path(folder,ref);db=stack.enter_context(r.ro(path));db.execute("PRAGMA cache_size=-512")
        meta,lo,hi,parent=m.pack_meta(db,role)
        if index==0:state["cursor"],state["parent"]=period.lower,c.anchor(cat.kind,period.lower)
        if lo!=state["cursor"] or parent!=state["parent"] or hi>period.upper or (index==len(period.packs)-1 and hi!=period.upper):
            raise ValueError("period chain gap/anchor")
        if session_count(db,role,True)>max_sessions:raise ValueError("session cap")
        now=m.session_rows(db,role);m.progress(state["old"],now,role);m.progress(now,ss,role)
        state.update(cursor=hi,parent=ref.sha256,old=now)
        streams.append(m.bounded_cold(db,role,meta,lo,hi))
    return r.ordered(heapq.merge(*streams,key=lambda x:x[:2]))

def partial_validate(rows,ss,role):
    """Check identities and local chronology, not omitted sequence coverage."""
    sid0=None;last=None;count_idx=6 if role=="depth" else 7
    for row in rows:
        sid,seq,received=row[:3];s=ss.get(sid)
        if s is None or type(seq) is not int or not 1<=seq<=s[count_idx]:raise ValueError("partial session identity")
        if role=="depth":
            if sid==sid0 and received<last or seq==s[count_idx] and received!=s[7]:
                raise ValueError("partial depth chronology")
        sid0,last=sid,received
        yield row

@contextmanager
def open_archive(root,folder,cat,role,scratch,*,start=None,end=None,scope="global",fanin=FANIN,
                 cap=SCRATCH_CAP,floor=spot.FLOOR,max_sessions=MAX_SESSIONS,force_spill=False):
    """Global mode validates every cold pack and full pinned hot snapshot.
    Range mode validates intersecting periods and all hot rows; omitted cold
    identities/sequence gaps are not checked. Exhaust iterator before trusting
    stats["audit_complete"]; never use partial mode to certify a global archive.
    """
    if role not in c.roles(cat.kind) or scope not in ("global","range"):raise ValueError("role/scope")
    if type(fanin) is not int or not 2<=fanin<=MAX_FANIN or type(cap) is not int or cap<1 or type(floor) is not int or floor<0 or type(max_sessions) is not int or not 1<=max_sessions<=MAX_SESSIONS:raise ValueError("resource limits")
    if (start is None)!=(end is None) or (start is not None and (type(start) is not int or type(end) is not int or not 0<=start<end)) or (scope=="range" and start is None):raise ValueError("query interval")
    # Catalog itself already structurally validated and pinned by caller.
    selected=cat.periods if scope=="global" else cat.select(start,end)
    entries=[(p,i,x) for p in selected for i,x in enumerate(p.packs)]
    _,rel,_,_,st,scols,pk,_=r.spec(role);module,*_=r.spec(role)
    stats={"scope":scope,"manifest_sha":cat.sha256,"manifest_generation":cat.generation,
           "selected_periods":len(selected),"selected_packs":len(entries),"catalog_periods":len(cat.periods),
           "catalog_cold_cutoff":cat.ends[-1],"cold_only":0,"replicas":0,"hot_pre_cutoff_unpacked":0,"hot_tail":0,
           "audit_complete":False,"global_complete":False,"max_pack_fanin":0,"max_run_fanin":0,"runs_written":0,"scratch_peak_bytes":0}
    with tempfile.TemporaryDirectory(prefix="ctrader-audit-107-",dir=scratch) as tmp,ExitStack() as stack:
        budget=Scratch(Path(tmp),cap,floor);hot=stack.enter_context(r.ro(Path(root)/rel))
        if session_count(hot,role)>max_sessions:raise ValueError("session cap")
        ss={s[0]:s for s in hot.execute("SELECT "+scols+" FROM "+st+" ORDER BY "+pk)}
        state={"old":{}}
        if len(entries)<=fanin and not force_spill:
            cold=pack_group(stack,Path(folder),cat,role,entries,ss,state,max_sessions)
            stats["max_pack_fanin"]=len(entries)
        else:
            runs=[]
            for pos in range(0,len(entries),fanin):
                group=entries[pos:pos+fanin]
                with ExitStack() as local:
                    rows=pack_group(local,Path(folder),cat,role,group,ss,state,max_sessions)
                    run=write_run(budget,rows,module)
                runs.append(run);stats["runs_written"]+=1
                stats["max_pack_fanin"]=max(stats["max_pack_fanin"],len(group))
            # Multipass merge with bounded open readers; delete inputs only
            # after merged output fully written and all input digests verified.
            while len(runs)>fanin:
                next_runs=[]
                for pos in range(0,len(runs),fanin):
                    group=runs[pos:pos+fanin]
                    if len(group)==1:next_runs.extend(group);continue
                    with ExitStack() as local:
                        merged=write_run(budget,merge_runs(local,group,module),module)
                    next_runs.append(merged);stats["runs_written"]+=1
                    stats["max_run_fanin"]=max(stats["max_run_fanin"],len(group))
                    for run in group:budget.remove(run)
                runs=next_runs
            cold=merge_runs(stack,runs,module)
            stats["max_run_fanin"]=max(stats["max_run_fanin"],len(runs))
        combined=m.merge_hot(cold,r.hot_rows(hot,role),cat.ends[-1],stats)
        validated=r.validated(combined,ss,role) if scope=="global" else partial_validate(combined,ss,role)
        def output():
            for row in validated:
                if start is None or start<=row[2]<end:yield row
            stats["audit_complete"]=True;stats["global_complete"]=scope=="global"
            stats["scratch_peak_bytes"]=budget.peak
            if scope=="range":stats["hot_pre_cutoff_unmatched_in_scope"]=stats.pop("hot_pre_cutoff_unpacked")
        yield output(),stats,hot

def query(root,folder,cat,role,scratch,start,end,*,scope="range",limit=100,**kwargs):
    if type(limit) is not int or not 0<=limit<=MAX_RESULT_ROWS:raise ValueError("result row cap")
    module,*_=r.spec(role);h=hashlib.sha256();n=0;sample=[];size=0;truncated=False
    with open_archive(root,folder,cat,role,scratch,start=start,end=end,scope=scope,**kwargs) as (rows,stats,_):
        for row in rows:
            line=module.canon(row);h.update(line);n+=1
            if not truncated and len(sample)<limit and size+len(line)<=MAX_RESULT_BYTES:
                sample.append(row);size+=len(line)
            else:truncated=True
        return {**stats,"range_start":start,"range_end":end,"range_rows":n,"range_sha256":h.hexdigest(),
                "returned_rows":sample,"truncated":truncated,"result_bytes":size,
                "coverage_note":"catalogued receipts plus pinned hot rows; not provider completeness"}

def verify(root,folder,cat,role,scratch,**kwargs):
    module,*_=r.spec(role);h=hashlib.sha256();n=0;start=time.monotonic()
    with open_archive(root,folder,cat,role,scratch,scope="global",**kwargs) as (rows,stats,hot):
        for a,b in zip_longest(rows,r.hot_rows(hot,role)):
            if a!=b:raise ValueError("native source mismatch")
            h.update(module.canon(a));n+=1
        return {**stats,"rows":n,"sha256":h.hexdigest(),"seconds":round(time.monotonic()-start,3)}

LEGACY={
    "spot":("ctrader-spot-closed-before-2026-12-19-096.sqlite","b77ddc9f5a5666933dba45a7b78e251caead2d7a3623917fba9656dbc387433e"),
    "depth":("ctrader-depth-closed-before-2026-12-19-097.sqlite","2fa2a053d6a0cb0120b36defa0f63cd816755ac0f94f598a40954b5135a50ec5")
}
def rehearsal(root):
    """Reuse previously verified physical packs and compare fresh native copies.
    Force scratch path even with one pack; >24 pack multipass exercised in tests.
    """
    os.umask(0o077);begin=time.monotonic();cpu=time.process_time()
    root=Path(root);folder=root/"private";reports=[];ranges=[];hashes={}
    with tempfile.TemporaryDirectory(prefix="ctrader-audit-native-107-",dir=folder) as tmp:
        native=Path(tmp)/"native";scratch=Path(tmp)
        for role in r.ROLES:
            _,rel,*_=r.spec(role);hashes[rel]=backup(root/rel,native/rel)
        for kind,(name,sha) in LEGACY.items():
            ref=c.describe(folder/name)
            if ref.sha256!=sha:raise ValueError("legacy pack digest")
            with r.ro(folder/name) as db:_,lo,end,_=m.pack_meta(db,c.roles(kind)[0])
            cat=c.decode_manifest(c.encode_manifest(kind,[c.Period(lo,end,(ref,))]))
            for role in c.roles(kind):
                reports.append(verify(native,folder,cat,role,scratch,force_spill=True))
                start=end-spot.DAY
                q=query(native,folder,cat,role,scratch,start,end,limit=0,scope="range")
                module,*_=r.spec(role);h=hashlib.sha256();n=0
                with r.ro(native/r.spec(role)[1]) as hot:
                    for row in r.hot_rows(hot,role):
                        if start<=row[2]<end:h.update(module.canon(row));n+=1
                if (q["range_rows"],q["range_sha256"])!=(n,h.hexdigest()):raise ValueError("range native mismatch")
                q.pop("returned_rows");ranges.append(q)
        if any(r.sha_file(native/rel)!=sha for rel,sha in hashes.items()):raise ValueError("native backup changed")
    return {"version":VERSION,"full":reports,"range":ranges,"legacy_packs_reused":True,"live_rotation":False,
            "seconds":round(time.monotonic()-begin,3),"cpu_seconds":round(time.process_time()-cpu,3),
            "max_rss_kib":resource.getrusage(resource.RUSAGE_SELF).ru_maxrss}

def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument("--root",type=Path,required=True)
    a=parser.parse_args();print(json.dumps(rehearsal(a.root),sort_keys=True),flush=True)

if __name__=="__main__":main()
