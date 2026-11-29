"""REMURA V40.7 | 29/11/2026 CET | synthetic local ledger, never live admission."""
import datetime as dt
import sqlite3
import re
from contextlib import contextmanager

TARGET = 'remura-contributors-staging'
BUNDLE = 'dcdad60606fcfd881dec9746666f7013eec1a12c'
CAPS = {'http': 3, 'd1_reads': 4000000, 'graphql': 48, 'quote_get': 12}

class Stop(Exception): pass

def require(ok):
    if not ok: raise Stop('STOP_SIMULATION')

class Ledger:
    def __init__(self, path):
        self.db = sqlite3.connect(path, timeout=5, isolation_level=None)
        self.db.execute('PRAGMA synchronous=FULL')
        self.db.executescript('''CREATE TABLE IF NOT EXISTS ops(id TEXT PRIMARY KEY, target TEXT NOT NULL UNIQUE, bundle TEXT NOT NULL, active TEXT NOT NULL, state TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS budget(day TEXT NOT NULL, metric TEXT NOT NULL, used INTEGER NOT NULL, reserved INTEGER NOT NULL, PRIMARY KEY(day,metric));
        CREATE TABLE IF NOT EXISTS reservation(id TEXT PRIMARY KEY, day TEXT NOT NULL, http INTEGER NOT NULL, d1_reads INTEGER NOT NULL);''')
    def close(self): self.db.close()
    @contextmanager
    def tx(self):
        self.db.execute('BEGIN IMMEDIATE')
        try:
            yield
            self.db.execute('COMMIT')
        except BaseException:
            self.db.execute('ROLLBACK')
            raise
    def prepare(self, key, active, *, mode, target=TARGET, bundle=BUNDLE):
        require(mode == 'SYNTHETIC_ONLY' and target == TARGET and bundle == BUNDLE)
        require(isinstance(key,str) and re.fullmatch('[a-f0-9]{64}',key))
        require(isinstance(active,str) and re.fullmatch('68f880ac-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}',active))
        try:
            with self.tx(): self.db.execute('INSERT INTO ops VALUES(?,?,?,?,?)',(key,target,bundle,active,'PREPARED'))
        except sqlite3.IntegrityError: raise Stop('DUPLICATE_TARGET') from None
    def transition(self, key, state):
        prev = {'ATTEMPTED':'PREPARED','UNKNOWN':'ATTEMPTED','FAILED':'ATTEMPTED','VERIFIED':'ATTEMPTED'}.get(state)
        require(prev is not None)
        with self.tx():
            row = self.db.execute('UPDATE ops SET state=? WHERE id=? AND state=?',(state,key,prev))
            require(row.rowcount == 1)
    def state(self,key):
        row=self.db.execute('SELECT state FROM ops WHERE id=?',(key,)).fetchone()
        return row[0] if row else None
    def reserve_monitor(self, key, *, day, sampled_at, now, usage, d1_bound, mode):
        require(mode=='SYNTHETIC_ONLY' and isinstance(key,str) and re.fullmatch('[a-f0-9]{64}',key))
        require(isinstance(now,dt.datetime) and now.tzinfo is not None and isinstance(sampled_at,dt.datetime) and sampled_at.tzinfo is not None)
        now=now.astimezone(dt.timezone.utc); sampled_at=sampled_at.astimezone(dt.timezone.utc)
        require(day==now.date().isoformat()==sampled_at.date().isoformat() and 0<=(now-sampled_at).total_seconds()<=1800)
        require(isinstance(usage,dict) and set(usage)==set(CAPS) and all(type(v) is int and 0<=v<=CAPS[k] for k,v in usage.items()))
        require(type(d1_bound) is int and 0<d1_bound<4000000)
        demands={'http':3,'d1_reads':d1_bound,'graphql':0,'quote_get':0}
        try:
            with self.tx():
                self.db.execute('INSERT INTO reservation VALUES(?,?,?,?)',(key,day,3,d1_bound))
                for k,cap in CAPS.items():
                    row=self.db.execute('SELECT used,reserved FROM budget WHERE day=? AND metric=?',(day,k)).fetchone()
                    observed,reserved=row or (0,0)
                    require(usage[k]>=observed)
                    total=usage[k]+reserved+demands[k]
                    require(total<cap if k=='d1_reads' else total<=cap)
                    self.db.execute('INSERT INTO budget VALUES(?,?,?,?) ON CONFLICT(day,metric) DO UPDATE SET used=excluded.used,reserved=excluded.reserved',(day,k,usage[k],reserved+demands[k]))
        except sqlite3.IntegrityError: raise Stop('DUPLICATE_RESERVATION') from None
        return {'simulation_reserved':3,'real_reserved':0,'live_authorized':False}
