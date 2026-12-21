"""R2-NEW.128: production-shaped compact archive; activation is separate.
All writers keep FULL commits; cold data is never deleted by this module.
"""
from contextlib import closing
from datetime import datetime, timezone, date
import fcntl
import hashlib
import os
from pathlib import Path
import re
import shutil
import sqlite3
import stat
import tempfile
import zlib

from collectors import tradingview_science_v3 as v
from engine import tv_science_v3_partitions as p
from engine import tv_science_v3_compact_pack as k
from engine import tv_science_v3_compact_rotation as r

VERSION = "R2-NEW.128-compact-v1"
LIVE = p.DB
LEDGER_CAP = 2*1024**3
TOTAL_CAP = 8*1024**3  # proposed ceiling, not an activated storage policy
BATCH = 1024
FULL = p.SELECT.replace(" FROM packets", ",cold_partition FROM packets")
SQL = v.SQL.replace("compressed BLOB NOT NULL",
    "compressed BLOB, cold_partition TEXT, CHECK ((compressed IS NULL) != (cold_partition IS NULL))")
SQL += """
CREATE INDEX packets_receipt_hot ON packets(received_us,sha256) WHERE compressed IS NOT NULL;
CREATE TABLE pack_catalog(name TEXT PRIMARY KEY, pack_bytes INTEGER NOT NULL,
 rows INTEGER NOT NULL, manifest_sha TEXT NOT NULL);
"""
def private(path, directory=False):
    st = Path(path).lstat()
    if (st.st_uid != os.geteuid() or stat.S_IMODE(st.st_mode) != (0o700 if directory else 0o600)
        or not (stat.S_ISDIR(st.st_mode) if directory else stat.S_ISREG(st.st_mode))
        or (not directory and st.st_nlink != 1)):
        raise PermissionError("private storage path")
    return Path(path)

def create_file(path):
    fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_RDWR|os.O_NOFOLLOW,0o600)
    os.close(fd)

