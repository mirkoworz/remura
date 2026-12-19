"""R2-NEW.097: lossless copy-only depth journal pack and offline book replay."""
import argparse,hashlib,json,os,shutil,sqlite3,struct,tempfile,time,zlib
from contextlib import closing
from datetime import datetime,timezone
from pathlib import Path
from itertools import zip_longest
from collectors.ctrader_depth import Book
VERSION="R2-NEW.097"
DAY=86_400_000_000;FLOOR=12*1024**3;CAP=512*1024**2
BLOCK_ROWS=2048;MAX_RAW=2*1024**2;MAX_EVENT=1024**2
FRAME=struct.Struct(">QQI")
SCOLS="id,source,instrument,started_us,ended_us,state,events,last_received_us,synthetic"
SCHEMA="""CREATE TABLE metadata(key TEXT PRIMARY KEY,value TEXT NOT NULL);
CREATE TABLE sessions(id TEXT PRIMARY KEY,original TEXT NOT NULL) WITHOUT ROWID;
CREATE TABLE blocks(session TEXT NOT NULL REFERENCES sessions(id),first_seq INTEGER NOT NULL,last_seq INTEGER NOT NULL,utc_day INTEGER NOT NULL,first_received INTEGER NOT NULL,last_received INTEGER NOT NULL,n INTEGER NOT NULL,raw_bytes INTEGER NOT NULL,sha256 TEXT NOT NULL,payload BLOB NOT NULL,PRIMARY KEY(session,first_seq)) WITHOUT ROWID;
CREATE INDEX blocks_day ON blocks(utc_day,first_received,last_received);"""
def sha(b):return hashlib.sha256(b).hexdigest()
def canon(row):return json.dumps(row,ensure_ascii=True,separators=(",",":"),allow_nan=False).encode()+b"\n"
def frame(row):
    session,seq,received,text=row
    if not isinstance(session,str) or not session or type(seq) is not int or not 1<=seq<2**63 or type(received) is not int or not 1<=received<2**63 or not isinstance(text,str):raise ValueError("depth row")
    b=text.encode("utf-8")
    if not 1<=len(b)<=MAX_EVENT:raise ValueError("event bounds")
    return FRAME.pack(seq,received,len(b))+b
