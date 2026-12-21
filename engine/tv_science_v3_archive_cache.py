"""R2-NEW.087: rebuildable persistent metadata cache; never alters source archives."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import sqlite3
import stat

from collectors import tradingview_science_v3 as v
from engine import tv_science_v3_partitions as p
from engine import tv_science_v3_archive_index as i

VERSION = "R2-NEW.087"
CACHE_NAME = "tv-v3-archive-index.sqlite"
CAP = 512*1024**2
MAX_REFRESH_ROWS = 250000
MAX_PARTITIONS = 2048
EXTRA_SCHEMA = """
CREATE TABLE cache_state (id INTEGER PRIMARY KEY CHECK(id=1), version TEXT NOT NULL,
 live_path TEXT NOT NULL, root_path TEXT NOT NULL, refreshed_utc TEXT);
CREATE TABLE partitions (name TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, rows INTEGER NOT NULL);
CREATE TRIGGER mark_conflicts AFTER INSERT ON packets
WHEN EXISTS(SELECT 1 FROM packets WHERE event_id=NEW.event_id AND sha256!=NEW.sha256)
BEGIN
 UPDATE packets SET identity_conflict=1 WHERE event_id=NEW.event_id AND identity_conflict=0;
END;
"""

def paths(root):
    root=Path(root)
    if root.is_symlink() or not root.is_dir():
        raise ValueError("invalid partition root")
    folders=[]
    for f in sorted(root.iterdir()):
        if f.name.startswith(".stage-"):
            continue
        if not i.NAME.fullmatch(f.name) or f.is_symlink() or not f.is_dir():
            raise ValueError("unexpected archive directory entry")
        folders.append(f)
    if len(folders)>MAX_PARTITIONS:
        raise ValueError("partition limit; review required")
    return folders

def fingerprint(folder):
    """Cheap local change detection, not a cryptographic re-audit."""
    result=[]
    for name in ("manifest.json","packets.sqlite"):
        f=folder/name
        st=f.lstat()
        if not stat.S_ISREG(st.st_mode) or st.st_nlink!=1:
            raise ValueError("partition file invalid")
        result.append((name,st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns))
    return json.dumps(result,separators=(",",":"))

def connect_cache(cache):
    fd=os.open(cache,os.O_CREAT|os.O_NOFOLLOW|os.O_RDWR,0o600)
    try:
        s=os.fstat(fd)
        if not stat.S_ISREG(s.st_mode) or s.st_nlink!=1 or s.st_uid!=os.geteuid() or stat.S_IMODE(s.st_mode)!=0o600:
            raise PermissionError("private cache required")
    finally:
        os.close(fd)
    c=sqlite3.connect(cache,timeout=2)
    try:
        c.execute("PRAGMA synchronous=FULL")
        c.execute("PRAGMA journal_mode=DELETE")
        c.execute("PRAGMA cache_size=-4096")
        c.execute("PRAGMA temp_store=FILE")
        page=c.execute("PRAGMA page_size").fetchone()[0]
        if c.execute("PRAGMA page_count").fetchone()[0]*page>CAP:
            raise ValueError("cache cap")
        c.execute("PRAGMA max_page_count="+str(CAP//page))
        return c
    except BaseException:
        c.close()
        raise

def refresh(source=p.DB,root=p.ROOT,*,floor=v.FLOOR,full_audit=False,query_args=None):
    source,root=Path(source),Path(root)
    if source.is_symlink() or not source.is_file():
        raise ValueError("live archive path")
    dirs=paths(root)
    cache=root.parent/CACHE_NAME
    if cache.resolve()==source.resolve():
        raise ValueError("cache/source overlap")
    if shutil.disk_usage(root.parent).free < floor+2*CAP:
        raise ValueError("storage floor")
    binding=(VERSION,str(source.resolve()),str(root.resolve()))
    with closing(connect_cache(cache)) as c:
        existing={x[0] for x in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not existing:
            c.executescript("BEGIN IMMEDIATE;"+i.SCHEMA+EXTRA_SCHEMA+"COMMIT;")
        elif existing!={"packets","cache_state","partitions"}:
            raise ValueError("unexpected cache schema")
        if c.execute("PRAGMA quick_check").fetchall()!=[("ok",)]:
            raise ValueError("cache integrity")
        if c.execute("SELECT name FROM sqlite_master WHERE type='trigger'").fetchall()!=[("mark_conflicts",)]:
            raise ValueError("cache conflict trigger missing")
        with c:
            c.execute("BEGIN IMMEDIATE")
            state=c.execute("SELECT version,live_path,root_path FROM cache_state").fetchall()
            if state and state!=[binding]:
                raise ValueError("cache bound to different archive")
            if not state:
                if c.execute("SELECT count(*) FROM packets").fetchone()[0] or c.execute("SELECT count(*) FROM partitions").fetchone()[0]:
                    raise ValueError("unbound nonempty cache")
                c.execute("INSERT INTO cache_state VALUES(1,?,?,?,NULL)",binding)
            known={n:(fp,r) for n,fp,r in c.execute("SELECT name,fingerprint,rows FROM partitions")}
            if set(known)-{f.name for f in dirs}:
                raise ValueError("indexed partition missing; rebuild or restore before refresh")
            n=new_rows=verified_count=reused=0
            # Revisit live metadata to incorporate late conflict-flag changes; no payload decompression.
            with closing(p.opened(source)) as live:
                live.execute("BEGIN")
                p.check_metadata_schema(live)
                cur=live.execute(i.SELECT)
                while batch:=cur.fetchmany(128):
                    n+=i.ingest(c,batch,"live",MAX_REFRESH_ROWS-n)
                    c.executemany("UPDATE packets SET source='live' WHERE sha256=? AND source!='live'",((row[0],) for row in batch))
                live.rollback()
            live_rows=n
            if c.execute("SELECT count(*) FROM packets WHERE source='live'").fetchone()[0]!=live_rows:
                raise ValueError("live rows disappeared; no rotation supported by this cache")
            for folder in dirs:
                fp=fingerprint(folder)
                prior=known.get(folder.name)
                if prior and prior[0]==fp and not full_audit:
                    reused+=1
                    continue
                verified=p.verify_partition(folder)
                if folder.name!=verified["utc_receipt_day"]+"-"+verified["row_sha256"] or fingerprint(folder)!=fp:
                    raise ValueError("partition identity changed during verification")
                verified_count+=1
                if prior:
                    if verified["rows"]!=prior[1]:
                        raise ValueError("partition published row count changed")
                    c.execute("UPDATE partitions SET fingerprint=? WHERE name=?",(fp,folder.name))
                    continue
                if verified["rows"]>MAX_REFRESH_ROWS-n:
                    raise ValueError("refresh row budget; no partial report")
                with closing(p.opened(folder/"packets.sqlite")) as cold:
                    k=i.ingest(c,cold.execute(i.SELECT),folder.name,MAX_REFRESH_ROWS-n)
                if k!=verified["rows"] or fingerprint(folder)!=fp:
                    raise ValueError("partition changed during indexing")
                n+=k
                new_rows+=k
                c.execute("INSERT INTO partitions VALUES(?,?,?)",(folder.name,fp,k))
            stamp=datetime.now(timezone.utc).isoformat()
            c.execute("UPDATE cache_state SET refreshed_utc=? WHERE id=1",(stamp,))
            partitions=[dict(partition=name,rows=rows) for name,rows in c.execute("SELECT name,rows FROM partitions ORDER BY name")]
            info={"input_rows":live_rows+sum(x["rows"] for x in partitions),"live_rows":live_rows,
                  "partitions":partitions,"live_payload_verification":"not performed by metadata reader",
                  "coverage":"live metadata snapshot and all enumerated cached partition revisions"}
            result=i.report(c,info)
            result.update(version=VERSION,refreshed_utc=stamp,partitions_verified=verified_count,
                          partitions_reused=reused,new_partition_rows=new_rows,rows_read=n,
                          audit_mode="full" if full_audit else "verify changed/new; unchanged stat fingerprint reused",
                          index_bytes=c.execute("PRAGMA page_count").fetchone()[0]*c.execute("PRAGMA page_size").fetchone()[0])
            if query_args is not None:
                result["query"]=i.query(c,**query_args)
                result["query"]["version"]=VERSION
        return result

def main():
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument("--db",type=Path,default=p.DB)
    a.add_argument("--root",type=Path,default=p.ROOT)
    a.add_argument("--full-audit",action="store_true")
    a.add_argument("--symbol")
    a.add_argument("--start-ms",type=int)
    a.add_argument("--end-ms",type=int)
    a.add_argument("--limit",type=int,default=100)
    args=a.parse_args()
    supplied=(args.symbol is not None,args.start_ms is not None,args.end_ms is not None)
    if any(supplied) and not all(supplied):
        a.error("query requires symbol, start and end")
    q=dict(symbol=args.symbol,start_ms=args.start_ms,end_ms=args.end_ms,limit=args.limit) if all(supplied) else None
    print(json.dumps(refresh(args.db,args.root,full_audit=args.full_audit,query_args=q),sort_keys=True))

if __name__=="__main__":
    main()
