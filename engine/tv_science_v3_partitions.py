"""R2-NEW.085: verified copy-only UTC receipt partitions. Never delete live rows."""
import argparse
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile

from collectors import tradingview_science_v3 as v

VERSION = "R2-NEW.085"
DB = Path("/srv/remura2/private/tv-v3-production-real.sqlite")
ROOT = DB.parent / "tv-v3-partitions"
COLUMNS = ("sha256","event_id","symbol","close_ms","sent_ms","received_us",
           "schema_name","config_sha256","footprint_status","missing_rows",
           "science_claim","identity_conflict","raw_bytes","compressed")
SELECT = "SELECT " + ",".join(COLUMNS) + " FROM packets"
DAY_US = 86400 * 1000000

def bounds(day):
    d = date.fromisoformat(day)
    if d.isoformat() != day:
        raise ValueError("canonical UTC date required")
    lo = (d - date(1970,1,1)).days * DAY_US
    return lo, lo + DAY_US

def opened(path):
    c = sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True, timeout=.5)
    c.execute("PRAGMA query_only=ON")
    return c

def check_schema(c):
    if c.execute("SELECT version,synthetic FROM metadata").fetchall() != [(v.VERSION,0)]:
        raise ValueError("expected real archive")
    if tuple(x[1] for x in c.execute("PRAGMA table_info(packets)")) != COLUMNS:
        raise ValueError("archive schema mismatch")

def check_metadata_schema(c):
    """Read-only metadata contract; native replica creation remains native-only."""
    marker=c.execute("SELECT version,synthetic FROM metadata").fetchall()
    cols=tuple(x[1] for x in c.execute("PRAGMA table_info(packets)"))
    if marker==[(v.VERSION,0)] and cols==COLUMNS:return
    if marker==[("R2-NEW.128-compact-v1",0)] and cols==(*COLUMNS,"cold_partition"):return
    raise ValueError("unrecognized real archive metadata schema")

def rows(c, day):
    return c.execute(SELECT+" WHERE received_us>=? AND received_us<? ORDER BY sha256",bounds(day))

def digest_rows(iterator, *, verify=False):
    h = hashlib.sha256()
    n = raw_bytes = packed_bytes = 0
    for row in iterator:
        if verify:
            raw = v.restore(row[13],row[12],row[0])
            m = v.validate(raw)
            if (m.event,m.symbol,m.close_ms,m.sent_ms,m.schema,m.config_sha,m.footprint_status,
                m.missing_rows,m.science_claim) != row[1:5]+row[6:11]:
                raise ValueError("packet metadata mismatch")
            if row[11] not in (0,1):
                raise ValueError("invalid conflict flag")
        h.update(json.dumps(row[:13],ensure_ascii=False,separators=(",",":")).encode())
        h.update(b"\n")
        h.update(hashlib.sha256(row[13]).digest())
        n += 1
        raw_bytes += row[12]
        packed_bytes += len(row[13])
    return {"rows":n,"row_sha256":h.hexdigest(),"raw_bytes":raw_bytes,"compressed_bytes":packed_bytes}

def file_hash(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()

def verify_partition(folder, *, source=None):
    folder = Path(folder)
    m = json.loads((folder/"manifest.json").read_text())
    if m["version"] != VERSION or m["kind"] != "real-copy-only":
        raise ValueError("manifest version")
    day = m["utc_receipt_day"]
    lo, hi = bounds(day)
    p = folder/"packets.sqlite"
    if file_hash(p) != m["sqlite_sha256"]:
        raise ValueError("file hash mismatch")
    with closing(opened(p)) as c:
        check_schema(c)
        if c.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise ValueError("sqlite integrity")
        if c.execute("SELECT count(*) FROM packets WHERE received_us<? OR received_us>=?",(lo,hi)).fetchone()[0]:
            raise ValueError("out-of-day packet")
        stats = digest_rows(rows(c,day),verify=True)
    if stats != m["stats"] or stats["rows"] == 0:
        raise ValueError("row manifest mismatch")
    result = {"partition":str(folder),"utc_receipt_day":day,**stats,"verified":True}
    if source is not None:
        with closing(opened(source)) as c:
            check_schema(c)
            result["matches_live_snapshot"] = digest_rows(rows(c,day)) == stats
    return result

def sync_dir(p):
    fd = os.open(p,os.O_RDONLY | os.O_DIRECTORY)
    try: os.fsync(fd)
    finally: os.close(fd)

def export_day(source, root, day, *, today=None, floor=v.FLOOR):
    source,root = Path(source),Path(root)
    bounds(day)
    if date.fromisoformat(day) >= (today or datetime.now(timezone.utc).date()):
        raise ValueError("only closed UTC receipt days")
    if root.is_symlink() or source.is_symlink() or not source.is_file():
        raise ValueError("invalid paths")
    if shutil.disk_usage(root.parent).free < floor + 128*1024**2:
        raise ValueError("storage floor")
    root.mkdir(mode=0o700,exist_ok=True)
    if root.stat().st_mode & 0o077:
        raise PermissionError("private partition root required")
    with tempfile.TemporaryDirectory(prefix=".stage-",dir=root) as tmp:
        stage = Path(tmp)/"partition"
        stage.mkdir(mode=0o700)
        p = stage/"packets.sqlite"
        a = v.Archive(p,synthetic=False,floor=floor)
        with closing(opened(source)) as src, closing(a.connect()) as dst:
            src.execute("BEGIN")
            check_schema(src)
            # Copy exact stored rows; do not re-ingest or recalculate receipt/conflict metadata.
            cursor = rows(src,day)
            with dst:
                while batch := cursor.fetchmany(128):
                    dst.executemany("INSERT INTO packets VALUES("+",".join("?"*14)+")",batch)
            expected = digest_rows(rows(src,day))
            src.rollback()
        if not expected["rows"]:
            return {"utc_receipt_day":day,"rows":0,"published":False}
        with closing(opened(p)) as dst:
            if digest_rows(rows(dst,day),verify=True) != expected:
                raise ValueError("snapshot copy mismatch")
        manifest = {"version":VERSION,"kind":"real-copy-only","utc_receipt_day":day,
                    "created_utc":datetime.now(timezone.utc).isoformat(),
                    "stats":expected,"sqlite_sha256":file_hash(p),
                    "note":"Conflict flags reflect snapshot; later arrivals may change live state. No deletion."}
        mf = stage/"manifest.json"
        with mf.open("x",encoding="utf-8") as f:
            os.chmod(mf,0o600)
            json.dump(manifest,f,sort_keys=True,indent=2)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        verify_partition(stage)
        sync_dir(stage)
        target = root/(day+"-"+expected["row_sha256"])
        try:
            stage.rename(target)
            sync_dir(root)
            published = True
        except OSError:
            if not target.is_dir():
                raise
            published = False
        result = verify_partition(target,source=source)
        if result["row_sha256"] != expected["row_sha256"]:
            raise ValueError("partition name collision")
        return {**result,"published":published}

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db",type=Path,default=DB)
    parser.add_argument("--root",type=Path,default=ROOT)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--day")
    group.add_argument("--verify",type=Path)
    args = parser.parse_args()
    result = (export_day(args.db,args.root,args.day) if args.day else
              verify_partition(args.verify,source=args.db))
    print(json.dumps(result,sort_keys=True))

if __name__ == "__main__":
    main()
