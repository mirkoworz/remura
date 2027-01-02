"""Real saved-capture materialization into anonymous SQLite RAM only.
No external request, no API overlap re-run, no production DB write/attachment.
Prints evidence counts/size only, never raw values or private paths off host.
"""
import sys,os,stat,hashlib,json,sqlite3,resource,time,importlib.util
from pathlib import Path
from datetime import datetime,timezone,date,timedelta
ROOT=Path("/srv/remura2")
STAGE=ROOT/"stage-r2-new-183"
sys.dont_write_bytecode=True
def sha(x):return hashlib.sha256(x).hexdigest()
def need(x,msg):
    if not x:raise RuntimeError(msg)
def get(p,cap):
    need(p.resolve()==p and p.is_relative_to(ROOT),"path")
    fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as f:
        m=os.fstat(f.fileno())
        need(stat.S_ISREG(m.st_mode) and m.st_nlink==1 and 0<m.st_size<=cap,"file size/type")
        raw=f.read(cap+1);need(len(raw)==m.st_size,"read length")
        return raw
def safe_private(d):
    m=d.lstat();need(d.resolve()==d and stat.S_ISDIR(m.st_mode) and stat.S_IMODE(m.st_mode)==0o700 and m.st_uid==os.geteuid(),"private directory")
def private_get(p,cap):
    safe_private(p.parent);m=p.lstat()
    need(stat.S_IMODE(m.st_mode)==0o600 and m.st_uid==os.geteuid(),"private file")
    return get(p,cap)
def verify_prev(p):
    d=p.parent; lines=(d/"SHA256SUMS").read_text().splitlines()
    pin=[l.split()[0] for l in lines if l.split()[-1].lstrip("*")==p.name]
    need(len(pin)==1 and sha(get(p,65536))==pin[0],"previous manifest pin "+p.name)
    return pin[0]
def load_module(p):
    name="_r183_"+p.stem;spec=importlib.util.spec_from_file_location(name,p)
    m=importlib.util.module_from_spec(spec);sys.modules[name]=m;spec.loader.exec_module(m);return m
def main():
    resource.setrlimit(resource.RLIMIT_AS,(160*1024**2,160*1024**2))
    t=time.monotonic();sys.path.insert(0,str(ROOT));sys.path.insert(0,str(STAGE))
    lock=json.loads((ROOT/"stage-r2-new-176/SOURCE-LOCK.json").read_text())["oracle_source_sha256"]
    need(all(sha(get(ROOT/k,65536))==v for k,v in lock.items()),"operational source pins")
    import eia_lanes_183 as m
    entries=json.loads((STAGE/"BINDINGS.json").read_text())["bindings"]
    need(len(entries)==14 and {b["series"] for b in entries}==set(m.e.SERIES),"roster")
    for p in sorted({b["parser"] for b in entries}|{b["report"] for b in entries}):
        verify_prev(ROOT/p)
    out=[];roster={};sources=[]
    db=sqlite3.connect(":memory:")
    m.setup(db);base=m.budget(db)
    generated=datetime.now(timezone.utc).isoformat(timespec="microseconds")
    mods={}
    for b in entries:
        s=m.source(b);sources.append(s)
        if b["parser"] not in mods:mods[b["parser"]]=load_module(ROOT/b["parser"])
        parser=mods[b["parser"]];need(parser.PROFILE==s.profile,"profile pin")
        d=ROOT/b["private_dir"];raw=private_get(d/"source.html",m.e.MAX_BYTES)
        receipt=json.loads(private_get(d/"receipt.json",8192));exp=b["expected"]
        need(receipt==exp["receipt"] and receipt["synthetic"] is False,"original receipt exact match")
        end=date.fromisoformat(receipt["received_at"][:10]);start=end-timedelta(days=399)
        # New task: materialize normalized full history for storage rehearsal,
        # not repeat earlier overlap comparisons or perform network acquisition.
        cap=parser.parse_candidate(s.series,raw,parser.Receipt(**receipt),start.isoformat(),end.isoformat())
        cid=getattr(cap,"id",getattr(cap,"capture_id",None))
        need(cid==exp["capture_id"] and cap.release_date==exp["release_date"] and len(cap.rows)==exp["history_rows"] and cap.rows[0][0]==exp["history_first"] and cap.rows[-1][0]==exp["history_last"] and len(cap.selected)==exp["window_rows"],"stored evidence identity")
        r=m.store_public(db,s,receipt,raw,cap.release_date,cap.rows,generated)
        need(r["capture_id"]==cid and r["delta_rows"]==len(cap.rows),"baseline materialization")
        # New storage verification: compressed raw readback and exact row reconstruction
        rawback=db.execute("SELECT compressed FROM eia_captures WHERE id=?",(cid,)).fetchone()[0]
        import zlib
        need(zlib.decompress(rawback)==raw and m.reconstruct(db,s,cid)==cap.rows,"raw/row roundtrip")
        roster[s.series]=cid
        out.append(dict(series=s.series,rows=r["delta_rows"],raw_bytes=len(raw),compressed_bytes=len(rawback),capture_id=cid,release=cap.release_date))
    preview=m.public_preview(db,sources,roster)
    need(len(preview["series"])==14 and all(x["available_at"] is None and x["science_status"]=="HOLD" and not x["synthetic"] for x in preview["series"]),"projection boundary")
    need(all(not m.api_rows(db,s) for s in sources),"public excluded from API lane")
    result=dict(version=m.VERSION,status="PASS_RAM_ONLY_REAL_CAPTURE_MATERIALIZATION",sources=len(out),raw_roundtrip=len(out),normalized_roundtrip=len(out),rows=sum(x["rows"] for x in out),raw_bytes=sum(x["raw_bytes"] for x in out),compressed_bytes=sum(x["compressed_bytes"] for x in out),memory_db_bytes=m.budget(db),empty_db_bytes=base,delta_db_bytes=m.budget(db)-base,preview_json_bytes=len(m.encode(preview)),science_admitted=False,public_preview_only=True,actual_archive_written=False,external_requests=0,new_reservations=0,previous_overlap_rerun=False,source_pins_unchanged=all(sha(get(ROOT/k,65536))==v for k,v in lock.items()),peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,wall_seconds=round(time.monotonic()-t,4),results=out)
    db.close();print(json.dumps(result,sort_keys=True));return 0
if __name__=="__main__":raise SystemExit(main())
