"""R2-NEW.120 — persistent derived metadata cache, rehearsal only."""
from contextlib import closing
import hashlib,json,os,shutil,stat
from pathlib import Path
from collectors import tradingview_science_v3 as v
from engine import tv_science_v3_archive_index as i
from engine import tv_science_v3_archive_cache as legacy
from engine import tv_science_v3_compact_reader as b
from engine import tv_science_v3_compact_rotation as r
from engine import tv_science_v3_compact_pack as k
from engine import tv_science_v3_partitions as p

VERSION="R2-NEW.120"
CACHE_NAME="tv-v3-compact-generation-cache.sqlite"
PACK_CAP=512*1024**2
EXTRA="""CREATE TABLE state (id INTEGER PRIMARY KEY CHECK(id=1), version TEXT, binding TEXT, generation TEXT);
CREATE TABLE generations (name TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, rows INTEGER NOT NULL);
CREATE TABLE pack_meta (name TEXT NOT NULL, digest TEXT NOT NULL, meta TEXT NOT NULL, PRIMARY KEY(name,digest)) WITHOUT ROWID;"""
IMMUTABLE=",".join(x for x in i.META if x!="identity_conflict")

def fingerprint(folder):
    """Hash bytes even on cache hits; cheap relative to scientific payload replay."""
    out=[];total=0
    for name in ("manifest.json","index.sqlite","blocks.bin"):
        f=folder/name
        before=f.lstat()
        if not stat.S_ISREG(before.st_mode) or before.st_nlink!=1:raise ValueError("pack file identity")
        total+=before.st_size
        if total>PACK_CAP:raise ValueError("pack byte cap")
        if any(Path(str(f)+suffix).exists() or Path(str(f)+suffix).is_symlink() for suffix in ("-wal","-shm","-journal")):
            raise ValueError("pack sidecar")
        digest=p.file_hash(f)
        after=f.lstat()
        identity=lambda s:(s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns)
        if identity(before)!=identity(after):raise ValueError("pack changed while hashing")
        out.append((name,before.st_size,digest))
    return json.dumps(out,separators=(",",":")),total