def metadata(rows):
    if not 1<=len(rows)<=BLOCK_ROWS:raise ValueError("block count")
    session=rows[0][0];day=rows[0][2]//DAY
    if any(r[0]!=session or r[2]//DAY!=day for r in rows) or any(b[1]!=a[1]+1 or b[2]<a[2] for a,b in zip(rows,rows[1:])):raise ValueError("block identity/sequence")
    return (session,rows[0][1],rows[-1][1],day,rows[0][2],rows[-1][2],len(rows))
def groups(rows):
    group=[];size=0;last=None
    for row in rows:
        encoded=frame(row);key=(row[0],row[2]//DAY)
        if last and last[0]==row[0] and (row[1]!=last[1]+1 or row[2]<last[2]):raise ValueError("journal continuity")
        if (last is None or last[0]!=row[0]) and row[1]!=1:raise ValueError("session prefix")
        if group and (key!=(group[0][0],group[0][2]//DAY) or len(group)>=BLOCK_ROWS or size+len(encoded)>MAX_RAW):
            yield group;group=[];size=0
        group.append(row);size+=len(encoded);last=row
    if group:yield group
def encode(rows):
    meta=metadata(rows);raw=b"".join(frame(r) for r in rows)
    if len(raw)>MAX_RAW:raise ValueError("raw cap")
    return (*meta,len(raw),sha(raw),zlib.compress(raw,6))
def decode(b):
    session,first,last,day,lo,hi,n,size,digest,payload=b
    if not 1<=n<=BLOCK_ROWS or not 1<=size<=MAX_RAW or not 1<=len(payload)<=MAX_RAW+65536:raise ValueError("bounds")
    obj=zlib.decompressobj();raw=obj.decompress(payload,MAX_RAW+1)
    if obj.unconsumed_tail or obj.unused_data or not obj.eof or len(raw)!=size or sha(raw)!=digest:raise ValueError("corruption")
    rows=[];offset=0
    while offset<len(raw):
        if len(raw)-offset<FRAME.size:raise ValueError("frame header")
        seq,received,length=FRAME.unpack_from(raw,offset);offset+=FRAME.size
        if not 1<=length<=MAX_EVENT or offset+length>len(raw):raise ValueError("frame length")
        text=raw[offset:offset+length].decode("utf-8");offset+=length
        rows.append((session,seq,received,text))
        if len(rows)>BLOCK_ROWS:raise ValueError("row cap")
    if metadata(rows)!=(session,first,last,day,lo,hi,n) or b"".join(frame(r) for r in rows)!=raw:raise ValueError("index identity")
    return rows
def ticks(src,cutoff):
    return src.execute("select session,seq,received_us,changes from events where received_us<? order by session,seq",(cutoff,))
def unpack(pack):
    for b in pack.execute("select session,first_seq,last_seq,utc_day,first_received,last_received,n,raw_bytes,sha256,payload from blocks order by session,first_seq"):
        yield from decode(b)
def book_digest(book):
    # Full quote ID, side, price and size, plus sequence and local chronology.
    q=[(x.id,x.side,x.price_1e5,x.size_1e2) for x in sorted(book.quotes.values(),key=lambda x:x.id)]
    return sha(canon([book.sequence,book.received_us,book.unknown_deletes,book.invalid,q]))
def replay(rows):
    current=None;b=None;out={}
    for session,seq,received,text in rows:
        if session!=current:
            if current is not None:out[current]=(b.sequence,book_digest(b))
            current=session;b=Book(1,2)
        x=json.loads(text)
        if set(x)!= {"up","gone"}:raise ValueError("changes schema")
        m={"payloadType":2155,"payload":{"ctidTraderAccountId":1,"symbolId":2,"newQuotes":[{"id":i,side:price,"size":size} for i,side,price,size in x["up"]],"deletedQuotes":x["gone"]}}
        b.apply(m,received,seq)
    if current is not None:out[current]=(b.sequence,book_digest(b))
    return out
def compare(src,pack,cutoff):
    digest=hashlib.sha256();n=0
    for a,b in zip_longest(ticks(src,cutoff),unpack(pack)):
        if a!=b:raise ValueError("source replay disagreement")
        digest.update(canon(a));n+=1
    original=src.execute("select "+SCOLS+" from sessions order by id").fetchall()
    restored=[tuple(json.loads(x[0])) for x in pack.execute("select original from sessions order by id")]
    if original!=restored:raise ValueError("sessions mismatch")
    return n,digest.hexdigest()
def build(root,dst,cutoff):
    if dst.exists() or cutoff%DAY:raise ValueError("destination/cutoff")
    now_us=int(datetime.now(timezone.utc).timestamp()*1e6)
    if cutoff>now_us//DAY*DAY:raise ValueError("open day")
    if shutil.disk_usage(dst.parent).free<FLOOR+CAP:raise ValueError("space floor")
    fd,tmp=tempfile.mkstemp(prefix=".ctrader-depth-pack-",dir=dst.parent);os.close(fd);t=time.monotonic()
    try:
        with closing(sqlite3.connect(tmp)) as pack,closing(sqlite3.connect((root/"data/ctrader-depth.sqlite").resolve().as_uri()+"?mode=ro",uri=True)) as src:
            src.execute("PRAGMA query_only=ON");src.execute("BEGIN")
            pack.execute("PRAGMA foreign_keys=ON");pack.executescript(SCHEMA)
            sessions=src.execute("select "+SCOLS+" from sessions order by id").fetchall()
            if any(s[8]!=0 for s in sessions):raise ValueError("synthetic depth session")
            if src.execute("select count(*) from sessions s where events!=(select count(*) from events e where e.session=s.id)").fetchone()[0]:raise ValueError("session counter mismatch")
            days=src.execute("select received_us/?,count(*) from events where received_us<? group by 1 order by 1",(DAY,cutoff)).fetchall()
            source_bytes=src.execute("select sum(pgsize) from dbstat where name='events'").fetchone()[0]
            compressed=rawbytes=nblocks=0
            with pack:
                pack.executemany("insert into sessions values(?,?)",[(s[0],canon(s).decode().strip()) for s in sessions])
                for rows in groups(ticks(src,cutoff)):
                    b=encode(rows)
                    pack.execute("insert into blocks values(?,?,?,?,?,?,?,?,?,?)",b)
                    nblocks+=1;rawbytes+=b[-3];compressed+=len(b[-1])
                    if compressed>CAP or os.stat(tmp).st_size>CAP:raise ValueError("pack cap")
            n,digest=compare(src,pack,cutoff)
            if n!=sum(x[1] for x in days):raise ValueError("day count")
            a=replay(ticks(src,cutoff));b=replay(unpack(pack))
            if a!=b or sum(x[0] for x in a.values())!=n:raise ValueError("book replay mismatch")
            report={"events":n,"sessions":len(sessions),"replayed_sessions":len(a),"open_session_snapshots":sum(s[4] is None for s in sessions),"days":days,"blocks":nblocks,"raw_bytes":rawbytes,"compressed_payload_bytes":compressed,"source_event_btree_bytes_including_open_day":source_bytes,"canonical_stream_sha256":digest,"book_state_hashes":a}
            with pack:
                pack.executemany("insert into metadata values(?,?)",[(k,json.dumps(v,sort_keys=True)) for k,v in {"version":VERSION,"cutoff_received_us_exclusive":cutoff,"created_at":datetime.now(timezone.utc).isoformat(),"report":report,"note":"Copy-only closed receipt days; complete session metadata snapshot includes open-day totals; observed partial broker depth, not exchange-wide order book or volume."}.items()])
            if pack.execute("pragma integrity_check").fetchall()!=[("ok",)] or pack.execute("pragma foreign_key_check").fetchall():raise ValueError("integrity")
        if os.stat(tmp).st_size>CAP:raise ValueError("pack cap")
        os.link(tmp,dst)
        public={k:v for k,v in report.items() if k!="book_state_hashes"}
        return {"report":public,"pack_bytes":dst.stat().st_size,"elapsed_seconds":round(time.monotonic()-t,3)}
    finally:os.unlink(tmp)
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--root",type=Path,required=True);p.add_argument("--cutoff",required=True);a=p.parse_args()
    os.umask(0o077);cutoff=int(datetime.strptime(a.cutoff,"%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp()*1e6)
    dst=a.root/"private"/("ctrader-depth-closed-before-"+a.cutoff+"-097.sqlite")
    print(json.dumps(build(a.root,dst,cutoff),sort_keys=True));return 0
if __name__=="__main__":raise SystemExit(main())
