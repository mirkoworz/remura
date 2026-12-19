"""R2-NEW.098: read-only unified cTrader archive reader, explicit verified packs."""
import argparse, hashlib, json, sqlite3, time
from contextlib import contextmanager, closing
from itertools import zip_longest
from pathlib import Path
from collectors import ctrader_spot_pack as spot, ctrader_depth_pack as depth
VERSION="R2-NEW.098"
ROLES=("main","extra","depth")
def sha_file(path):
    d=hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda:f.read(1024*1024),b""):d.update(chunk)
    return d.hexdigest()
@contextmanager
def ro(path):
    with closing(sqlite3.connect(path.resolve(strict=True).as_uri()+"?mode=ro",uri=True)) as db:
        db.execute("PRAGMA query_only=ON");db.execute("BEGIN")
        yield db
def ordered(rows):
    prev=None
    for r in rows:
        k=r[:2]
        if prev is not None and k<=prev:raise ValueError("duplicate or unordered stream")
        prev=k;yield r
def merge(cold,hot):
    """Deduplicate identical identities; fail on conflicts. Bounded memory."""
    a,b=iter(ordered(cold)),iter(ordered(hot))
    x,y=next(a,None),next(b,None)
    while x is not None or y is not None:
        if y is None or (x is not None and x[:2]<y[:2]):
            yield x;x=next(a,None)
        elif x is None or y[:2]<x[:2]:
            yield y;y=next(b,None)
        else:
            if x!=y:raise ValueError("hot/cold identity conflict")
            yield x;x,y=next(a,None),next(b,None)
def spec(role):
    if role=="depth":return depth,"data/ctrader-depth.sqlite","events","session,seq,received_us,changes","sessions",depth.SCOLS,"id",6
    if role not in spot.SOURCES:raise ValueError("role")
    return spot,spot.SOURCES[role],"ctrader_ticks",spot.COLS,"ctrader_sessions",spot.SCOLS,"session",7
def hot_rows(db,role,cutoff=None):
    _,_,t,cols,_,_,_,_=spec(role)
    return db.execute("SELECT "+cols+" FROM "+t+(" WHERE received_us>=?" if cutoff is not None else "")+" ORDER BY session,seq",() if cutoff is None else (cutoff,))
def snapshots(hot,pack,role):
    _,_,_,_,st,scols,pk,count=spec(role)
    current={x[0]:x for x in hot.execute("SELECT "+scols+" FROM "+st+" ORDER BY "+pk)}
    q="SELECT original FROM sessions ORDER BY id" if role=="depth" else "SELECT original FROM sessions WHERE role=? ORDER BY session"
    cold=[tuple(json.loads(x[0])) for x in pack.execute(q,() if role=="depth" else (role,))]
    # Keep authoritative live session rows, including zero-event and open sessions.
    # Rotation MUST retain those rows. Old observations are never substituted silently.
    for s in cold:
        c=current.get(s[0])
        if c is None or c[:4]!=s[:4] or c[count]<s[count]:raise ValueError("session snapshot conflict/missing")
        if role=="depth":
            if c[8]!=s[8] or c[8]!=0:raise ValueError("synthetic/source conflict")
            if s[7] is not None and (c[7] is None or c[7]<s[7]):raise ValueError("receipt regression")
        elif s[4] is not None and c[4]!=s[4]:raise ValueError("subscription conflict")
        ended=4 if role=="depth" else 5
        if s[ended] is not None and c!=s:raise ValueError("closed session changed")
    return current
def checked_cold(pack,role,meta):
    module,*_=spec(role);cutoff=meta["cutoff_received_us_exclusive"]
    report=meta["report"] if role=="depth" else meta["report"][role]
    digest=hashlib.sha256();n=0;days={}
    src=module.unpack(pack) if role=="depth" else module.unpack(pack,role)
    for r in ordered(src):
        if r[2]>=cutoff:raise ValueError("cold row outside cutoff")
        digest.update(module.canon(r));n+=1
        day=r[2]//spot.DAY;days[day]=days.get(day,0)+1
        yield r
    if n!=report["events" if role=="depth" else "ticks"] or digest.hexdigest()!=report["canonical_stream_sha256"] or sorted([d,n] for d,n in days.items())!=report["days"]:raise ValueError("cold stream report mismatch")
def validated(rows,session_rows,role):
    count=6 if role=="depth" else 7
    seen={};last={}
    for r in rows:
        sid,seq,received=r[:3]
        if sid not in session_rows or seq!=seen.get(sid,0)+1:raise ValueError("session sequence gap or unknown session")
        if role=="depth" and sid in last and received<last[sid]:raise ValueError("depth receipt regression")
        seen[sid]=seq;last[sid]=received
        yield r
    for sid,s in session_rows.items():
        if seen.get(sid,0)!=s[count]:raise ValueError("session count mismatch")
        if role=="depth" and last.get(sid)!=s[7]:raise ValueError("depth last receipt mismatch")
@contextmanager
def open_reader(root,role,pack_path,expected_sha,tail_only=False):
    """Yield canonical session metadata and stream. Exhaust iterator for final checks.
    tail_only is a read-only rehearsal, NOT production rotation.
    Pack files are immutable owner-managed copies. Keep hot session metadata.
    """
    module,rel,*_=spec(role)
    if sha_file(pack_path)!=expected_sha:raise ValueError("pack file digest mismatch")
    with ro(pack_path) as pack,ro(root/rel) as hot:
        meta={k:json.loads(v) for k,v in pack.execute("SELECT key,value FROM metadata")}
        cutoff=meta["cutoff_received_us_exclusive"]
        if meta["version"]!=module.VERSION or type(cutoff) is not int or cutoff<=0 or cutoff%spot.DAY:raise ValueError("pack format/cutoff")
        ss=snapshots(hot,pack,role)
        cold=checked_cold(pack,role,meta)
        rows=validated(merge(cold,hot_rows(hot,role,cutoff if tail_only else None)),ss,role)
        yield ss,rows,hot,cutoff
def verify(root,role,pack_path,expected_sha,tail_only=False):
    d=hashlib.sha256();n=0;module,*_=spec(role);start=time.monotonic()
    with open_reader(root,role,pack_path,expected_sha,tail_only) as (ss,rows,hot,cutoff):
        closed=opened=0
        # Compare against full still-present native source during .098 rehearsal.
        for a,b in zip_longest(rows,hot_rows(hot,role)):
            if a!=b:raise ValueError("native source mismatch")
            d.update(module.canon(a));n+=1
            if a[2]<cutoff:closed+=1
            else:opened+=1
        return {"role":role,"rows":n,"closed":closed,"tail":opened,"sessions":len(ss),"sha256":d.hexdigest(),"tail_only_rehearsal":tail_only,"seconds":round(time.monotonic()-start,3)}
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--root",type=Path,required=True)
    p.add_argument("--spot-pack",type=Path,required=True);p.add_argument("--spot-sha256",required=True)
    p.add_argument("--depth-pack",type=Path,required=True);p.add_argument("--depth-sha256",required=True)
    p.add_argument("--tail-only",action="store_true");a=p.parse_args()
    for role in ROLES:
        path,sha=(a.depth_pack,a.depth_sha256) if role=="depth" else (a.spot_pack,a.spot_sha256)
        print(json.dumps(verify(a.root,role,path,sha,a.tail_only),sort_keys=True),flush=True)
if __name__=="__main__":main()
