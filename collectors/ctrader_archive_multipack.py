"""R2-NEW.100: private, read-only cTrader multi-pack chains and window builder."""
import argparse, hashlib, heapq, json, os, shutil, sqlite3, tempfile, time
from contextlib import ExitStack, closing, contextmanager
from datetime import datetime, timezone
from itertools import zip_longest
from pathlib import Path
from collectors import ctrader_archive_reader as reader
from collectors import ctrader_spot_pack as spot, ctrader_depth_pack as depth
VERSION="R2-NEW.100"
MAX_PACKS=16
DAY=spot.DAY

def pack_meta(db,role):
    module,*_=reader.spec(role)
    meta={k:json.loads(v) for k,v in db.execute("SELECT key,value FROM metadata")}
    upper=meta["cutoff_received_us_exclusive"]
    lower=meta.get("lower_bound_received_us_inclusive",0)
    prev=meta.get("previous_pack_sha256")
    extension="lower_bound_received_us_inclusive" in meta
    if meta["version"]!=module.VERSION or type(lower) is not int or type(upper) is not int or not 0<=lower<upper or lower%DAY or upper%DAY:
        raise ValueError("pack format/window")
    if extension:
        if meta.get("chain_version")!=VERSION or "previous_pack_sha256" not in meta:
            raise ValueError("chain format")
    elif "chain_version" in meta or "previous_pack_sha256" in meta:
        raise ValueError("incomplete chain metadata")
    return meta,lower,upper,prev

def session_rows(db,role):
    q="SELECT original FROM sessions ORDER BY id" if role=="depth" else "SELECT original FROM sessions WHERE role=? ORDER BY session"
    rows=[tuple(json.loads(x[0])) for x in db.execute(q,() if role=="depth" else (role,))]
    if len({s[0] for s in rows})!=len(rows):
        raise ValueError("duplicate session snapshot")
    return {s[0]:s for s in rows}

def progress(old,new,role):
    count=6 if role=="depth" else 7
    ended=4 if role=="depth" else 5
    for sid,s in old.items():
        c=new.get(sid)
        if c is None or c[:4]!=s[:4] or c[count]<s[count]:
            raise ValueError("pack session progression")
        if role=="depth":
            if c[8]!=s[8] or c[8]!=0 or (s[7] is not None and (c[7] is None or c[7]<s[7])):
                raise ValueError("pack depth progression")
        elif s[4] is not None and c[4]!=s[4]:
            raise ValueError("pack subscription progression")
        if s[ended] is not None and c!=s:
            raise ValueError("closed session changed between packs")

def bounded_cold(db,role,meta,lower,upper):
    for row in reader.checked_cold(db,role,meta):
        if not lower<=row[2]<upper:
            raise ValueError("cold row outside window")
        yield row

def merge_hot(cold,hot,cutoff,stats):
    a=iter(reader.ordered(cold)); b=iter(reader.ordered(hot))
    x=next(a,None); y=next(b,None)
    while x is not None or y is not None:
        if y is None or (x is not None and x[:2]<y[:2]):
            stats["cold_only"]+=1
            yield x; x=next(a,None)
        elif x is None or y[:2]<x[:2]:
            if y[2]<cutoff:stats["hot_pre_cutoff_unpacked"]+=1
            else:stats["hot_tail"]+=1
            yield y; y=next(b,None)
        else:
            if x!=y:raise ValueError("hot/cold identity conflict")
            stats["replicas"]+=1
            yield x; x=next(a,None); y=next(b,None)

