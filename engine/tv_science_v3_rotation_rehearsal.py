"""R2-NEW.088: isolated experimental hot/cold ledger. NOT production collector."""
from contextlib import closing, contextmanager
from datetime import date,datetime,timezone
import hashlib
from pathlib import Path
import sqlite3
import tempfile
import zlib
from collectors import tradingview_science_v3 as v
from engine import tv_science_v3_partitions as p

VERSION="R2-NEW.088"
LEDGER_SQL=v.SQL.replace("compressed BLOB NOT NULL","compressed BLOB, cold_partition TEXT, CHECK ((compressed IS NULL) != (cold_partition IS NULL))")
SELECT=p.SELECT

@contextmanager
def sandbox(parent=None):
    """Creates a disposable ledger, never accepts a production database path."""
    with tempfile.TemporaryDirectory(prefix="tv-rotation-rehearsal-",dir=parent) as tmp:
        yield Ledger(Path(tmp))

class Ledger:
    # Matches sync_once contract for isolated fake transport tests only.
    synthetic=False
    def __init__(self,root):
        self.root=Path(root)
        self.path=self.root/"rehearsal-ledger.sqlite"
        self.path.touch(mode=0o600,exist_ok=False)
        self.parts=self.root/"parts"
        self.cap=256*1024**2
        with closing(self.connect()) as c,c:
            c.executescript(LEDGER_SQL)
            c.execute("INSERT INTO metadata VALUES(1,?,1)",(VERSION,))
    def connect(self):
        c=sqlite3.connect(self.path,timeout=.75)
        c.execute("PRAGMA synchronous=FULL")
        c.execute("PRAGMA journal_mode=DELETE")
        return c
    def stored_raw(self,row):
        digest,packed,size,folder=row
        if folder is not None:
            if packed is not None or not folder or Path(folder).name!=folder:
                raise ValueError("cold reference invalid")
            with closing(p.opened(self.parts/folder/"packets.sqlite")) as c:
                stored=c.execute("SELECT compressed,raw_bytes FROM packets WHERE sha256=?",(digest,)).fetchone()
            if stored is None or stored[1]!=size:
                raise ValueError("cold payload missing")
            packed=stored[0]
        return v.restore(packed,size,digest)
    def get(self,digest):
        with closing(self.connect()) as c:
            row=c.execute("SELECT sha256,compressed,raw_bytes,cold_partition FROM packets WHERE sha256=?",(digest,)).fetchone()
            if row is None:raise KeyError(digest)
            return self.stored_raw(row)
    def accept_many(self,packets):
        if not 1<=len(packets)<=8:raise ValueError("batch")
        prepared=[]
        for raw,receipt in packets:
            m=v.validate(raw)
            if type(receipt) is not int or receipt<=0:raise ValueError("receipt")
            prepared.append((m,raw,receipt,hashlib.sha256(raw).hexdigest(),zlib.compress(raw,6)))
        result=[]
        with closing(self.connect()) as c,c:
            c.execute("BEGIN IMMEDIATE")
            for m,raw,receipt,digest,packed in prepared:
                prior=c.execute("SELECT sha256,compressed,raw_bytes,cold_partition FROM packets WHERE sha256=?",(digest,)).fetchone()
                if prior:
                    if self.stored_raw(prior)!=raw:raise ValueError("digest collision")
                    result.append("duplicate")
                    continue
                conflict=c.execute("SELECT 1 FROM packets WHERE event_id=? LIMIT 1",(m.event,)).fetchone() is not None
                if conflict:c.execute("UPDATE packets SET identity_conflict=1 WHERE event_id=?",(m.event,))
                c.execute("INSERT INTO packets VALUES("+",".join("?"*15)+")",
                          (digest,m.event,m.symbol,m.close_ms,m.sent_ms,receipt,m.schema,m.config_sha,m.footprint_status,
                           m.missing_rows,m.science_claim,int(conflict),len(raw),packed,None))
                result.append("archived_conflict" if conflict else "archived")
        return result
    def rotate(self,day,*,today=None,before_switch=None,inside_switch=None):
        """Publish verified cold copy before atomic ledger pointer switch. No live code path."""
        lo,hi=p.bounds(day)
        if date.fromisoformat(day)>=(today or datetime.now(timezone.utc).date()):
            raise ValueError("closed UTC days only")
        with tempfile.TemporaryDirectory(prefix="snapshot-",dir=self.root) as tmp:
            snapshot=Path(tmp)/"source.sqlite"
            a=v.Archive(snapshot,synthetic=False,floor=0)
            with closing(self.connect()) as source,closing(a.connect()) as dst:
                source.execute("BEGIN")
                cur=source.execute(SELECT+" WHERE received_us>=? AND received_us<? AND compressed IS NOT NULL ORDER BY sha256",(lo,hi))
                with dst:
                    while batch:=cur.fetchmany(128):
                        dst.executemany("INSERT INTO packets VALUES("+",".join("?"*14)+")",batch)
                source.rollback()
            copy=p.export_day(snapshot,self.parts,day,today=today,floor=0)
            if not copy["rows"]:return 0
            folder=Path(copy["partition"])
            p.verify_partition(folder)
            if before_switch:before_switch()
            changed=0
            with closing(self.connect()) as c,closing(p.opened(folder/"packets.sqlite")) as cold,c:
                c.execute("BEGIN IMMEDIATE")
                for row in cold.execute(SELECT):
                    current=c.execute("SELECT "+",".join((*p.COLUMNS,"cold_partition"))+" FROM packets WHERE sha256=?",(row[0],)).fetchone()
                    if current is None:raise ValueError("ledger row missing")
                    if current[14] is not None:
                        if self.stored_raw((current[0],current[13],current[12],current[14]))!=v.restore(row[13],row[12],row[0]):
                            raise ValueError("existing cold mismatch")
                        continue
                    if current[:11]+current[12:14]!=row[:11]+row[12:14]:
                        raise ValueError("snapshot mismatch")
                    c.execute("UPDATE packets SET compressed=NULL,cold_partition=? WHERE sha256=?",(folder.name,row[0]))
                    changed+=1
                if inside_switch:inside_switch()
            return changed
    def stats(self):
        with closing(self.connect()) as c:
            return dict(zip(("total","hot","cold","conflicts"),c.execute(
                "SELECT count(*),coalesce(sum(compressed IS NOT NULL),0),coalesce(sum(cold_partition IS NOT NULL),0),coalesce(sum(identity_conflict),0) FROM packets").fetchone()))
    def compact(self):
        with closing(self.connect()) as c:
            before=self.path.stat().st_size
            c.execute("VACUUM")
            if c.execute("PRAGMA integrity_check").fetchall()!=[("ok",)]:raise ValueError("ledger integrity")
            return before,self.path.stat().st_size
