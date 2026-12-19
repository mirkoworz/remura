"""R2-NEW.090: compact hot/cold ledger integration, isolated rehearsal only."""
from contextlib import closing,contextmanager
from datetime import date,datetime,timezone
import hashlib
import json
from pathlib import Path
import tempfile
import zlib

from collectors import tradingview_science_v3 as v
from engine import tv_science_v3_partitions as p
from engine import tv_science_v3_compact_pack as k
from engine import tv_science_v3_rotation_rehearsal as r

VERSION="R2-NEW.090"
FULL_SELECT="SELECT "+",".join((*p.COLUMNS,"cold_partition"))+" FROM packets"

@contextmanager
def sandbox(parent=None):
    with tempfile.TemporaryDirectory(prefix="tv-compact-rehearsal-",dir=parent) as tmp:
        yield CompactLedger(Path(tmp))

def iter_pack(folder):
    """Streaming replay after full verification; also verifies each decompressed block."""
    info=k.verify(folder)
    folder=Path(folder)
    h=hashlib.sha256();n=0
    with closing(p.opened(folder/"index.sqlite")) as c,(folder/"blocks.bin").open("rb") as stream:
        for fields in c.execute("SELECT offset,packed,plain,sha,records FROM blocks ORDER BY id"):
            block=k.unpack(stream,fields)
            pos=0
            for _ in range(fields[4]):
                m,raw,pos=k.record(block,pos)
                h.update(k.canonical(m));n+=1
                yield m,raw
            if pos!=len(block):raise ValueError("pack coverage")
    if n!=info["rows"] or h.hexdigest()!=info["metadata_sha256"]:
        raise ValueError("pack changed during replay")

def same_immutable(a,b):
    # Global identity_conflict may be updated after packing.
    return a[:11]+a[12:13]==b[:11]+b[12:13]

class CompactLedger(r.Ledger):
    def __init__(self,root):
        super().__init__(root)
        self.parts=self.root/"packs"
        self.parts.mkdir(mode=0o700)
    def stored_raw(self,row):
        digest,packed,size,folder=row
        if folder is None:return v.restore(packed,size,digest)
        if packed is not None or not folder or Path(folder).name!=folder:
            raise ValueError("cold reference invalid")
        m,raw=k.get(self.parts/folder,digest)
        if m[12]!=size:raise ValueError("cold size mismatch")
        return raw
    def rotate(self,day,*,today=None,before_switch=None,inside_switch=None):
        lo,hi=p.bounds(day)
        if date.fromisoformat(day)>=(today or datetime.now(timezone.utc).date()):
            raise ValueError("closed UTC days only")
        with tempfile.TemporaryDirectory(prefix="snapshot-",dir=self.root) as tmp:
            snapshot=Path(tmp)/"source.sqlite"
            a=v.Archive(snapshot,synthetic=False,floor=0)
            n=0
            with closing(self.connect()) as src,closing(a.connect()) as dst:
                src.execute("BEGIN")
                cur=src.execute(p.SELECT+" WHERE received_us>=? AND received_us<? AND compressed IS NOT NULL ORDER BY sha256",(lo,hi))
                with dst:
                    while batch:=cur.fetchmany(128):
                        dst.executemany("INSERT INTO packets VALUES("+",".join("?"*14)+")",batch)
                        n+=len(batch)
                src.rollback()
            if not n:return 0
            stage=Path(tmp)/"pack"
            with closing(p.opened(snapshot)) as c:
                result=k.build(c.execute(p.SELECT+" ORDER BY sha256"),stage,day)
            if result["rows"]!=n:raise ValueError("snapshot count")
            folder=self.parts/(day+"-"+result["metadata_sha256"])
            if folder.exists():
                existing=k.verify(folder)
                if existing["metadata_sha256"]!=result["metadata_sha256"] or existing["rows"]!=n:
                    raise ValueError("pack name collision")
            else:
                stage.rename(folder)
                p.sync_dir(self.parts)
            if before_switch:before_switch()
            changed=0
            with closing(self.connect()) as c,c:
                c.execute("BEGIN IMMEDIATE")
                for m,raw in iter_pack(folder):
                    current=c.execute(FULL_SELECT+" WHERE sha256=?",(m[0],)).fetchone()
                    if current is None or not same_immutable(current,m):
                        raise ValueError("snapshot metadata mismatch")
                    if self.stored_raw((current[0],current[13],current[12],current[14]))!=raw:
                        raise ValueError("snapshot payload mismatch")
                    if current[14] is None:
                        c.execute("UPDATE packets SET compressed=NULL,cold_partition=? WHERE sha256=?",(folder.name,m[0]))
                        changed+=1
                if inside_switch:inside_switch()
            return changed
    def restore_all(self):
        """Rehydrate a standalone legacy-shape DB in sandbox. Publish only after full audit."""
        target=self.root/"restored.sqlite"
        if target.exists():raise FileExistsError(target)
        with tempfile.TemporaryDirectory(prefix="restore-",dir=self.root) as tmp:
            path=Path(tmp)/"candidate.sqlite"
            dst=v.Archive(path,synthetic=True,floor=0)
            with closing(self.connect()) as c,closing(dst.connect()) as d:
                c.execute("BEGIN")
                expected=c.execute("SELECT count(*) FROM packets").fetchone()[0]
                with d:
                    for row in c.execute(FULL_SELECT+" WHERE cold_partition IS NULL"):
                        b=self.stored_raw((row[0],row[13],row[12],None))
                        if k.meta(b,row[5],row[11])!=row[:13]:raise ValueError("hot metadata mismatch")
                        d.execute("INSERT INTO packets VALUES("+",".join("?"*14)+")",row[:14])
                    folders=[x[0] for x in c.execute("SELECT DISTINCT cold_partition FROM packets WHERE cold_partition IS NOT NULL")]
                    for folder in folders:
                        if not folder or Path(folder).name!=folder:raise ValueError("bad cold ref")
                        for m,b in iter_pack(self.parts/folder):
                            row=c.execute(FULL_SELECT+" WHERE sha256=? AND cold_partition=?",(m[0],folder)).fetchone()
                            if row is None:continue
                            if not same_immutable(row,m):raise ValueError("cold metadata mismatch")
                            d.execute("INSERT INTO packets VALUES("+",".join("?"*14)+")",(*row[:13],zlib.compress(b,6)))
                if d.execute("SELECT count(*) FROM packets").fetchone()[0]!=expected:
                    raise ValueError("restore count mismatch")
                if d.execute("PRAGMA integrity_check").fetchall()!=[("ok",)]:raise ValueError("restore integrity")
                # Full restored metadata and payload SHA verification in bounded row iteration.
                result=p.digest_rows(d.execute(p.SELECT+" ORDER BY sha256"),verify=True)
                if result["rows"]!=expected:raise ValueError("restore audit")
                c.rollback()
            path.rename(target);p.sync_dir(target.parent)
            return target
