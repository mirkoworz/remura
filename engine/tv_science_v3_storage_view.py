"""R2-NEW.129 read-only compatibility for native and compact TV history.
Use from Group C for storage metrics; Group A/B may retrieve exact original bytes.
No collector changes or network calls.
"""
from contextlib import closing,contextmanager
from pathlib import Path
import shutil
from types import SimpleNamespace
from collectors import tradingview_science_v3 as v
from engine import tv_science_v3_live_compact as a
from engine import tv_science_v3_maintenance_129 as m
from engine import tv_science_v3_partitions as p

@contextmanager
def view(path):
    path=a.private(path)
    with closing(p.opened(path)) as c:
        c.execute("BEGIN")
        marker=c.execute("SELECT version,synthetic FROM metadata").fetchall()
        cols=tuple(x[1] for x in c.execute("PRAGMA table_info(packets)"))
        if marker==[(v.VERSION,0)] and cols==p.COLUMNS:
            yield c,None
        elif marker==[(a.VERSION,0)] and cols==(*p.COLUMNS,"cold_partition"):
            # Read-only: do not call the writer constructor (journal mode).
            obj=a.CompactArchive.__new__(a.CompactArchive)
            obj.path=path;obj.parts=a.private(path.parent/"compact-packs",True)
            yield c,obj
        else:raise ValueError("unrecognized real archive")
        c.rollback()

def read_storage(path,extras=()):
    path=Path(path)
    with view(path) as (c,obj):
        if obj:
            status=m.measure(obj,extras)
            return {"mode":"compact","ledger_bytes":path.stat().st_size,**status}
        total=sum(m.footprint(x)[0] for x in [path,*[Path(str(path)+s) for s in ("-wal","-shm","-journal")]] if x.exists())
        return {"mode":"native","ledger_bytes":path.stat().st_size,"logical_bytes":total,"free_bytes":shutil.disk_usage(path.parent).free}

def get_packet(path,digest):
    """Return full metadata and exact bytes from either native or compact archive."""
    with view(path) as (c,obj):
        row=c.execute((a.FULL if obj else p.SELECT)+" WHERE sha256=?",(digest,)).fetchone()
        if row is None:return None
        raw=obj.raw(c,row) if obj else v.restore(row[13],row[12],row[0])
        return row[:13],raw

def audit_symbol(path,symbol,limit=288):
    from engine import tv_science_v3_pilot_audit as audit
    if symbol not in audit.COHORTS[audit.MODE] or not 1<=limit<=2016:raise ValueError("audit bounds")
    with view(path) as (c,obj):
        total=c.execute("SELECT count(*) FROM packets WHERE symbol=?",(symbol,)).fetchone()[0]
        rows=c.execute("SELECT sha256,NULL,raw_bytes,close_ms,sent_ms,received_us,identity_conflict,config_sha256 FROM packets WHERE symbol=? ORDER BY close_ms DESC,sha256 LIMIT ?",(symbol,limit)).fetchall()[::-1]
        def resolve(item):
            row=c.execute((a.FULL if obj else p.SELECT)+" WHERE sha256=?",(item[0],)).fetchone()
            return (obj.raw(c,row),0) if obj else (v.restore(row[13],row[12],row[0]),len(row[13]))
        return audit.summarize(symbol,total,rows,resolve,measure_packed=not bool(obj))
