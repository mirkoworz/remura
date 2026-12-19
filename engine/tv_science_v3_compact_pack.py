"""R2-NEW.089: experimental bounded compressed history packs, copy-only."""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import struct
import tempfile
import zlib

from collectors import tradingview_science_v3 as v
from engine import tv_science_v3_partitions as p

VERSION="R2-NEW.089"
MAX_BLOCK=512*1024
MAX_RECORDS=128
HEADER=struct.Struct(">QBI")
SCHEMA="""CREATE TABLE blocks(id INTEGER PRIMARY KEY, offset INTEGER NOT NULL,
 packed INTEGER NOT NULL, plain INTEGER NOT NULL, sha TEXT NOT NULL, records INTEGER NOT NULL);
CREATE TABLE packets(digest BLOB PRIMARY KEY, block INTEGER NOT NULL, pos INTEGER NOT NULL)
 WITHOUT ROWID;"""

def meta(raw,receipt,flag):
    m=v.validate(raw)
    if type(receipt) is not int or receipt<=0 or flag not in (0,1):
        raise ValueError("receipt/conflict flag")
    return (hashlib.sha256(raw).hexdigest(),m.event,m.symbol,m.close_ms,m.sent_ms,receipt,
            m.schema,m.config_sha,m.footprint_status,m.missing_rows,m.science_claim,flag,len(raw))

def canonical(row):
    return json.dumps(row,separators=(",",":"),ensure_ascii=False).encode()+b"\n"

def flush(c,stream,block,entries):
    if not entries:return
    data=bytes(block)
    packed=zlib.compress(data,6)
    bid=c.execute("INSERT INTO blocks(offset,packed,plain,sha,records) VALUES(?,?,?,?,?)",
                  (stream.tell(),len(packed),len(data),hashlib.sha256(data).hexdigest(),len(entries))).lastrowid
    stream.write(packed)
    c.executemany("INSERT INTO packets VALUES(?,?,?)",((d,bid,pos) for d,pos in entries))

def build(rows,target,day):
    """Build from sorted source SQLite rows, verify before atomic publish; source is untouched."""
    target=Path(target)
    lo,hi=p.bounds(day)
    if target.exists() or target.is_symlink():raise FileExistsError(target)
    with tempfile.TemporaryDirectory(prefix=".pack-stage-",dir=target.parent) as tmp:
        stage=Path(tmp)/"pack";stage.mkdir(mode=0o700)
        idx=stage/"index.sqlite";idx.touch(mode=0o600)
        data=stage/"blocks.bin";data.touch(mode=0o600)
        digest=hashlib.sha256();count=raw_bytes=0;last=None
        with closing(sqlite3.connect(idx)) as c,data.open("wb") as stream:
            c.execute("PRAGMA synchronous=FULL")
            c.executescript(SCHEMA)
            buf=bytearray();entries=[]
            with c:
                for row in rows:
                    raw=v.restore(row[13],row[12],row[0])
                    expected=meta(raw,row[5],row[11])
                    if expected!=row[:13] or not lo<=row[5]<hi or (last is not None and row[0]<=last):
                        raise ValueError("source metadata, day or order")
                    record=HEADER.pack(row[5],row[11],len(raw))+raw
                    if entries and (len(buf)+len(record)>MAX_BLOCK or len(entries)>=MAX_RECORDS):
                        flush(c,stream,buf,entries);buf.clear();entries.clear()
                    entries.append((bytes.fromhex(row[0]),len(buf)))
                    buf.extend(record)
                    digest.update(canonical(expected));last=row[0]
                    count+=1;raw_bytes+=len(raw)
                flush(c,stream,buf,entries)
            stream.flush();os.fsync(stream.fileno())
        if not count:raise ValueError("empty pack")
        manifest={"version":VERSION,"utc_receipt_day":day,"rows":count,"raw_bytes":raw_bytes,
                  "metadata_sha256":digest.hexdigest(),"index_sha256":p.file_hash(idx),
                  "blocks_sha256":p.file_hash(data),"codec":"zlib-independent-blocks",
                  "note":"Receipt/conflict snapshot + original raw bytes. Original per-packet zlib encoding is not preserved."}
        mf=stage/"manifest.json"
        with mf.open("x",encoding="utf-8") as f:
            os.chmod(mf,0o600);json.dump(manifest,f,sort_keys=True);f.flush();os.fsync(f.fileno())
        result=verify(stage)
        p.sync_dir(stage)
        stage.rename(target)
        p.sync_dir(target.parent)
        return result