def refresh(path,*,floor=v.FLOOR,full_audit=False,query_args=None):
    """Return only committed fresh results; a failed refresh leaves prior cache untouched.
    Generation = active pack names and content fingerprints, not hot writer sequence.
    Source must be an isolated append-only rehearsal ledger; no standalone stale query API.
    """
    path=b.ledger_path(path)
    cache=path.parent/CACHE_NAME
    if shutil.disk_usage(path.parent).free<floor+3*legacy.CAP:raise ValueError("storage floor")
    binding=str(path.resolve())
    with closing(legacy.connect_cache(cache)) as c:
        tables={x[0] for x in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not tables:c.executescript("BEGIN IMMEDIATE;"+i.SCHEMA+EXTRA+"COMMIT;")
        elif tables!={"packets","state","generations","pack_meta"}:raise ValueError("cache schema")
        if c.execute("PRAGMA quick_check").fetchall()!=[("ok",)]:raise ValueError("cache integrity")
        with c,closing(p.opened(path)) as src:
            c.execute("BEGIN IMMEDIATE")
            src.execute("BEGIN");b.check(src)
            old=c.execute("SELECT version,binding,generation FROM state").fetchall()
            if old and old[0][:2]!=(VERSION,binding):raise ValueError("cache binding")
            if not old and any(c.execute("SELECT 1 FROM "+t+" LIMIT 1").fetchone() for t in ("packets","generations","pack_meta")):
                raise ValueError("unbound cache")
            known={n:(fp,num) for n,fp,num in c.execute("SELECT name,fingerprint,rows FROM generations")}
            refs=src.execute("SELECT cold_partition,count(*) FROM packets WHERE cold_partition IS NOT NULL GROUP BY cold_partition ORDER BY cold_partition LIMIT ?",(i.MAX_PARTITIONS+1,)).fetchall()
            if len(refs)>i.MAX_PARTITIONS:raise ValueError("partition limit")
            active={name for name,_ in refs}
            removed=set(known)-active
            c.execute("CREATE TEMP TABLE previous AS SELECT "+IMMUTABLE+",identity_conflict FROM packets")
            c.execute("DELETE FROM packets")
            for name in removed:
                c.execute("DELETE FROM pack_meta WHERE name=?",(name,))
                c.execute("DELETE FROM generations WHERE name=?",(name,))
            hot=i.ingest(c,src.execute(i.SELECT+" WHERE cold_partition IS NULL"),"live",i.MAX_INPUT_ROWS)
            n=hot;seen=verified=reused=decoded=bytes_read=0;parts=[];fingerprints={}
            for name,count in refs:
                folder,pack_rows=b.folder_for(path,name)
                fp,size=fingerprint(folder);bytes_read+=size
                if bytes_read>PACK_CAP:raise ValueError("aggregate pack byte cap")
                seen+=pack_rows
                if seen+hot>i.MAX_INPUT_ROWS:raise ValueError("verification row budget")
                fingerprints[name]=fp
                if full_audit or known.get(name)!=(fp,pack_rows):
                    c.execute("DELETE FROM pack_meta WHERE name=?",(name,))
                    for m,_ in r.iter_pack(folder):
                        c.execute("INSERT INTO pack_meta VALUES(?,?,?)",(name,m[0],k.canonical(m).decode()))
                        decoded+=1
                    c.execute("INSERT OR REPLACE INTO generations VALUES(?,?,?)",(name,fp,pack_rows))
                    verified+=1
                else:reused+=1
                # Check the persisted metadata itself against the verified generation identity.
                digest=hashlib.sha256();matched=total=0
                for key,encoded in c.execute("SELECT digest,meta FROM pack_meta WHERE name=? ORDER BY digest",(name,)):
                    m=tuple(json.loads(encoded))
                    if len(m)!=13 or key!=m[0]:raise ValueError("cached pack identity")
                    digest.update(k.canonical(m));total+=1
                    row=src.execute(r.FULL_SELECT+" WHERE sha256=? AND cold_partition=?",(key,name)).fetchone()
                    if row is None:continue
                    if row[13] is not None or not r.same_immutable(row,m) or (m[11] and not row[11]):
                        raise ValueError("ledger/pack metadata mismatch")
                    matched+=i.ingest(c,[row[:13]],name,i.MAX_INPUT_ROWS-n-matched)
                if total!=pack_rows or digest.hexdigest()!=name[11:] or matched!=count:
                    raise ValueError("cached generation coverage")
                n+=matched;parts.append(dict(partition=name,rows=matched))
            if src.execute("SELECT count(*) FROM packets").fetchone()[0]!=n:raise ValueError("ledger coverage")
            c.execute("""UPDATE packets SET identity_conflict=1 WHERE event_id IN
                       (SELECT event_id FROM packets GROUP BY event_id HAVING count(*)>1)""")
            if c.execute("SELECT "+IMMUTABLE+" FROM previous EXCEPT SELECT "+IMMUTABLE+" FROM packets LIMIT 1").fetchone():
                raise ValueError("ledger identity disappeared or changed")
            if c.execute("SELECT 1 FROM previous a JOIN packets b USING(sha256) WHERE a.identity_conflict>b.identity_conflict LIMIT 1").fetchone():
                raise ValueError("conflict flag regression")
            for name,fp in fingerprints.items():
                folder,_=b.folder_for(path,name)
                if fingerprint(folder)[0]!=fp:raise ValueError("pack changed during refresh")
            generation=hashlib.sha256(json.dumps(fingerprints,sort_keys=True).encode()).hexdigest()
            c.execute("INSERT OR REPLACE INTO state VALUES(1,?,?,?)",(VERSION,binding,generation))
            info=dict(input_rows=n,live_rows=hot,partitions=parts,live_payload_verification="not performed by metadata reader",
                      coverage="isolated ledger snapshot and content-hashed verified pack generations")
            result=i.report(c,info)
            result.update(version=VERSION,generation=generation,generation_changed=not old or old[0][2]!=generation,
                          partitions_verified=verified,partitions_reused=reused,partitions_retired=len(removed),
                          packed_rows_decoded=decoded,ledger_rows_read=n,fingerprint_bytes_hashed=2*bytes_read,
                          index_bytes=c.execute("PRAGMA page_count").fetchone()[0]*c.execute("PRAGMA page_size").fetchone()[0])
            if query_args is not None:
                result["query"]=i.query(c,**query_args)
                result["query"]["version"]=VERSION
            src.rollback()
        return result
