"""R2-NEW.096: copy-only spot tick pack; original databases remain authoritative."""
import argparse,hashlib,json,os,sqlite3,tempfile,zlib,shutil,time
from pathlib import Path
from datetime import datetime,timezone
from contextlib import closing
VERSION="R2-NEW.096"
DAY=86_400_000_000
BLOCK_ROWS=4096
MAX_RAW=2*1024**2
FLOOR=12*1024**3
CAP=512*1024**2
COLS="session,seq,received_us,source_timestamp_raw,source_ms,timestamp_state,bid_1e5,ask_1e5,spread_1e5,pre_ack"
SCOLS="session,source,instrument,started_us,subscribed_us,ended_us,outcome,ticks"
SOURCES={"main":"data/remura.sqlite","extra":"private/ctrader-extra-live.sqlite"}
SCHEMA="""CREATE TABLE metadata(key TEXT PRIMARY KEY,value TEXT NOT NULL);
CREATE TABLE sessions(role TEXT NOT NULL,session TEXT NOT NULL,original TEXT NOT NULL,PRIMARY KEY(role,session)) WITHOUT ROWID;
CREATE TABLE blocks(role TEXT NOT NULL,session TEXT NOT NULL,first_seq INTEGER NOT NULL,last_seq INTEGER NOT NULL,utc_day INTEGER NOT NULL,first_received INTEGER NOT NULL,last_received INTEGER NOT NULL,n INTEGER NOT NULL,raw_bytes INTEGER NOT NULL,sha256 TEXT NOT NULL,payload BLOB NOT NULL,PRIMARY KEY(role,session,first_seq),FOREIGN KEY(role,session) REFERENCES sessions(role,session)) WITHOUT ROWID;
CREATE INDEX blocks_day ON blocks(role,utc_day,first_received,last_received);"""
def sha(b):return hashlib.sha256(b).hexdigest()
def canon(row):return json.dumps(row,ensure_ascii=True,separators=(",",":"),allow_nan=False).encode()+b"\n"
def validate(row):
    if len(row)!=10 or not isinstance(row[0],str) or not row[0] or not isinstance(row[5],str):raise ValueError("tick shape")
    for i in (1,2,9):
        if type(row[i]) is not int:raise ValueError("required integer")
    for i in (3,4,6,7,8):
        if row[i] is not None and type(row[i]) is not int:raise ValueError("nullable integer")
    if row[6] is None and row[7] is None:raise ValueError("both prices absent")
