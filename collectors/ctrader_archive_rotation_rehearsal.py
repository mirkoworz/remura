"""R2-NEW.099: offline physical rotation rehearsal, exclusively in disposable SQLite copies."""
import argparse, hashlib, json, os, shutil, sqlite3, tempfile, time
from contextlib import closing
from itertools import zip_longest
from pathlib import Path
from collectors import ctrader_archive_reader as reader
from collectors import ctrader_depth_pack as depth
VERSION = "R2-NEW.099"
FLOOR = 12 * 1024**3

def qi(name):
    return '"' + name.replace('"', '""') + '"'

def check(db):
    if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
        raise ValueError("integrity check")
    if db.execute("PRAGMA foreign_key_check").fetchone() is not None:
        raise ValueError("foreign key check")

def same(a, b, label):
    sentinel = object()
    for x, y in zip_longest(a, b, fillvalue=sentinel):
        if x != y:
            raise ValueError(label)

def backup(source, dest):
    """Online SQLite backup from a query-only connection; never raw-copy live WAL."""
    if dest.exists():
        raise FileExistsError(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(source.resolve(strict=True).as_uri()+"?mode=ro", uri=True, timeout=5)) as src:
        src.execute("PRAGMA query_only=ON")
        with closing(sqlite3.connect(dest)) as dst:
            src.backup(dst, pages=512, sleep=.05)
            dst.execute("PRAGMA journal_mode=DELETE")
            check(dst)
    return reader.sha_file(dest)

def schema(db):
    return list(db.execute("SELECT type,name,tbl_name,sql FROM sqlite_master ORDER BY type,name"))

def other_tables(a, b, excluded):
    same(schema(a), schema(b), "schema changed")
    for typ, name, _, sql in schema(a):
        if typ != "table" or name == excluded:
            continue
        if sql is None or sql.upper().startswith("CREATE VIRTUAL"):
            raise ValueError("unsupported schema")
        cols = list(a.execute("PRAGMA table_info("+qi(name)+")"))
        order = ",".join(qi(c[1]) for c in cols)
        # Compare implicit rowid too when accessible (VACUUM may change it).
        rowid = "" if "WITHOUT ROWID" in sql.upper() else "_rowid_,"
        if rowid and any(c[1].lower() == "_rowid_" for c in cols):
            raise ValueError("shadowed rowid")
        q = "SELECT "+rowid+"* FROM "+qi(name)+" ORDER BY "+rowid+order
        same(a.execute(q), b.execute(q), "non-rotated table changed: "+name)

def cold_rows(pack, role, sha):
    # Caller keeps the published pack read-only; verify the exact file each phase.
    if reader.sha_file(pack) != sha:
        raise ValueError("pack file digest mismatch")
    with reader.ro(pack) as db:
        meta = {k:json.loads(v) for k,v in db.execute("SELECT key,value FROM metadata")}
        module,*_ = reader.spec(role)
        cutoff = meta["cutoff_received_us_exclusive"]
        if meta["version"] != module.VERSION or type(cutoff) is not int or cutoff <= 0 or cutoff % depth.DAY:
            raise ValueError("pack format/cutoff")
        yield from reader.checked_cold(db,role,meta)