def unpack(stream,block):
    off,packed,plain,digest,n=block
    if not 0<plain<=MAX_BLOCK or not 0<packed<=MAX_BLOCK+65536 or not 1<=n<=MAX_RECORDS or off<0:
        raise ValueError("block bounds")
    stream.seek(off);blob=stream.read(packed)
    if len(blob)!=packed:raise ValueError("truncated block")
    decoder=zlib.decompressobj()
    raw=decoder.decompress(blob,plain+1)
    if len(raw)!=plain or not decoder.eof or decoder.unused_data or decoder.unconsumed_tail or hashlib.sha256(raw).hexdigest()!=digest:
        raise ValueError("block integrity")
    return raw

def record(data,pos):
    if pos<0 or pos+HEADER.size>len(data):raise ValueError("record bounds")
    receipt,flag,n=HEADER.unpack_from(data,pos)
    end=pos+HEADER.size+n
    if not 0<n<=v.MAX_BODY or end>len(data):raise ValueError("record length")
    raw=data[pos+HEADER.size:end]
    return meta(raw,receipt,flag),raw,end

def get(folder,digest):
    """Bounded random access: verify selected block and selected original payload SHA."""
    folder=Path(folder)
    if not isinstance(digest,str) or len(digest)!=64:raise ValueError("digest")
    key=bytes.fromhex(digest)
    with closing(p.opened(folder/"index.sqlite")) as c,(folder/"blocks.bin").open("rb") as stream:
        row=c.execute("SELECT b.offset,b.packed,b.plain,b.sha,b.records,t.pos FROM packets t JOIN blocks b ON b.id=t.block WHERE t.digest=?",(key,)).fetchone()
        if row is None:raise KeyError(digest)
        m,raw,_=record(unpack(stream,row[:5]),row[5])
        if m[0]!=digest:raise ValueError("index identity")
        return m,raw

def verify(folder):
    folder=Path(folder)
    manifest=json.loads((folder/"manifest.json").read_text())
    if manifest["version"]!=VERSION or manifest["codec"]!="zlib-independent-blocks":
        raise ValueError("manifest version")
    lo,hi=p.bounds(manifest["utc_receipt_day"])
    idx=folder/"index.sqlite";data=folder/"blocks.bin"
    if p.file_hash(idx)!=manifest["index_sha256"] or p.file_hash(data)!=manifest["blocks_sha256"]:
        raise ValueError("pack file hash")
    h=hashlib.sha256();count=raw_bytes=off=0;last=None
    with closing(p.opened(idx)) as c,data.open("rb") as stream:
        if c.execute("PRAGMA integrity_check").fetchall()!=[("ok",)]:raise ValueError("index integrity")
        for bid,*fields in c.execute("SELECT id,offset,packed,plain,sha,records FROM blocks ORDER BY id"):
            if fields[0]!=off:raise ValueError("block gaps or overlaps")
            block=unpack(stream,fields);off+=fields[1]
            pos=0
            for _ in range(fields[4]):
                m,raw,end=record(block,pos)
                if not lo<=m[5]<hi or (last is not None and m[0]<=last):
                    raise ValueError("record order or day")
                expected=c.execute("SELECT block,pos FROM packets WHERE digest=?",(bytes.fromhex(m[0]),)).fetchone()
                if expected!=(bid,pos):raise ValueError("index mismatch")
                h.update(canonical(m));count+=1;raw_bytes+=len(raw);pos=end;last=m[0]
            if pos!=len(block):raise ValueError("unindexed bytes")
        if off!=data.stat().st_size or c.execute("SELECT count(*) FROM packets").fetchone()[0]!=count:
            raise ValueError("index or stream coverage")
    if (count,raw_bytes,h.hexdigest())!=(manifest["rows"],manifest["raw_bytes"],manifest["metadata_sha256"]):
        raise ValueError("manifest row digest")
    return {"rows":count,"raw_bytes":raw_bytes,"metadata_sha256":h.hexdigest(),
            "pack_bytes":sum(x.stat().st_size for x in (idx,data,folder/"manifest.json")),"verified":True}

def from_partition(folder,target):
    """Offline copy of an existing fully verified .085 partition."""
    info=p.verify_partition(folder)
    with closing(p.opened(Path(folder)/"packets.sqlite")) as c:
        return build(c.execute(p.SELECT+" ORDER BY sha256"),target,info["utc_receipt_day"])
