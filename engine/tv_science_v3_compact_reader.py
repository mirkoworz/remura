"""R2-NEW.118: read-only metadata and payload bridge for isolated compact TV ledgers."""
from contextlib import closing,contextmanager
import json,re,shutil,sqlite3,tempfile
from pathlib import Path
from collectors import tradingview_science_v3 as v
from engine import tv_science_v3_partitions as p
from engine import tv_science_v3_archive_index as i
from engine import tv_science_v3_compact_rotation as r
from engine import tv_science_v3_compact_pack as k
from engine import tv_science_v3_rotation_rehearsal as base

VERSION="R2-NEW.118"
COLUMNS=(*p.COLUMNS,"cold_partition")

def check(c):
    if c.execute("SELECT version,synthetic FROM metadata").fetchall()!=[(base.VERSION,1)]:
        raise ValueError("isolated rehearsal ledger required")
    if tuple(x[1] for x in c.execute("PRAGMA table_info(packets)"))!=COLUMNS:
        raise ValueError("compact ledger schema")

def folder_for(ledger,name):
    if not isinstance(name,str) or not i.NAME.fullmatch(name):
        raise ValueError("pack identity")
    root=ledger.parent/"packs";folder=root/name
    if root.is_symlink() or folder.is_symlink() or not folder.is_dir():
        raise ValueError("pack path")
    for f in ("manifest.json","index.sqlite","blocks.bin"):
        path=folder/f
        if path.is_symlink() or not path.is_file():raise ValueError("pack file")
    manifest=folder/"manifest.json"
    if manifest.stat().st_size>8192:raise ValueError("manifest cap")
    data=json.loads(manifest.read_text())
    if data["utc_receipt_day"]+"-"+data["metadata_sha256"]!=name:
        raise ValueError("pack name mismatch")
    if type(data["rows"]) is not int or not 1<=data["rows"]<=i.MAX_INPUT_ROWS:
        raise ValueError("pack row cap")
    return folder,data["rows"]

def ledger_path(path):
    path=Path(path)
    if path.name!="rehearsal-ledger.sqlite" or path.is_symlink() or not path.is_file():
        raise ValueError("isolated rehearsal path")
    return path

@contextmanager
def index(path,*,floor=v.FLOOR):
    """Ledger is authority; unreferenced pack rows/dirs never enter the index."""
    path=ledger_path(path)
    if shutil.disk_usage(path.parent).free<floor+512*1024**2:raise ValueError("storage floor")
    with tempfile.TemporaryDirectory(prefix="tv-compact-index-",dir=path.parent) as tmp:
        with closing(p.opened(path)) as src,closing(sqlite3.connect(Path(tmp)/"index.sqlite")) as dst:
            src.execute("BEGIN");check(src)
            dst.execute("PRAGMA cache_size=-4096");dst.execute("PRAGMA temp_store=FILE")
            dst.executescript(i.SCHEMA)
            n=i.ingest(dst,src.execute(i.SELECT+" WHERE cold_partition IS NULL"),"live",i.MAX_INPUT_ROWS)
            hot=n;seen=0;parts=[]
            refs=src.execute("SELECT cold_partition,count(*) FROM packets WHERE cold_partition IS NOT NULL GROUP BY cold_partition ORDER BY cold_partition LIMIT ?",(i.MAX_PARTITIONS+1,)).fetchall()
            if len(refs)>i.MAX_PARTITIONS:raise ValueError("partition limit")
            for name,count in refs:
                folder,pack_rows=folder_for(path,name)
                seen+=pack_rows
                if seen+hot>i.MAX_INPUT_ROWS:raise ValueError("verification row budget")
                matched=0
                for m,raw in r.iter_pack(folder):
                    row=src.execute(r.FULL_SELECT+" WHERE sha256=? AND cold_partition=?",(m[0],name)).fetchone()
                    if row is None:continue # staged/unreferenced copy, never a new packet
                    if row[13] is not None or not r.same_immutable(row,m) or (m[11] and not row[11]):
                        raise ValueError("ledger/pack metadata mismatch")
                    matched+=i.ingest(dst,[row[:13]],name,i.MAX_INPUT_ROWS-n-matched)
                if matched!=count:raise ValueError("referenced packet missing")
                n+=matched;parts.append({"partition":name,"rows":matched})
            if src.execute("SELECT count(*) FROM packets").fetchone()[0]!=n:
                raise ValueError("ledger coverage")
            dst.execute("""UPDATE packets SET identity_conflict=1 WHERE event_id IN
                       (SELECT event_id FROM packets GROUP BY event_id HAVING count(*)>1)""")
            dst.commit()
            src.rollback()
            yield dst,{"input_rows":n,"live_rows":hot,"partitions":parts,
                       "live_payload_verification":"not performed by metadata reader",
                       "coverage":"isolated ledger snapshot and verified referenced compact packs",
                       "compact_pack_rows_verified":seen}

def raw_for(path,digest):
    """Resolve and verify a single original payload against authoritative ledger metadata."""
    path=ledger_path(path)
    if not isinstance(digest,str) or not re.fullmatch(r"[a-f0-9]{64}",digest):
        raise ValueError("digest")
    with closing(p.opened(path)) as src:
        src.execute("BEGIN");check(src)
        row=src.execute(r.FULL_SELECT+" WHERE sha256=?",(digest,)).fetchone()
        if row is None:raise KeyError(digest)
        if row[14] is None:raw=v.restore(row[13],row[12],digest);m=k.meta(raw,row[5],row[11])
        else:
            folder,_=folder_for(path,row[14])
            m,raw=k.get(folder,digest)
            if row[13] is not None:raise ValueError("double payload reference")
        if not r.same_immutable(row,m) or (m[11] and not row[11]):
            raise ValueError("payload metadata mismatch")
        src.rollback()
        return row[:13],raw

def desk_projection(conn,start_us):
    """Equivalent aggregate SQL to the inspected C packets projection (no C import)."""
    return {"symbols":conn.execute("""SELECT symbol,count(*),sum(science_claim=1),sum(science_claim IS NULL),
            sum(identity_conflict=1),sum(missing_rows>0),max(close_ms),max(received_us),min(received_us)
            FROM packets GROUP BY symbol ORDER BY symbol LIMIT 64""").fetchall(),
            "daily":conn.execute("""SELECT strftime('%Y-%m-%d',received_us/1000000,'unixepoch'),count(*)
            FROM packets WHERE received_us>=? GROUP BY 1 ORDER BY 1""",(start_us,)).fetchall()}