def copy_only_role(source_root, sandbox, role, pack, sha):
    module, rel, table, cols, st, scols, pk, count = reader.spec(role)
    source = source_root / rel
    original = sandbox / "original" / rel
    workroot = sandbox / "rotated"
    work = workroot / rel
    # Fresh sandbox paths only, no overwrite of any source path.
    if work.exists() or original.exists() or source.resolve() in (work.resolve(), original.resolve()):
        raise ValueError("not a fresh copy destination")
    start = time.monotonic()
    backup_sha = backup(source, original)
    os.chmod(original, 0o400)
    work.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(original, work)
    os.chmod(work, 0o600)
    if reader.sha_file(work) != backup_sha:
        raise ValueError("backup clone mismatch")
    before = work.stat().st_size
    with reader.ro(original) as base:
        # Exact closed-row match BEFORE deleting anything, so late arrivals or
        # stale packs fail safely. Session metadata is separately verified.
        with reader.open_reader(workroot, role, pack, sha) as (ss, rows, hot, cutoff):
            n = closed = tail = 0
            digest=hashlib.sha256()
            def verified():
                nonlocal n,closed,tail
                for a,b in zip_longest(rows,reader.hot_rows(base,role)):
                    if a != b:
                        raise ValueError("pre-rotation native mismatch")
                    n += 1
                    closed += int(a[2] < cutoff)
                    tail += int(a[2] >= cutoff)
                    digest.update(module.canon(a))
                    yield a
            if role == "depth":
                book_before = depth.replay(verified())
            else:
                for _ in verified(): pass
            sessions = len(ss)
        qclosed = "SELECT "+cols+" FROM "+table+" WHERE received_us<? ORDER BY session,seq"
        same(base.execute(qclosed,(cutoff,)), cold_rows(pack,role,sha), "closed coverage mismatch")
        with closing(sqlite3.connect(work)) as db:
            db.execute("PRAGMA foreign_keys=ON")
            with db:
                deleted=db.execute("DELETE FROM "+table+" WHERE received_us<?",(cutoff,)).rowcount
                if deleted != closed:
                    raise ValueError("delete count mismatch")
            db.execute("VACUUM")
            check(db)
            other_tables(base,db,table)
            same(reader.hot_rows(base,role,cutoff),reader.hot_rows(db,role),"physical tail mismatch")
        after=work.stat().st_size
        with reader.open_reader(workroot,role,pack,sha) as (ss2,rows,hot,limit):
            if ss2 != ss or limit != cutoff:
                raise ValueError("session metadata changed")
            def merged():
                for a,b in zip_longest(rows,reader.hot_rows(base,role)):
                    if a != b:
                        raise ValueError("rotated stream mismatch")
                    yield a
            if role=="depth":
                book_after=depth.replay(merged())
                if book_after != book_before:
                    raise ValueError("depth book mismatch")
            else:
                for _ in merged(): pass
        # True physical rehydration from cold pack, not a backup replacement.
        with closing(sqlite3.connect(work)) as db:
            db.execute("PRAGMA foreign_keys=ON")
            with db:
                db.executemany("INSERT INTO "+table+" ("+cols+") VALUES ("+
                               ",".join("?" for _ in cols.split(","))+")",cold_rows(pack,role,sha))
            check(db)
            other_tables(base,db,table)
            same(reader.hot_rows(base,role),reader.hot_rows(db,role),"rehydrated native mismatch")
    # Independent byte-exact rollback using preserved verified backup.
    if reader.sha_file(original) != backup_sha:
        raise ValueError("backup changed")
    rollback = work.with_name(work.name+".rollback")
    shutil.copyfile(original,rollback)
    os.chmod(rollback,0o600)
    os.replace(rollback,work)
    if reader.sha_file(work) != backup_sha:
        raise ValueError("rollback SHA mismatch")
    with reader.ro(work) as db: check(db)
    return {"role":role,"rows":n,"deleted_copy":closed,"tail":tail,"sessions":sessions,
            "stream_sha256":digest.hexdigest(),"backup_sha256":backup_sha,"before_bytes":before,
            "rotated_bytes":after,"physical_restore_exact":True,"rollback_exact":True,
            "nonrotated_tables_exact":True,"depth_book_exact":role=="depth",
            "seconds":round(time.monotonic()-start,3)}

def rehearse(root, spot_pack, spot_sha, depth_pack, depth_sha):
    root=root.resolve(strict=True)
    private=root/"private"
    # Allow temporary copies only in a new private workspace; no real DB deletion.
    size=sum((root/reader.spec(r)[1]).stat().st_size for r in reader.ROLES)
    if shutil.disk_usage(private).free < FLOOR + 4*size:
        raise ValueError("insufficient free disk for rehearsal")
    with tempfile.TemporaryDirectory(prefix="ctrader-rotation-099-",dir=private) as temp:
        sandbox=Path(temp)
        result=[]
        for role in reader.ROLES:
            pack,sha=(depth_pack,depth_sha) if role=="depth" else (spot_pack,spot_sha)
            result.append(copy_only_role(root,sandbox,role,pack,sha))
            # Each successful role now has a verified original and rollback copy;
            # keep only during rehearsal. No live file is ever replaced.
        pack_bytes=spot_pack.stat().st_size+depth_pack.stat().st_size
        before=sum(x["before_bytes"] for x in result)
        rotated=sum(x["rotated_bytes"] for x in result)
        return {"version":VERSION,"roles":result,"before_bytes":before,
                "rotated_bytes":rotated,"pack_bytes":pack_bytes,
                "combined_candidate_bytes":rotated+pack_bytes,
                "candidate_saved_bytes":before-rotated-pack_bytes,
                "live_rotation":False,"sandbox_removed_on_exit":True}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--spot-pack",type=Path,required=True)
    p.add_argument("--spot-sha256",required=True)
    p.add_argument("--depth-pack",type=Path,required=True)
    p.add_argument("--depth-sha256",required=True)
    a=p.parse_args()
    os.umask(0o077)
    print(json.dumps(rehearse(a.root,a.spot_pack,a.spot_sha256,a.depth_pack,a.depth_sha256),sort_keys=True),flush=True)

if __name__=="__main__":
    main()