@contextmanager
def open_multipack(root,role,refs,*,tail_only_rehearsal=False):
    """Refs are ordered (Path, SHA256). Exhaust the stream to verify all digests.
    Hot rows predating the last cutoff but absent from packs are preserved and
    counted; never assume that they can be deleted. No writes or live switches.
    """
    refs=list(refs)
    if not 1<=len(refs)<=MAX_PACKS:
        raise ValueError("pack chain length")
    _,rel,*_=reader.spec(role)
    stats={"cold_only":0,"replicas":0,"hot_pre_cutoff_unpacked":0,"hot_tail":0}
    with ExitStack() as stack:
        hot=stack.enter_context(reader.ro(root/rel))
        streams=[]; upper=0; prev=None; old={}; ss=None
        seen_paths=set()
        for path,sha in refs:
            path=Path(path).resolve(strict=True)
            if path in seen_paths or reader.sha_file(path)!=sha:
                raise ValueError("duplicate pack or file digest mismatch")
            seen_paths.add(path)
            pack=stack.enter_context(reader.ro(path))
            pack.execute("PRAGMA cache_size=-512")
            meta,lower,end,parent=pack_meta(pack,role)
            if lower!=upper or parent!=prev:
                raise ValueError("pack chain gap/overlap/predecessor")
            now=session_rows(pack,role)
            progress(old,now,role)
            current=reader.snapshots(hot,pack,role)
            if ss is not None and ss!=current:raise ValueError("hot snapshot changed")
            ss=current;old=now
            streams.append(bounded_cold(pack,role,meta,lower,end))
            upper=end;prev=sha
        # Each stream is in session/sequence order, not day order. Merge by
        # identity across packs, rejecting any duplicate identity across cold.
        cold=reader.ordered(heapq.merge(*streams,key=lambda x:x[:2]))
        rows=reader.validated(merge_hot(cold,reader.hot_rows(hot,role,upper if tail_only_rehearsal else None),upper,stats),ss,role)
        yield ss,rows,hot,upper,stats

def verify(root,role,refs,*,tail_only_rehearsal=False):
    module,*_=reader.spec(role)
    h=hashlib.sha256();n=0;t=time.monotonic()
    with open_multipack(root,role,refs,tail_only_rehearsal=tail_only_rehearsal) as (ss,rows,hot,cutoff,stats):
        for a,b in zip_longest(rows,reader.hot_rows(hot,role)):
            if a!=b:raise ValueError("native source mismatch")
            n+=1;h.update(module.canon(a))
        return {"role":role,"rows":n,"sessions":len(ss),"sha256":h.hexdigest(),"cutoff":cutoff,
                "mode":"tail_simulation" if tail_only_rehearsal else "full_native",
                "seconds":round(time.monotonic()-t,3),**stats}

