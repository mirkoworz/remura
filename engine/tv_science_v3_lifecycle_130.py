"""R2-NEW.130: one timer, one collector, two reversible storage modes.
The lifecycle lock serializes timer cycles, migration, rollback and export.
Provider cohort/auth/ACK logic is intentionally unchanged.
"""
import argparse
from contextlib import closing,contextmanager
import fcntl
import json
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
import time
from datetime import datetime,timezone
from collectors import tradingview_science_v3 as v
from engine import tv_science_v3_live_compact as a
from engine import tv_science_v3_maintenance_129 as m
from engine import tv_science_v3_partitions as p

VERSION="R2-NEW.130"
LOCK=".tv-v3-lifecycle.lock"
BACKUP="tv-v3-cutover-130"
STATUS="tv-v3-storage-live.json"
PULL_RESERVE=32*1024**2
class LifecycleBusy(Exception):pass
# Enough margin for three batches of 8 maximum bodies plus SQLite journal/pages.
def extras(path):
    parent=Path(path).parent
    q=parent/BACKUP
    return (q,) if q.exists() else ()

@contextmanager
def locked(path,*,blocking=False):
    parent=a.private(Path(path).parent,True)
    lock=parent/LOCK
    fd=os.open(lock,os.O_CREAT|os.O_NOFOLLOW|os.O_RDWR,0o600)
    try:
        a.private(lock)
        try:fcntl.flock(fd,fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
        except BlockingIOError as exc:raise LifecycleBusy("lifecycle occupied") from exc
        yield
    finally:os.close(fd)

def marker(path):
    path=a.private(path)
    with closing(p.opened(path)) as c:
        identities=c.execute("SELECT version,synthetic FROM metadata").fetchall()
        cols=tuple(x[1] for x in c.execute("PRAGMA table_info(packets)"))
    if identities==[(v.VERSION,0)] and cols==p.COLUMNS:return "native"
    if identities==[(a.VERSION,0)] and cols==(*p.COLUMNS,"cold_partition"):return "compact"
    raise ValueError("unrecognized real storage marker")

class CycleArchive(m.ScheduledArchive):
    """Only under lifecycle lock: one inventory admission for up to 24 writes.
    Parent CompactArchive still enforces per-transaction ledger/cold cap and free floor.
    No concurrent rotation under this same lock. Direct admin calls retain native access.
    """
    def begin_cycle(self):
        self.admitted=False
        info=m.gate(self,m.ATTEMPT_RESERVE+PULL_RESERVE,self.extras)
        self.admitted=True;self.batch_calls=0
        return info
    def accept_many(self,packets):
        if not getattr(self,"admitted",False) or self.batch_calls>=3:
            raise ValueError("cycle not admitted or batch limit")
        self.batch_calls+=1
        return a.CompactArchive.accept_many(self,packets)

def select(path,*,floor=v.FLOOR):
    mode=marker(path)
    if mode=="native":return mode,v.Archive(path,synthetic=False,cap=a.LEDGER_CAP,floor=floor)
    return mode,CycleArchive(path,extras=extras(path),floor=floor)

def atomic_json(path,doc):
    path=Path(path)
    if path.exists() or path.is_symlink():a.private(path)
    with tempfile.NamedTemporaryFile(dir=path.parent,prefix=".tv-status-",delete=False) as f:
        name=Path(f.name)
        try:
            os.fchmod(f.fileno(),0o600);f.write(json.dumps(doc,separators=(",",":"),sort_keys=True).encode())
            f.flush();os.fsync(f.fileno());os.replace(name,path);p.sync_dir(path.parent)
        finally:
            if name.exists():name.unlink()

def status(path,mode,archive,measured=None,maintenance=None):
    if mode=="compact":
        measured=measured if measured is not None else m.measure(archive,archive.extras)
        rb=measured["groups"]["rollback"]
        state={"logical_bytes":measured["logical_bytes"],"allocated_bytes":measured["allocated_bytes"],
          "serving_logical_bytes":measured["logical_bytes"]-rb[0],"serving_allocated_bytes":measured["allocated_bytes"]-rb[1],
          "guard_bytes":measured["guard_bytes"],"rollback_logical_bytes":rb[0],"orphan_count":len(measured["orphans"]),
          "pack_count":measured["pack_count"],"free_bytes":measured["free_bytes"]}
    else:
        size=Path(path).stat().st_size
        serving=[size,Path(path).stat().st_blocks*512]
        for suffix in ("-journal","-wal","-shm"):
            f=Path(str(path)+suffix)
            try:
                if f.exists():
                    b=m.footprint(f);serving=[serving[i]+b[i] for i in range(2)]
            except FileNotFoundError:pass
        extra=[0,0]
        for folder in (*extras(path),Path(path).parent/"compact-packs"):
            if folder.exists():
                b=m.footprint(folder);extra=[extra[i]+b[i] for i in range(2)]
        totals=[serving[i]+extra[i] for i in range(2)]
        state={"logical_bytes":totals[0],"allocated_bytes":totals[1],"guard_bytes":max(totals),"serving_logical_bytes":serving[0],
          "serving_allocated_bytes":serving[1],"rollback_logical_bytes":extra[0],"orphan_count":0,"pack_count":0,"free_bytes":shutil.disk_usage(Path(path).parent).free}
    state.update(version=VERSION,mode=mode,generated_us=int(time.time()*1000000),ledger_bytes=Path(path).stat().st_size,
                 maintenance=maintenance if maintenance is not None else "not_run")
    atomic_json(Path(path).parent/STATUS,state)
    return state

def run_cycle(path,transport,drain,*,floor=v.FLOOR):
    """Collect first. Maintenance only after successful drain and within existing unit budget."""
    started=time.monotonic()
    try:
        with locked(path):
            mode,archive=select(path,floor=floor)
            if mode=="compact":archive.begin_cycle()
            result=drain(archive,transport)
            state="not_run";report=None
            elapsed=time.monotonic()-started
            if mode=="compact" and not result["ack_shortfall"] and result["received"]<24 and elapsed<15:
                # The 45s existing systemd unit is hard bound. Maintenance has soft admission cutoff.
                try:
                    report=archive.maintenance_once(seconds=min(10,20-elapsed),max_chunks=1)
                    state=report["state"]
                except Exception as exc:
                    # All ACKs already committed; maintenance failure is reported and retried.
                    # Never log payloads/credentials nor discard files.
                    state="ERROR:"+type(exc).__name__
            measured=report["storage"] if report else None
            telemetry=status(path,mode,archive,measured,state)
            result.update(lifecycle_version=VERSION,archive_mode=mode,archive_bytes=telemetry["serving_logical_bytes"],
                          ledger_bytes=telemetry["ledger_bytes"],physical_guard_bytes=telemetry.get("guard_bytes",telemetry["allocated_bytes"]),
                          cap_bytes=a.TOTAL_CAP if mode=="compact" else a.LEDGER_CAP,ledger_cap_bytes=a.LEDGER_CAP,
                          storage_review=((telemetry["guard_bytes"]*5>=a.TOTAL_CAP*4 or telemetry["ledger_bytes"]*5>=a.LEDGER_CAP*4) if mode=="compact" else result["storage_review"]),
                          maintenance=state,rotated=sum(x["moved"] for x in report["runs"]) if report else 0,
                          packs=telemetry["pack_count"])
            return result
    except LifecycleBusy:
        # Lifecycle cutover owns the lock; no pull or ACK this cycle.
        return {"lifecycle_version":VERSION,"state":"lifecycle_busy","received":0,"acknowledged":0}

def native_digest(path):
    with closing(p.opened(path)) as c:
        c.execute("BEGIN");p.check_schema(c)
        if c.execute("PRAGMA integrity_check").fetchall()!=[("ok",)]:raise ValueError("native integrity")
        return p.digest_rows(c.execute(p.SELECT+" ORDER BY sha256"),verify=True)

def backup_db(source,target):
    a.create_file(target)
    with closing(p.opened(source)) as src,closing(sqlite3.connect(target)) as dst:src.backup(dst)
    a.private(target)
    with open(target,"rb") as f:os.fsync(f.fileno())
    p.sync_dir(target.parent)

def no_sidecars(path):
    for suffix in ("-wal","-shm","-journal"):
        if Path(str(path)+suffix).exists() or Path(str(path)+suffix).is_symlink():raise ValueError("archive sidecar present")

def cutover(path,*,floor=v.FLOOR):
    """Operator action. One atomic DB replacement after a verified offline rehearsal.
    Keep original native backup and exact verified restore. No provider calls."""
    path=Path(path);started=time.monotonic()
    with locked(path):
        if marker(path)!="native":raise ValueError("native cutover requires native marker")
        no_sidecars(path)
        root=path.parent/BACKUP;parts=path.parent/"compact-packs"
        if root.exists() or root.is_symlink() or parts.exists() or parts.is_symlink():raise FileExistsError("previous cutover artifacts; retain and review")
        if shutil.disk_usage(path.parent).free<floor+128*v.RESERVE:raise v.Reject(507,"cutover_floor")
        root.mkdir(mode=0o700);snapshot=root/"native-before.sqlite"
        backup_db(path,snapshot);expected=native_digest(snapshot)
        candidate=m.stage_bounded(snapshot,root/"candidate",floor=floor)
        rehearsal=candidate.maintenance_once(seconds=12,max_chunks=2)
        restored=root/"native-verified.sqlite"
        verified=candidate.restore_bounded(restored,max_bytes=a.LEDGER_CAP)
        if verified!=expected or native_digest(path)!=expected:raise ValueError("cutover equivalence")
        no_sidecars(path);no_sidecars(candidate.path)
        # Pack folder must already exist before ledger publication. Crash before DB
        # replace leaves native serving; artifacts retained for operator review.
        candidate.parts.rename(parts);p.sync_dir(path.parent)
        os.replace(candidate.path,path);p.sync_dir(path.parent)
        mode,archive=select(path,floor=floor)
        if mode!="compact":raise ValueError("cutover marker")
        telemetry=status(path,mode,archive)
        doc={"version":VERSION,"mode":mode,"native_before":expected,"restored":verified,
             "rotated":sum(x["moved"] for x in rehearsal["runs"]),"storage":telemetry,
             "elapsed_s":round(time.monotonic()-started,3)}
        atomic_json(root/"cutover.json",doc)
        return doc

def rollback(path,*,floor=v.FLOOR):
    """Rehydrate current compact data, including all post-cutover ACKs, before replacing.
    Keep the compact DB snapshot and all packs. No deletion and no provider calls."""
    path=Path(path);started=time.monotonic()
    with locked(path):
        if marker(path)!="compact":raise ValueError("compact rollback requires compact marker")
        no_sidecars(path)
        mode,archive=select(path,floor=floor)
        root=a.private(path.parent/BACKUP,True)
        folder=root/("rollback-"+str(time.time_ns()));folder.mkdir(mode=0o700)
        target=folder/"restored-native.sqlite"
        restored=archive.restore_bounded(target,max_bytes=a.LEDGER_CAP)
        before=root/"native-before.sqlite"
        original=native_digest(before)
        with closing(p.opened(target)) as new,closing(p.opened(before)) as old:
            for row in old.execute(p.SELECT+" ORDER BY sha256"):
                current=new.execute(p.SELECT+" WHERE sha256=?",(row[0],)).fetchone()
                if current is None or current[:11]!=row[:11] or current[12:]!=row[12:] or current[11]<row[11]:
                    raise ValueError("rollback lost original row")
        if restored["rows"]<original["rows"]:raise ValueError("rollback count")
        compact_copy=folder/"compact-ledger.sqlite";backup_db(path,compact_copy)
        no_sidecars(path);no_sidecars(target)
        # Pack root is retained in canonical directory. Compact backup ledger can be
        # recovered with that root by copying into a candidate directory.
        os.replace(target,path);p.sync_dir(path.parent)
        if native_digest(path)!=restored:raise ValueError("rollback publication")
        mode,archive=select(path,floor=floor);status(path,mode,archive)
        doc={"version":VERSION,"mode":mode,"restored":restored,"original_rows":original["rows"],
             "new_rows":restored["rows"]-original["rows"],"elapsed_s":round(time.monotonic()-started,3)}
        atomic_json(folder/"rollback.json",doc)
        return doc

def export_native(path,target,*,floor=v.FLOOR):
    """Legacy B readers can use explicit snapshot without touching serving archive."""
    target=Path(target);a.private(target.parent,True)
    if target.exists() or target.is_symlink() or target.resolve()==Path(path).resolve():raise FileExistsError(target)
    with locked(path):
        mode,archive=select(path,floor=floor)
        if mode=="compact":return archive.restore_bounded(target,max_bytes=a.LEDGER_CAP)
        backup_db(path,target);return native_digest(target)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=("cutover","rollback","export-native"))
    parser.add_argument("--db",type=Path,default=a.LIVE)
    parser.add_argument("--target",type=Path)
    args=parser.parse_args()
    if args.action=="export-native":
        if args.target is None:parser.error("--target required")
        out=export_native(args.db,args.target)
    elif args.action=="cutover":out=cutover(args.db)
    else:out=rollback(args.db)
    print(json.dumps(out))
if __name__=="__main__":main()