def blocks(rows):
    group=[];key=None
    for row in rows:
        validate(row);k=(row[0],row[2]//DAY)
        if group and (k!=key or len(group)>=BLOCK_ROWS):
            yield group;group=[]
        if group and group[-1][1]>=row[1]:raise ValueError("sequence")
        group.append(row);key=k
    if group:yield group
def encode(rows):
    if not 1<=len(rows)<=BLOCK_ROWS:raise ValueError("block count")
    for r in rows:validate(r)
    session=rows[0][0];day=rows[0][2]//DAY
    if any(r[0]!=session or r[2]//DAY!=day for r in rows) or any(a[1]>=b[1] for a,b in zip(rows,rows[1:])):raise ValueError("block identity")
    raw=b"".join(canon(r[1:]) for r in rows)
    if len(raw)>MAX_RAW:raise ValueError("block raw cap")
    return (session,rows[0][1],rows[-1][1],day,min(r[2] for r in rows),max(r[2] for r in rows),len(rows),len(raw),sha(raw),zlib.compress(raw,6))
def decode(block):
    session,first,last,day,lo,hi,n,size,digest,payload=block
    if not 1<=n<=BLOCK_ROWS or not 1<=size<=MAX_RAW or not 1<=len(payload)<=MAX_RAW+65536:raise ValueError("bounds")
    obj=zlib.decompressobj();raw=obj.decompress(payload,MAX_RAW+1)
    if obj.unconsumed_tail or obj.unused_data or not obj.eof or len(raw)!=size or sha(raw)!=digest:raise ValueError("corrupt payload")
    rows=[(session,*json.loads(line)) for line in raw.splitlines()]
    if len(rows)!=n:raise ValueError("count")
    actual=encode_metadata(rows)
    if actual!=(session,first,last,day,lo,hi,n):raise ValueError("index mismatch")
    if b"".join(canon(r[1:]) for r in rows)!=raw:raise ValueError("noncanonical payload")
    return rows
def encode_metadata(rows):
    for r in rows:validate(r)
    session=rows[0][0];day=rows[0][2]//DAY
    if any(r[0]!=session or r[2]//DAY!=day for r in rows) or any(a[1]>=b[1] for a,b in zip(rows,rows[1:])):raise ValueError("block identity")
    return (session,rows[0][1],rows[-1][1],day,min(r[2] for r in rows),max(r[2] for r in rows),len(rows))
def read_ticks(src,cutoff):
    return src.execute("SELECT "+COLS+" FROM ctrader_ticks WHERE received_us<? ORDER BY session,seq",(cutoff,))
def unpack(pack,role):
    for b in pack.execute("SELECT session,first_seq,last_seq,utc_day,first_received,last_received,n,raw_bytes,sha256,payload FROM blocks WHERE role=? ORDER BY session,first_seq",(role,)):
        yield from decode(b)
def compare(src,pack,role,cutoff):
    from itertools import zip_longest
    digest=hashlib.sha256();n=0
    for a,b in zip_longest(read_ticks(src,cutoff),unpack(pack,role)):
        if a!=b:raise ValueError("source replay disagreement")
        digest.update(canon(a));n+=1
    original=src.execute("SELECT "+SCOLS+" FROM ctrader_sessions ORDER BY session").fetchall()
    restored=[tuple(json.loads(x[0])) for x in pack.execute("SELECT original FROM sessions WHERE role=? ORDER BY session",(role,))]
    if original!=restored:raise ValueError("session snapshot disagreement")
    return n,digest.hexdigest()
def build(root,dst,cutoff):
    if dst.exists() or cutoff%DAY:raise ValueError("destination/cutoff")
    now_us=int(datetime.now(timezone.utc).timestamp()*1e6)
    if cutoff>now_us//DAY*DAY:raise ValueError("open day")
    if shutil.disk_usage(dst.parent).free<FLOOR+CAP:raise ValueError("space floor")
    fd,tmp=tempfile.mkstemp(prefix=".ctrader-pack-",dir=dst.parent);os.close(fd);t=time.monotonic()
    try:
        with closing(sqlite3.connect(tmp)) as pack:
            pack.execute("PRAGMA foreign_keys=ON");pack.executescript(SCHEMA)
            report={}
            for role,path in SOURCES.items():
                with closing(sqlite3.connect((root/path).resolve().as_uri()+"?mode=ro",uri=True)) as src:
                    src.execute("PRAGMA query_only=ON");src.execute("BEGIN")
                    snapshots=src.execute("SELECT "+SCOLS+" FROM ctrader_sessions ORDER BY session").fetchall()
                    if any(not isinstance(s[0],str) for s in snapshots):raise ValueError("session")
                    sizes=src.execute("select sum(pgsize) from dbstat where name in ('ctrader_ticks','ctrader_ticks_received')").fetchone()[0]
                    days=src.execute("select received_us/?,count(*) from ctrader_ticks where received_us<? group by 1 order by 1",(DAY,cutoff)).fetchall()
                    nblocks=0;compressed=0;rawbytes=0
                    with pack:
                        pack.executemany("insert into sessions values(?,?,?)",[(role,s[0],canon(s).decode().strip()) for s in snapshots])
                        for rows in blocks(read_ticks(src,cutoff)):
                            b=encode(rows)
                            pack.execute("insert into blocks values(?,?,?,?,?,?,?,?,?,?,?)",(role,*b))
                            nblocks+=1;rawbytes+=b[-3];compressed+=len(b[-1])
                            if compressed>CAP or os.stat(tmp).st_size>CAP:raise ValueError("pack cap")
                    n,digest=compare(src,pack,role,cutoff)
                    if n!=sum(x[1] for x in days):raise ValueError("day count")
                    report[role]={"ticks":n,"sessions":len(snapshots),"open_session_snapshots":sum(s[5] is None for s in snapshots),"blocks":nblocks,"days":days,"raw_bytes":rawbytes,"compressed_payload_bytes":compressed,"source_tick_btree_bytes_including_open_day":sizes,"canonical_stream_sha256":digest}
            with pack:
                pack.executemany("insert into metadata values(?,?)",[(k,json.dumps(v,sort_keys=True)) for k,v in {"version":VERSION,"cutoff_received_us_exclusive":cutoff,"created_at":datetime.now(timezone.utc).isoformat(),"sources":SOURCES,"report":report,"note":"Read-only per-database snapshots; session metadata may include open-day totals. Pack only spot quotes, not depth or history. No live rotation."}.items()])
            if pack.execute("pragma integrity_check").fetchall()!=[("ok",)] or pack.execute("pragma foreign_key_check").fetchall():raise ValueError("integrity")
        if os.stat(tmp).st_size>CAP:raise ValueError("pack cap")
        os.link(tmp,dst)
        return {"report":report,"pack_bytes":dst.stat().st_size,"elapsed_seconds":round(time.monotonic()-t,3)}
    finally:os.unlink(tmp)
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--root",type=Path,required=True);p.add_argument("--cutoff",required=True);a=p.parse_args()
    os.umask(0o077)
    at=datetime.strptime(a.cutoff,"%Y-%m-%d").replace(tzinfo=timezone.utc);cutoff=int(at.timestamp()*1e6)
    dst=a.root/"private"/("ctrader-spot-closed-before-"+a.cutoff+"-096.sqlite")
    print(json.dumps(build(a.root,dst,cutoff),sort_keys=True));return 0
if __name__=="__main__":raise SystemExit(main())