def depth_window_groups(rows):
    group=[];size=0
    for row in rows:
        encoded=depth.frame(row)
        key=(row[0],row[2]//DAY)
        if group and (key!=(group[0][0],group[0][2]//DAY) or len(group)>=depth.BLOCK_ROWS or size+len(encoded)>depth.MAX_RAW):
            yield group;group=[];size=0
        if group and (row[1]!=group[-1][1]+1 or row[2]<group[-1][2]):
            raise ValueError("depth window chronology")
        group.append(row);size+=len(encoded)
    if group:yield group

def build_window(root,kind,dst,lower,upper,previous_sha=None,*,floor=spot.FLOOR):
    """Build a bounded immutable-by-convention window from read-only source
    snapshots. No source rotation. A later window must cite its predecessor.
    Validate complete coverage against the live/native snapshot before use.
    """
    if kind not in ("spot","depth") or dst.exists() or type(lower) is not int or type(upper) is not int or not 0<=lower<upper or lower%DAY or upper%DAY:
        raise ValueError("destination/window")
    if upper>int(datetime.now(timezone.utc).timestamp()*1e6)//DAY*DAY:
        raise ValueError("open day")
    if (lower==0 and previous_sha is not None) or (lower!=0 and (not isinstance(previous_sha,str) or len(previous_sha)!=64 or any(c not in "0123456789abcdef" for c in previous_sha))):
        raise ValueError("predecessor required")
    if shutil.disk_usage(dst.parent).free<floor+spot.CAP:
        raise ValueError("space floor")
    module=spot if kind=="spot" else depth
    roles=("main","extra") if kind=="spot" else ("depth",)
    fd,tmp=tempfile.mkstemp(prefix=".ctrader-window-",dir=dst.parent);os.close(fd)
    start=time.monotonic()
    try:
        report={}
        with closing(sqlite3.connect(tmp)) as pack:
            pack.execute("PRAGMA foreign_keys=ON")
            pack.executescript(module.SCHEMA)
            for role in roles:
                _,rel,table,cols,st,scols,pk,_=reader.spec(role)
                with reader.ro(root/rel) as src:
                    sessions=src.execute("SELECT "+scols+" FROM "+st+" ORDER BY "+pk).fetchall()
                    if role=="depth" and any(s[8]!=0 for s in sessions):raise ValueError("synthetic depth session")
                    digest=hashlib.sha256();days={};n=blocks=payload=0
                    rows=src.execute("SELECT "+cols+" FROM "+table+" WHERE received_us>=? AND received_us<? ORDER BY session,seq",(lower,upper))
                    groups=spot.blocks(rows) if kind=="spot" else depth_window_groups(rows)
                    with pack:
                        if kind=="spot":
                            pack.executemany("INSERT INTO sessions VALUES (?,?,?)",[(role,s[0],module.canon(s).decode().strip()) for s in sessions])
                        else:
                            pack.executemany("INSERT INTO sessions VALUES (?,?)",[(s[0],module.canon(s).decode().strip()) for s in sessions])
                        for batch in groups:
                            for row in batch:
                                digest.update(module.canon(row));n+=1
                                day=row[2]//DAY;days[day]=days.get(day,0)+1
                            b=module.encode(batch);blocks+=1;payload+=len(b[-1])
                            if kind=="spot":
                                pack.execute("INSERT INTO blocks VALUES (?,?,?,?,?,?,?,?,?,?,?)",(role,*b))
                            else:
                                pack.execute("INSERT INTO blocks VALUES (?,?,?,?,?,?,?,?,?,?)",b)
                            if payload>spot.CAP or os.stat(tmp).st_size>spot.CAP:
                                raise ValueError("pack cap")
                    expected=src.execute("SELECT count(*) FROM "+table+" WHERE received_us>=? AND received_us<?",(lower,upper)).fetchone()[0]
                    if n!=expected:raise ValueError("source count")
                    report[role]={"ticks" if kind=="spot" else "events":n,"sessions":len(sessions),"blocks":blocks,
                                  "days":sorted([d,v] for d,v in days.items()),"canonical_stream_sha256":digest.hexdigest()}
            with pack:
                m={"version":module.VERSION,"chain_version":VERSION,"lower_bound_received_us_inclusive":lower,
                   "cutoff_received_us_exclusive":upper,"previous_pack_sha256":previous_sha,
                   "created_at":datetime.now(timezone.utc).isoformat(),"report":report if kind=="spot" else report["depth"]}
                pack.executemany("INSERT INTO metadata VALUES (?,?)",[(k,json.dumps(v,sort_keys=True)) for k,v in m.items()])
            if pack.execute("PRAGMA integrity_check").fetchall()!=[("ok",)] or pack.execute("PRAGMA foreign_key_check").fetchone() is not None:
                raise ValueError("pack integrity")
        if os.stat(tmp).st_size>spot.CAP:raise ValueError("pack cap")
        os.link(tmp,dst)
        return {"path":str(dst),"sha256":reader.sha_file(dst),"bytes":dst.stat().st_size,"report":report,
                "seconds":round(time.monotonic()-start,3)}
    finally:os.unlink(tmp)

def rehearsal(root,split,end):
    """Two real nonoverlapping windows, temporary copy-only packs; compare native."""
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="ctrader-multipack-100-",dir=root/"private") as t:
        p=Path(t);refs={};packs={}
        for kind in ("spot","depth"):
            first=p/(kind+"-1.sqlite");second=p/(kind+"-2.sqlite")
            a=build_window(root,kind,first,0,split)
            b=build_window(root,kind,second,split,end,a["sha256"])
            refs[kind]=[(first,a["sha256"]),(second,b["sha256"])]
            packs[kind]=[{k:v for k,v in x.items() if k!="path"} for x in (a,b)]
        reports=[]
        for role in reader.ROLES:
            ref=refs["depth" if role=="depth" else "spot"]
            # Full source still authoritative. Simulate tail-only SQL without
            # altering live files; actual crossing and late arrival in tests.
            a=verify(root,role,ref)
            b=verify(root,role,ref,tail_only_rehearsal=True)
            if a["rows"]!=b["rows"] or a["sha256"]!=b["sha256"]:
                raise ValueError("two modes disagree")
            reports.extend([a,b])
        return {"version":VERSION,"packs":packs,"reports":reports,"split":split,"end":end,
                "temporary_packs":True,"live_rotation":False}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--split",required=True);p.add_argument("--end",required=True)
    a=p.parse_args()
    def utc(s):return int(datetime.strptime(s,"%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp()*1e6)
    print(json.dumps(rehearsal(a.root,utc(a.split),utc(a.end)),sort_keys=True),flush=True)

if __name__=="__main__":main()