class CompactArchive(v.Archive):
    """Same intake interface and aggregation columns; distinct on-disk marker."""
    def __init__(self,path,*,cap=LEDGER_CAP,total_cap=TOTAL_CAP,floor=v.FLOOR):
        self.path=private(path); self.synthetic=False
        self.cap=cap; self.total_cap=total_cap; self.floor=floor
        if not (type(cap) is type(total_cap) is type(floor) is int and
                2*v.RESERVE<=cap<=total_cap and floor>=0):
            raise ValueError("archive settings")
        private(self.path.parent,True)
        self.parts=private(self.path.parent/"compact-packs",True)
        with closing(self.connect()) as c:
            if c.execute("SELECT version,synthetic FROM metadata").fetchall()!=[(VERSION,0)]:
                raise ValueError("not a compact real archive")
            if tuple(x[1] for x in c.execute("PRAGMA table_info(packets)")) != (*p.COLUMNS,"cold_partition"):
                raise ValueError("compact columns")
            if {x[0] for x in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")} != {"metadata","packets","pack_catalog"}:
                raise ValueError("compact tables")

    def folder(self,c,name):
        if not isinstance(name,str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}-[0-9a-f]{64}",name):
            raise ValueError("pack name")
        row=c.execute("SELECT pack_bytes,rows,manifest_sha FROM pack_catalog WHERE name=?",(name,)).fetchone()
        if row is None: raise ValueError("unregistered pack")
        folder=private(self.parts/name,True)
        files=[private(folder/n) for n in ("manifest.json","index.sqlite","blocks.bin")]
        if sum(f.stat().st_size for f in files)!=row[0] or p.file_hash(files[0])!=row[2]:
            raise ValueError("pack manifest/size mismatch")
        return folder

    def raw(self,c,row):
        if row[14] is None:
            raw=v.restore(row[13],row[12],row[0])
        else:
            if row[13] is not None: raise ValueError("dual storage")
            m,raw=k.get(self.folder(c,row[14]),row[0])
            if not r.same_immutable(m,row) or m[11]>row[11]:
                raise ValueError("cold metadata mismatch")
        if k.meta(raw,row[5],row[11])!=row[:13]: raise ValueError("ledger metadata mismatch")
        return raw

    def accept_many(self,packets):
        if not 1<=len(packets)<=8: raise ValueError("archive batch")
        prepared=[]
        for raw,receipt in packets:
            m=k.meta(raw,receipt,0)
            prepared.append((m,raw,zlib.compress(raw,6)))
        result=[]
        with closing(self.connect()) as c,c:
            c.execute("BEGIN IMMEDIATE")
            page=c.execute("PRAGMA page_size").fetchone()[0]
            cold=c.execute("SELECT coalesce(sum(pack_bytes),0) FROM pack_catalog").fetchone()[0]
            free=shutil.disk_usage(self.path.parent).free
            reserved=0
            for m,raw,packed in prepared:
                prior=c.execute(FULL+" WHERE sha256=?",(m[0],)).fetchone()
                if prior:
                    if self.raw(c,prior)!=raw: raise v.Reject(409,"digest_conflict")
                    result.append("duplicate");continue
                size=c.execute("PRAGMA page_count").fetchone()[0]*page
                reserved+=2*len(packed)+8*page
                if size+v.RESERVE+2*len(packed)>self.cap or size+cold+v.RESERVE+2*len(packed)>self.total_cap or free<self.floor+v.RESERVE+reserved:
                    raise v.Reject(507,"storage_review")
                conflict=int(c.execute("SELECT 1 FROM packets WHERE event_id=? LIMIT 1",(m[1],)).fetchone() is not None)
                if conflict:c.execute("UPDATE packets SET identity_conflict=1 WHERE event_id=? AND identity_conflict=0",(m[1],))
                c.execute("INSERT INTO packets VALUES("+",".join("?"*15)+")",(*m[:11],conflict,m[12],packed,None))
                size=c.execute("PRAGMA page_count").fetchone()[0]*page
                if size>self.cap or cold+size>self.total_cap:raise v.Reject(507,"storage_review")
                result.append("archived_conflict" if conflict else "archived")
        return result

    def rotate_one(self,day):
        """One immutable pack of at most 1024 closed-day packets. Publish before ledger switch.
        The caller schedules further chunks; no deletion/reclamation of orphan files here.
        """
        lo,hi=p.bounds(day)
        if date.fromisoformat(day)>=datetime.now(timezone.utc).date():raise ValueError("closed UTC days only")
        lock=self.parts/".rotation.lock"
        fd=os.open(lock,os.O_CREAT|os.O_NOFOLLOW|os.O_RDWR,0o600)
        try:
            private(lock);fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            return self._rotate_one(day,lo,hi)
        finally:os.close(fd)

    def _rotate_one(self,day,lo,hi):
        with tempfile.TemporaryDirectory(prefix=".staging-",dir=self.parts) as tmp:
            snapshot=Path(tmp)/"snapshot.sqlite"
            a=v.Archive(snapshot,synthetic=False,floor=0)
            with closing(self.connect()) as c,closing(a.connect()) as d,d:
                c.execute("BEGIN")
                # Limit snapshot and disk amplification; do not hold writer lock during pack build.
                rows=c.execute(p.SELECT+" WHERE received_us>=? AND received_us<? AND compressed IS NOT NULL ORDER BY sha256 LIMIT ?",(lo,hi,BATCH))
                n=0
                for row in rows:
                    if shutil.disk_usage(self.path.parent).free < self.floor+8*v.RESERVE:raise v.Reject(507,"storage_review")
                    d.execute("INSERT INTO packets VALUES("+",".join("?"*14)+")",row);n+=1
                c.rollback()
            if not n:return 0
            if shutil.disk_usage(self.path.parent).free < self.floor+snapshot.stat().st_size*3+8*v.RESERVE:
                raise v.Reject(507,"storage_review")
            stage=Path(tmp)/"pack"
            with closing(p.opened(snapshot)) as c:
                result=k.build(c.execute(p.SELECT+" ORDER BY sha256"),stage,day)
            if result["rows"]!=n:raise ValueError("pack row count")
            name=day+"-"+result["metadata_sha256"]; folder=self.parts/name
            if folder.exists() or folder.is_symlink():
                private(folder,True)
                for f in ("manifest.json","index.sqlite","blocks.bin"):private(folder/f)
                if k.verify(folder)!=result:raise ValueError("pack collision")
            else:
                stage.rename(folder);p.sync_dir(self.parts)
            manifest=p.file_hash(folder/"manifest.json")
            with closing(self.connect()) as c,c:
                c.execute("BEGIN IMMEDIATE")
                cold=c.execute("SELECT coalesce(sum(pack_bytes),0) FROM pack_catalog").fetchone()[0]
                if cold+self.path.stat().st_size+result["pack_bytes"]+v.RESERVE>self.total_cap:
                    raise v.Reject(507,"storage_review")
                if shutil.disk_usage(self.path.parent).free < self.floor+8*v.RESERVE:raise v.Reject(507,"storage_review")
                c.execute("INSERT INTO pack_catalog VALUES(?,?,?,?)",(name,result["pack_bytes"],n,manifest))
                for m,raw in r.iter_pack(folder):
                    row=c.execute(FULL+" WHERE sha256=?",(m[0],)).fetchone()
                    if row is None or row[14] is not None or not r.same_immutable(row,m) or m[11]>row[11] or self.raw(c,row)!=raw:
                        raise ValueError("snapshot changed")
                    c.execute("UPDATE packets SET compressed=NULL,cold_partition=? WHERE sha256=?",(name,m[0]))
            return n

    def verify_restore(self,target):
        """Restore all metadata, monotone conflict flags and bytes into native DB.
        Target must be a new private sibling, never the active path.
        """
        target=Path(target)
        if target.resolve()==LIVE.resolve() or target.exists() or target.is_symlink():raise FileExistsError(target)
        private(target.parent,True)
        if shutil.disk_usage(target.parent).free<self.floor+8*v.RESERVE:raise v.Reject(507,"restore storage")
        with tempfile.TemporaryDirectory(prefix=".native-restore-",dir=target.parent) as tmp:
            output=Path(tmp)/"restored.sqlite"
            dst=v.Archive(output,synthetic=False,floor=0)
            with closing(self.connect()) as c,closing(dst.connect()) as d,d:
                c.execute("BEGIN")
                count=c.execute("SELECT count(*) FROM packets").fetchone()[0]
                for row in c.execute(FULL+" WHERE cold_partition IS NULL ORDER BY sha256"):
                    raw=self.raw(c,row)
                    d.execute("INSERT INTO packets VALUES("+",".join("?"*14)+")",row[:14])
                for name,n in c.execute("SELECT name,rows FROM pack_catalog ORDER BY name"):
                    seen=0
                    for m,raw in r.iter_pack(self.folder(c,name)):
                        row=c.execute(FULL+" WHERE sha256=? AND cold_partition=?",(m[0],name)).fetchone()
                        if row is None or not r.same_immutable(m,row) or m[11]>row[11]:raise ValueError("pack/ledger mismatch")
                        d.execute("INSERT INTO packets VALUES("+",".join("?"*14)+")",(*row[:13],zlib.compress(raw,6)));seen+=1
                    if seen!=n:raise ValueError("pack coverage")
                if d.execute("SELECT count(*) FROM packets").fetchone()[0]!=count:raise ValueError("restore count")
                if d.execute("PRAGMA integrity_check").fetchall()!=[("ok",)]:raise ValueError("restore integrity")
                result=p.digest_rows(d.execute(p.SELECT+" ORDER BY sha256"),verify=True)
                def digest_meta(rows):
                    h=hashlib.sha256()
                    for row in rows:h.update(k.canonical(row[:13]))
                    return h.hexdigest()
                if digest_meta(c.execute(FULL+" ORDER BY sha256"))!=digest_meta(d.execute(p.SELECT+" ORDER BY sha256")):
                    raise ValueError("restore metadata digest")
                c.rollback()
            output.rename(target);p.sync_dir(target.parent)
            return result

def stage_from_native(snapshot,stage):
    """Create new candidate in private, NON-live directory from consistent native snapshot."""
    snapshot=private(snapshot);stage=Path(stage)
    if stage.resolve()==LIVE.parent.resolve() or stage.exists() or stage.is_symlink():raise FileExistsError(stage)
    private(stage.parent,True)
    stage.mkdir(mode=0o700);(stage/"compact-packs").mkdir(mode=0o700)
    path=stage/LIVE.name;create_file(path)
    with closing(p.opened(snapshot)) as s,closing(sqlite3.connect(path)) as d,d:
        s.execute("BEGIN");p.check_schema(s)
        d.execute("PRAGMA synchronous=FULL")
        d.execute("PRAGMA auto_vacuum=INCREMENTAL")
        d.executescript(SQL);d.execute("INSERT INTO metadata VALUES(1,?,0)",(VERSION,))
        for row in s.execute(p.SELECT+" ORDER BY sha256"):
            raw=v.restore(row[13],row[12],row[0])
            if k.meta(raw,row[5],row[11])!=row[:13]:raise ValueError("source metadata")
            d.execute("INSERT INTO packets VALUES("+",".join("?"*15)+")",(*row,None))
    return CompactArchive(path)
