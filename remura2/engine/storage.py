"""REMURA 2.0 rebuild 001: SQLite storage and fixed UTC-day quota ledger."""
import sqlite3
import json
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS observations (
 source TEXT NOT NULL, instrument TEXT NOT NULL, series TEXT NOT NULL,
 event_at TEXT NOT NULL, available_at TEXT NOT NULL, received_at TEXT NOT NULL,
 revision INTEGER NOT NULL CHECK(revision>=0), payload TEXT NOT NULL,
 synthetic INTEGER NOT NULL CHECK(synthetic IN (0,1)),
 PRIMARY KEY(source,instrument,series,event_at,revision,synthetic)
);
CREATE INDEX IF NOT EXISTS obs_available ON observations(synthetic,source,series,available_at);
CREATE TABLE IF NOT EXISTS budgets (
 provider TEXT NOT NULL, day TEXT NOT NULL, cap INTEGER NOT NULL CHECK(cap>=0),
 used INTEGER NOT NULL DEFAULT 0 CHECK(used>=0 AND used<=cap),
 PRIMARY KEY(provider,day)
);
CREATE TABLE IF NOT EXISTS reservations (
 provider TEXT NOT NULL, day TEXT NOT NULL, request_id TEXT NOT NULL,
 units INTEGER NOT NULL CHECK(units>0), PRIMARY KEY(provider,day,request_id),
 FOREIGN KEY(provider,day) REFERENCES budgets(provider,day)
);
PRAGMA user_version=1;
"""

def stamp(s):
    d = datetime.fromisoformat(s.replace("Z","+00:00"))
    if d.tzinfo is None: raise ValueError("timezone required")
    return d.astimezone(timezone.utc).isoformat(timespec="microseconds")

class Store:
    def __init__(self, path):
        self.path = Path(path)
    @contextmanager
    def connect(self):
        c = sqlite3.connect(self.path,timeout=10)
        try:
            c.execute("PRAGMA foreign_keys=ON")
            c.execute("PRAGMA busy_timeout=10000")
            yield c
            c.commit()
        except BaseException:
            c.rollback()
            raise
        finally:
            c.close()
    def init(self):
        self.path.parent.mkdir(parents=True,exist_ok=True)
        with self.connect() as c:
            v=c.execute("PRAGMA user_version").fetchone()[0]
            if v not in (0,1): raise RuntimeError("unsupported schema")
            c.execute("PRAGMA journal_mode=WAL")
            c.executescript(SCHEMA)
    def observe(self,source,instrument,series,event_at,available_at,received_at,payload,*,revision=0,synthetic=True):
        e,a,r=map(stamp,(event_at,available_at,received_at))
        if a<e or r<a: raise ValueError("invalid chronology")
        if not all(isinstance(x,str) and x.strip() for x in (source,instrument,series)): raise ValueError("invalid identity")
        if type(synthetic) is not bool: raise ValueError("synthetic must be bool")
        p=json.dumps(payload,sort_keys=True,separators=(",",":"),allow_nan=False)
        key=(source,instrument,series,e,revision,int(synthetic))
        with self.connect() as c:
            c.execute("BEGIN IMMEDIATE")
            old=c.execute("SELECT available_at,payload FROM observations WHERE source=? AND instrument=? AND series=? AND event_at=? AND revision=? AND synthetic=?",key).fetchone()
            if old:
                if old!=(a,p): raise ValueError("conflicting revision")
                return False
            c.execute("INSERT INTO observations VALUES (?,?,?,?,?,?,?,?,?)",(source,instrument,series,e,a,r,revision,p,int(synthetic)))
            return True
    def as_of(self,source,series,cutoff,*,synthetic=True):
        t=stamp(cutoff)
        with self.connect() as c:
            return c.execute("""SELECT instrument,event_at,available_at,revision,payload FROM observations
              WHERE source=? AND series=? AND synthetic=? AND available_at<=? AND received_at<=?
              ORDER BY event_at,revision""",(source,series,int(synthetic),t,t)).fetchall()
    def reserve(self,provider,request_id,units,cap,*,now=None):
        """Reserve before external call. No automatic refund after ambiguous failures.
        Return 'granted', 'duplicate' (do not send again), or 'denied'."""
        if not provider or not request_id or type(units) is not int or units<=0 or type(cap) is not int or cap<0: raise ValueError("invalid budget")
        day=stamp(now or datetime.now(timezone.utc).isoformat())[:10]
        with self.connect() as c:
            c.execute("BEGIN IMMEDIATE")
            c.execute("INSERT OR IGNORE INTO budgets(provider,day,cap) VALUES (?,?,?)",(provider,day,cap))
            stored,used=c.execute("SELECT cap,used FROM budgets WHERE provider=? AND day=?",(provider,day)).fetchone()
            if stored!=cap: raise ValueError("cap differs from active daily budget")
            old=c.execute("SELECT units FROM reservations WHERE provider=? AND day=? AND request_id=?",(provider,day,request_id)).fetchone()
            if old:
                if old[0]!=units: raise ValueError("request cost mismatch")
                return "duplicate"
            if used+units>cap: return "denied"
            c.execute("UPDATE budgets SET used=used+? WHERE provider=? AND day=?",(units,provider,day))
            c.execute("INSERT INTO reservations VALUES (?,?,?,?)",(provider,day,request_id,units))
            return "granted"
    def backup(self,destination):
        dest=Path(destination)
        if dest.exists(): raise FileExistsError(dest)
        dest.parent.mkdir(parents=True,exist_ok=True)
        with self.connect() as c:
            out=sqlite3.connect(dest)
            try:
                c.backup(out)
                if out.execute("PRAGMA integrity_check").fetchone()[0]!="ok": raise RuntimeError("backup integrity")
            finally: out.close()
