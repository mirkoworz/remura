"""R2-NEW.086: bounded read-only union of live and verified UTC partition revisions."""
import argparse
from contextlib import closing, contextmanager
import json
from pathlib import Path
import re
import shutil
import sqlite3
import tempfile

from engine import tv_science_v3_partitions as p
from collectors import tradingview_science_v3 as v

VERSION = "R2-NEW.086"
MAX_PARTITIONS = 128
MAX_INPUT_ROWS = 250000
META = p.COLUMNS[:-1]
SELECT = "SELECT "+",".join(META)+" FROM packets"
NAME = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}-[a-f0-9]{64}")
SCHEMA = """CREATE TABLE packets (
 sha256 TEXT PRIMARY KEY, event_id TEXT NOT NULL, symbol TEXT NOT NULL,
 close_ms INTEGER NOT NULL, sent_ms INTEGER, received_us INTEGER NOT NULL,
 schema_name TEXT NOT NULL, config_sha256 TEXT, footprint_status TEXT NOT NULL,
 missing_rows INTEGER, science_claim INTEGER, identity_conflict INTEGER NOT NULL,
 raw_bytes INTEGER NOT NULL, source TEXT NOT NULL
);
CREATE INDEX events ON packets(event_id);
CREATE INDEX symbols ON packets(symbol,close_ms,sha256);"""

def partition_paths(root):
    root=Path(root)
    if root.is_symlink() or not root.is_dir():
        raise ValueError("partition root must be a real directory")
    result=[]
    for f in sorted(root.iterdir()):
        if f.name.startswith(".stage-"):
            continue
        if not NAME.fullmatch(f.name) or f.is_symlink() or not f.is_dir():
            raise ValueError("unexpected archive directory entry")
        result.append(f)
    if len(result)>MAX_PARTITIONS:
        raise ValueError("partition count exceeds bounded index; review required")
    return result

def ingest(c, iterator, source, remaining):
    count=0
    for row in iterator:
        count+=1
        if count>remaining:
            raise ValueError("row budget exceeded; no partial report")
        if not re.fullmatch(r"[a-f0-9]{64}",row[0]) or row[11] not in (0,1):
            raise ValueError("invalid archive identity")
        prior=c.execute(SELECT+" WHERE sha256=?",(row[0],)).fetchone()
        if prior is None:
            c.execute("INSERT INTO packets VALUES("+",".join("?"*14)+")",(*row,source))
        else:
            # Conflict flags may legitimately change after a snapshot; other metadata may not.
            if prior[:11]+prior[12:] != row[:11]+row[12:]:
                raise ValueError("same digest with inconsistent immutable metadata")
            if row[11] and not prior[11]:
                c.execute("UPDATE packets SET identity_conflict=1 WHERE sha256=?",(row[0],))
    return count

@contextmanager
def index(source=p.DB,root=p.ROOT,*,floor=v.FLOOR):
    source,root=Path(source),Path(root)
    if source.is_symlink() or not source.is_file():
        raise ValueError("live archive path")
    dirs=partition_paths(root)
    if shutil.disk_usage(root.parent).free < floor+512*1024**2:
        raise ValueError("storage floor")
    with tempfile.TemporaryDirectory(prefix="tv-index-",dir=root.parent) as tmp:
        with closing(sqlite3.connect(Path(tmp)/"index.sqlite")) as c:
            c.execute("PRAGMA cache_size=-4096")
            c.execute("PRAGMA temp_store=FILE")
            c.executescript(SCHEMA)
            n=0
            sources=[]
            # Live first so lookup prefers live over cold replicas.
            with closing(p.opened(source)) as live:
                live.execute("BEGIN")
                p.check_metadata_schema(live)
                n=ingest(c,live.execute(SELECT),"live",MAX_INPUT_ROWS)
                live.rollback()
            live_rows=n
            for folder in dirs:
                verified=p.verify_partition(folder)
                if folder.name!=verified["utc_receipt_day"]+"-"+verified["row_sha256"]:
                    raise ValueError("partition directory identity mismatch")
                with closing(p.opened(folder/"packets.sqlite")) as cold:
                    n+=ingest(c,cold.execute(SELECT),folder.name,MAX_INPUT_ROWS-n)
                sources.append({"partition":folder.name,"rows":verified["rows"]})
            # Global event conflict, including distinct digests held in different days.
            c.execute("""UPDATE packets SET identity_conflict=1 WHERE event_id IN
                       (SELECT event_id FROM packets GROUP BY event_id HAVING count(*)>1)""")
            c.commit()
            yield c, {"input_rows":n,"live_rows":live_rows,"partitions":sources,
                      "live_payload_verification":"not performed by metadata reader",
                      "coverage":"live snapshot plus all published partition revisions present at enumeration"}

def report(c, info):
    unique=c.execute("SELECT count(*) FROM packets").fetchone()[0]
    return {"version":VERSION,**info,"unique_packets":unique,
            "duplicate_replica_rows":info["input_rows"]-unique,
            "conflicting_events":c.execute("SELECT count(DISTINCT event_id) FROM packets WHERE identity_conflict=1").fetchone()[0],
            "markets":[dict(symbol=s,packets=n,conflicting_packets=k,cold_only=o)
                       for s,n,k,o in c.execute("""SELECT symbol,count(*),sum(identity_conflict),
                       sum(source!='live') FROM packets GROUP BY symbol ORDER BY symbol""")]}

def query(c, *, symbol, start_ms, end_ms, limit=100):
    if not isinstance(symbol,str) or not symbol or len(symbol)>512:
        raise ValueError("symbol")
    v.epoch(start_ms);v.epoch(end_ms)
    if start_ms>=end_ms or not 1<=limit<=1000:
        raise ValueError("range or limit")
    cursor=c.execute("SELECT "+",".join((*META,"source"))+" FROM packets WHERE symbol=? AND close_ms>=? AND close_ms<? ORDER BY close_ms,sha256 LIMIT ?",
                     (symbol,start_ms,end_ms,limit+1))
    found=cursor.fetchall()
    return {"version":VERSION,"symbol":symbol,"start_ms":start_ms,"end_ms":end_ms,
            "truncated":len(found)>limit,"rows":[dict(zip((*META,"source"),row)) for row in found[:limit]]}

def main():
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument("--db",type=Path,default=p.DB)
    a.add_argument("--root",type=Path,default=p.ROOT)
    a.add_argument("--symbol")
    a.add_argument("--start-ms",type=int)
    a.add_argument("--end-ms",type=int)
    a.add_argument("--limit",type=int,default=100)
    args=a.parse_args()
    if args.symbol is None and (args.start_ms is not None or args.end_ms is not None):
        a.error("range requires symbol")
    if args.symbol is not None and (args.start_ms is None or args.end_ms is None):
        a.error("symbol requires close time interval")
    with index(args.db,args.root) as (c,info):
        result=report(c,info) if args.symbol is None else query(c,symbol=args.symbol,start_ms=args.start_ms,end_ms=args.end_ms,limit=args.limit)
    print(json.dumps(result,sort_keys=True))

if __name__=="__main__":
    main()
