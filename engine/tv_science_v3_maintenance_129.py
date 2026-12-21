"""R2-NEW.129 — bounded compact archive maintenance and physical accounting.
Candidate only until an operator performs the separately verified cutover.
No automatic deletion of committed data or unregistered packs.
"""
import argparse
from contextlib import closing,contextmanager
from datetime import datetime,timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import time
import zlib
import tempfile
from collectors import tradingview_science_v3 as v
from engine import tv_science_v3_live_compact as a
from engine import tv_science_v3_partitions as p
from engine import tv_science_v3_compact_pack as k
from engine import tv_science_v3_compact_rotation as r

VERSION="R2-NEW.129"
CHUNK=128
ATTEMPT_RESERVE=CHUNK*(v.MAX_BODY+8192)*3+8*v.RESERVE
PACK_NAME=re.compile(r"\d{4}-\d{2}-\d{2}-[0-9a-f]{64}")
INSERT="INSERT INTO packets VALUES("+",".join("?"*14)+")"

def footprint(path):
    """Logical and allocated bytes; refuse symlinks/special files/hardlinks."""
    path=Path(path)
    if path.is_symlink():raise ValueError("unexpected symlink")
    if path.is_dir():
        a.private(path,True)
        children=[footprint(c) for c in path.iterdir()]
        st=path.stat()
        return sum(x[0] for x in children),st.st_blocks*512+sum(x[1] for x in children)
    st=a.private(path).stat()
    return st.st_size,st.st_blocks*512

def measure(archive,extras=()):
    """Include pack data/index/manifest, orphan, scratch, DB sidecars and explicit rollback copies."""
    with closing(p.opened(archive.path)) as c:
        catalog=dict(c.execute("SELECT name,pack_bytes FROM pack_catalog"))
    entries={}
    for path in [archive.path,*[Path(str(archive.path)+s) for s in ("-journal","-wal","-shm")]]:
        if path.exists() or path.is_symlink():
            try:entries[str(path)]=footprint(path)
            except FileNotFoundError:
                if path==archive.path:raise
                # Journal/WAL may disappear after a concurrent commit.
    groups={"registered":[0,0],"orphan":[0,0],"scratch":[0,0],"rollback":[0,0]}
    orphans=[]; found=set()
    for entry in archive.parts.iterdir():
        try:value=footprint(entry)
        except FileNotFoundError:
            if entry.name.startswith(".staging-"):continue
            raise
        if entry.name in catalog:
            group="registered";found.add(entry.name)
            if value[0]!=catalog[entry.name]:raise ValueError("catalog size mismatch")
        elif PACK_NAME.fullmatch(entry.name) and entry.is_dir():
            group="orphan";orphans.append(entry.name)
        elif entry.name.startswith(".staging-") or entry.name==".rotation.lock":
            group="scratch"
        else:raise ValueError("unknown archive entry")
        for i in range(2):groups[group][i]+=value[i]
    if found!=set(catalog):raise ValueError("missing registered pack")
    seen=set()
    for item in extras:
        path=Path(item)
        if path.is_symlink():raise ValueError("extra symlink")
        resolved=path.resolve()
        if resolved in seen or resolved==archive.path.resolve() or resolved==archive.parts.resolve() or archive.parts.resolve() in resolved.parents or resolved in archive.parts.resolve().parents:
            raise ValueError("overlapping extra")
        if any(x in resolved.parents or resolved in x.parents for x in seen):raise ValueError("overlapping extra")
        seen.add(resolved)
        if path.exists():
            value=footprint(path)
            for i in range(2):groups["rollback"][i]+=value[i]
    totals=[sum(x[i] for x in entries.values())+sum(x[i] for x in groups.values()) for i in range(2)]
    totals[1]+=archive.parts.stat().st_blocks*512
    return {"logical_bytes":totals[0],"allocated_bytes":totals[1],"guard_bytes":max(totals),"groups":groups,
            "orphans":sorted(orphans),"pack_count":len(catalog),"free_bytes":shutil.disk_usage(archive.path.parent).free}

def gate(archive,reserve=0,extras=()):
    status=measure(archive,extras)
    if status["guard_bytes"]+reserve>archive.total_cap or status["free_bytes"]<archive.floor+reserve:
        raise v.Reject(507,"compact_physical_budget")
    return status

def destination_guard(c,parent,floor,max_bytes,reserve=8*v.RESERVE):
    page=c.execute("PRAGMA page_size").fetchone()[0]
    if max_bytes<page or c.execute("PRAGMA page_count").fetchone()[0]*page>max_bytes:
        raise v.Reject(507,"destination_cap")
    if shutil.disk_usage(parent).free<floor+reserve:raise v.Reject(507,"destination_floor")
    c.execute("PRAGMA max_page_count="+str(max_bytes//page))

def native_bound(c):
    # Conservative planning: per-row expense for raw bytes, SQLite B trees/overflow,
    # metadata/index pages and journal. Not a guarantee; runtime checks also apply.
    n,raw=c.execute("SELECT count(*),coalesce(sum(raw_bytes),0) FROM packets").fetchone()
    return 2*raw+32768*n+16*v.RESERVE

@contextmanager
def rotation_lock(archive):
    lock=archive.parts/".rotation.lock"
    fd=os.open(lock,os.O_CREAT|os.O_NOFOLLOW|os.O_RDWR,0o600)
    try:
        a.private(lock);fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB);yield
    finally:os.close(fd)

def fingerprint(row):
    return row[:13],hashlib.sha256(row[13]).digest()

def publish_switch(archive,folder,expected,info,deadline):
    """Pack verified before lock. Within lock compare current byte fingerprints,
    immutable metadata and monotone conflict; never decompress the complete pack."""
    name=folder.name
    manifest=p.file_hash(folder/"manifest.json")
    before=time.monotonic()
    with closing(archive.connect()) as c,c:
        c.execute("BEGIN IMMEDIATE")
        locked=time.monotonic()
        if locked>=deadline:raise TimeoutError("maintenance admission")
        c.execute("INSERT INTO pack_catalog VALUES(?,?,?,?)",(name,info["pack_bytes"],info["rows"],manifest))
        for meta,packed_sha in expected:
            row=c.execute(a.FULL+" WHERE sha256=?",(meta[0],)).fetchone()
            if row is None or row[14] is not None or not r.same_immutable(meta,row) or meta[11]>row[11] or hashlib.sha256(row[13]).digest()!=packed_sha:
                raise ValueError("hot row changed before switch")
            c.execute("UPDATE packets SET compressed=NULL,cold_partition=? WHERE sha256=?",(name,meta[0]))
    return {"moved":len(expected),"switch_wait_ms":round((locked-before)*1000,3),
            "switch_ms":round((time.monotonic()-locked)*1000,3)}

class ScheduledArchive(a.CompactArchive):
    def __init__(self,path,*,extras=(),**kwargs):
        super().__init__(path,**kwargs);self.extras=tuple(Path(x) for x in extras)
    def accept_many(self,packets):
        # Admission includes physical pack/orphan/temp/rollback. The parent still
        # enforces FULL commit, ledger cap, duplicate checks and local free floor.
        gate(self,ATTEMPT_RESERVE+4*v.RESERVE,self.extras)
        return super().accept_many(packets)
    def rotate_bounded(self,day,deadline):
        lo,hi=p.bounds(day)
        if hi>int(datetime.now(timezone.utc).timestamp()*1000000):raise ValueError("closed UTC days only")
        with rotation_lock(self):
            status=gate(self,ATTEMPT_RESERVE,self.extras)
            if status["orphans"]:raise ValueError("recover orphan before new rotation")
            if status["groups"]["scratch"][0]:raise ValueError("review interrupted scratch before rotation")
            if time.monotonic()>=deadline:raise TimeoutError("maintenance admission")
            # Bounded memory (128 x max compressed payload); release reader lock
            # immediately after copying rows, before any decompression/build.
            with closing(self.connect()) as c:
                rows=c.execute(p.SELECT+" WHERE received_us>=? AND received_us<? AND compressed IS NOT NULL ORDER BY sha256 LIMIT ?",(lo,hi,CHUNK)).fetchall()
            if not rows:return {"moved":0}
            if len(rows)>CHUNK or any(len(row[13])>v.MAX_BODY+8192 for row in rows):raise ValueError("bounded snapshot")
            with tempfile.TemporaryDirectory(prefix=".staging-",dir=self.parts) as tmp:
                stage=Path(tmp)/"pack"
                info=k.build(iter(rows),stage,day)
                expected=[fingerprint(row) for row in rows];del rows
                if len(expected)!=info["rows"]:raise ValueError("pack row count")
                if time.monotonic()>=deadline:raise TimeoutError("maintenance admission")
                gate(self,8*v.RESERVE,self.extras)
                folder=self.parts/(day+"-"+info["metadata_sha256"])
                if folder.exists() or folder.is_symlink():raise FileExistsError(folder)
                stage.rename(folder);p.sync_dir(self.parts)
                return publish_switch(self,folder,expected,info,deadline)
    def recover_one(self,deadline):
        """Reconcile a fully verified orphan; mismatch refuses, keeps original bytes."""
        with rotation_lock(self):
            status=measure(self,self.extras)
            if not status["orphans"]:return {"moved":0}
            folder=self.parts/status["orphans"][0]
            info=k.verify(folder)
            if info["rows"]>CHUNK or folder.name.split("-",3)[-1]!=info["metadata_sha256"]:raise ValueError("orphan identity")
            expected=[]
            for meta,raw in r.iter_pack(folder):
                if time.monotonic()>=deadline:raise TimeoutError("recovery admission")
                with closing(self.connect()) as c:
                    row=c.execute(a.FULL+" WHERE sha256=?",(meta[0],)).fetchone()
                if row is None or row[14] is not None or not r.same_immutable(meta,row) or meta[11]>row[11] or v.restore(row[13],row[12],row[0])!=raw:
                    raise ValueError("orphan does not match hot data")
                expected.append((meta,hashlib.sha256(row[13]).digest()))
            if len(expected)!=info["rows"]:raise ValueError("orphan coverage")
            gate(self,8*v.RESERVE,self.extras)
            return publish_switch(self,folder,expected,info,deadline)
    def maintenance_once(self,seconds=15,max_chunks=2):
        """Cooperative soft budget + bounded chunks; deployed unit must impose hard timeout."""
        if not (0<seconds<=30 and 1<=max_chunks<=4):raise ValueError("maintenance settings")
        started=time.monotonic();deadline=started+seconds
        runs=[];reclaims=[];state="ok"
        try:
            for _ in range(max_chunks):
                if time.monotonic()>=deadline:state="deferred_deadline";break
                status=measure(self,self.extras)
                if status["orphans"]:
                    runs.append(self.recover_one(deadline));continue
                with closing(self.connect()) as c:
                    oldest=c.execute("SELECT min(received_us) FROM packets WHERE compressed IS NOT NULL").fetchone()[0]
                if oldest is None:break
                day=datetime.fromtimestamp(oldest/1000000,timezone.utc).date()
                if day>=datetime.now(timezone.utc).date():break
                runs.append(self.rotate_bounded(day.isoformat(),deadline))
            if time.monotonic()<deadline and measure(self,self.extras)["free_bytes"]>=self.floor+8*v.RESERVE:
                # Small physical reclamation only; no full VACUUM on the serving archive.
                for _ in range(4):
                    if time.monotonic()>=deadline:break
                    with closing(self.connect()) as c:
                        if c.execute("PRAGMA auto_vacuum").fetchone()[0]!=2:raise ValueError("incremental vacuum required")
                        before=c.execute("PRAGMA freelist_count").fetchone()[0]
                        if not before:break
                        t=time.monotonic()
                        c.execute("PRAGMA incremental_vacuum(128)").fetchall()
                        after=c.execute("PRAGMA freelist_count").fetchone()[0]
                        reclaims.append({"free_pages_removed":before-after,"ms":round((time.monotonic()-t)*1000,3)})
                        if after>=before:break
        except (BlockingIOError,TimeoutError):state="deferred_busy_or_deadline"
        return {"version":VERSION,"state":state,"runs":runs,"reclaims":reclaims,"elapsed_ms":round((time.monotonic()-started)*1000,2),"storage":measure(self,self.extras)}

    def restore_bounded(self,target,*,max_bytes):
        """Offline consistent restore. Budget preflight and SQLite page cap.
        Caller must quiesce the writer before using output for rollback."""
        target=Path(target);a.private(target.parent,True)
        if target.resolve()==a.LIVE.resolve() or target.exists() or target.is_symlink():raise FileExistsError(target)
        if type(max_bytes) is not int or max_bytes<16*v.RESERVE:raise ValueError("restore max_bytes")
        with closing(self.connect()) as src:
            src.execute("BEGIN");bound=native_bound(src)
            if bound>max_bytes or shutil.disk_usage(target.parent).free<self.floor+2*bound:raise v.Reject(507,"restore_budget")
            with tempfile.TemporaryDirectory(prefix=".native-restore-",dir=target.parent) as tmp:
                out=Path(tmp)/"restored.sqlite";dst=v.Archive(out,synthetic=False,floor=0)
                with closing(dst.connect()) as d,d:
                    destination_guard(d,tmp,self.floor,max_bytes)
                    n=0
                    def insert(row):
                        nonlocal n
                        destination_guard(d,tmp,self.floor,max_bytes)
                        d.execute(INSERT,row);n+=1
                    for row in src.execute(a.FULL+" WHERE cold_partition IS NULL ORDER BY sha256"):
                        self.raw(src,row);insert(row[:14])
                    for name,count in src.execute("SELECT name,rows FROM pack_catalog ORDER BY name"):
                        seen=0
                        for meta,raw in r.iter_pack(self.folder(src,name)):
                            row=src.execute(a.FULL+" WHERE sha256=? AND cold_partition=?",(meta[0],name)).fetchone()
                            if row is None or not r.same_immutable(meta,row) or meta[11]>row[11]:raise ValueError("restore mismatch")
                            insert((*row[:13],zlib.compress(raw,6)));seen+=1
                        if seen!=count:raise ValueError("restore coverage")
                    if n!=src.execute("SELECT count(*) FROM packets").fetchone()[0]:raise ValueError("restore count")
                    if d.execute("PRAGMA integrity_check").fetchall()!=[("ok",)]:raise ValueError("restore integrity")
                    expected=hashlib.sha256();actual=hashlib.sha256()
                    for row in src.execute(a.FULL+" ORDER BY sha256"):expected.update(k.canonical(row[:13]))
                    for row in d.execute(p.SELECT+" ORDER BY sha256"):actual.update(k.canonical(row[:13]))
                    if expected.digest()!=actual.digest():raise ValueError("restore metadata")
                    result=p.digest_rows(d.execute(p.SELECT+" ORDER BY sha256"),verify=True)
                    destination_guard(d,tmp,self.floor,max_bytes)
                src.rollback();out.rename(target);p.sync_dir(target.parent)
                return result

def stage_bounded(snapshot,stage,*,max_bytes=2*1024**3,floor=v.FLOOR):
    """Create new independent stage from an immutable native snapshot only."""
    snapshot=a.private(snapshot);stage=Path(stage)
    if snapshot.resolve()==a.LIVE.resolve() or stage.resolve()==a.LIVE.parent.resolve() or stage.exists() or stage.is_symlink():raise ValueError("candidate path")
    a.private(stage.parent,True)
    with closing(p.opened(snapshot)) as src:
        src.execute("BEGIN");p.check_schema(src);bound=native_bound(src)
        if bound>max_bytes or shutil.disk_usage(stage.parent).free<floor+2*bound:raise v.Reject(507,"stage_budget")
        stage.mkdir(mode=0o700);(stage/"compact-packs").mkdir(mode=0o700)
        path=stage/a.LIVE.name;a.create_file(path)
        with closing(sqlite3.connect(path)) as dst,dst:
            dst.execute("PRAGMA synchronous=FULL");dst.execute("PRAGMA auto_vacuum=INCREMENTAL")
            dst.executescript(a.SQL)
            destination_guard(dst,stage,floor,max_bytes)
            dst.execute("INSERT INTO metadata VALUES(1,?,0)",(a.VERSION,))
            for row in src.execute(p.SELECT+" ORDER BY sha256"):
                if k.meta(v.restore(row[13],row[12],row[0]),row[5],row[11])!=row[:13]:raise ValueError("source metadata")
                destination_guard(dst,stage,floor,max_bytes)
                dst.execute("INSERT INTO packets VALUES("+",".join("?"*15)+")",(*row,None))
            destination_guard(dst,stage,floor,max_bytes)
    return ScheduledArchive(path,cap=max_bytes,floor=floor)

def main():
    parser=argparse.ArgumentParser(description="Candidate compact maintenance (not enabled in live timer)")
    parser.add_argument("--db",required=True,type=Path);parser.add_argument("--once",action="store_true",required=True)
    parser.add_argument("--extra",action="append",type=Path,default=[])
    args=parser.parse_args()
    if args.db.resolve()==a.LIVE.resolve():parser.error("live activation is a separate verified cutover")
    archive=ScheduledArchive(args.db,extras=args.extra)
    print(json.dumps(archive.maintenance_once()))
if __name__=="__main__":main()
