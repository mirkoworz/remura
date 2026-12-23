"""R2-NEW.158 synthetic-only isolated SQLite store.
No cloud endpoint, no producer/consumer mutation. Return receipt only after FULL commit.
"""
import os,sqlite3,stat,shutil,zlib
from pathlib import Path
from contextlib import closing
from codec_transport_158 import verify,wire_sha,old
TAG='R2-NEW.158/codec1/SYNTHETIC_ONLY'
TEST_ROOT=Path('/srv/remura2/private/tv-qa-158')
CAP=64*1024**2
FLOOR=12*1024**3
SQL="""CREATE TABLE metadata(tag TEXT PRIMARY KEY CHECK(tag='R2-NEW.158/codec1/SYNTHETIC_ONLY'));
CREATE TABLE packets(raw_sha TEXT PRIMARY KEY,event_id TEXT NOT NULL,symbol TEXT NOT NULL,close_ms INTEGER NOT NULL,
 received_us INTEGER NOT NULL,schema_name TEXT NOT NULL,config_sha TEXT,footprint_status TEXT NOT NULL,
 sent_rows INTEGER NOT NULL,missing_rows INTEGER,encoding TEXT NOT NULL,row_sha TEXT,row_bytes INTEGER NOT NULL,
 science_claim INTEGER,identity_conflict INTEGER NOT NULL,raw_bytes INTEGER NOT NULL,compressed BLOB NOT NULL);
CREATE INDEX events ON packets(event_id);"""
class IsolatedArchive:
    """Exclusive fresh test DB or exact existing stage tag. No APIs for changing production."""
    def __init__(self,path,cap=CAP,floor=FLOOR):
        self.path=Path(path);self.cap=cap;self.floor=floor
        if type(cap) is not int or cap<2*old.RESERVE or type(floor) is not int or floor<0:raise ValueError('settings')
        if self.path.is_symlink() or not self.path.parent.is_dir() or not self.path.resolve().is_relative_to(TEST_ROOT.resolve()):raise PermissionError('test path')
        if self.path.exists():
            with closing(sqlite3.connect(self.path.resolve().as_uri()+'?mode=ro',uri=True)) as c:
                c.execute('PRAGMA query_only=ON')
                tables={r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
                if tables!={'metadata','packets'} or c.execute('SELECT * FROM metadata').description[0][0]!='tag' or c.execute('SELECT tag FROM metadata').fetchall()!=[(TAG,)]:raise ValueError('not isolated synthetic codec archive')
        fd=os.open(self.path,os.O_CREAT|os.O_NOFOLLOW|os.O_RDWR,0o600)
        try:
            s=os.fstat(fd)
            if not stat.S_ISREG(s.st_mode) or s.st_nlink!=1 or s.st_uid!=os.geteuid() or stat.S_IMODE(s.st_mode)!=0o600:raise PermissionError('mode')
        finally:os.close(fd)
        with closing(self.connect()) as c,c:
            tables={r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
            if not tables:c.executescript(SQL);c.execute('INSERT INTO metadata VALUES(?)',(TAG,))
            elif tables!={'metadata','packets'} or c.execute('SELECT * FROM metadata').description[0][0]!='tag' or c.execute('SELECT tag FROM metadata').fetchall()!=[(TAG,)]:raise ValueError('not isolated synthetic codec archive')
    def connect(self):
        c=sqlite3.connect(self.path,timeout=.75);c.execute('PRAGMA synchronous=FULL');c.execute('PRAGMA journal_mode=DELETE');return c
    def accept_many(self,packets):
        if not isinstance(packets,list) or not 1<=len(packets)<=8:raise ValueError('batch')
        prepared=[]
        for raw,digest,received in packets:
            if type(received) is not int or not 0<received<2**63:raise ValueError('receipt')
            m=verify(raw,digest);prepared.append((raw,m,received,zlib.compress(raw,6)))
        result=[]
        with closing(self.connect()) as c,c:
            c.execute('BEGIN IMMEDIATE')
            page=c.execute('PRAGMA page_size').fetchone()[0];reserve=0
            for raw,v,received,packed in prepared:
                m=v.meta;prior=c.execute('SELECT compressed,raw_bytes FROM packets WHERE raw_sha=?',(v.raw_sha,)).fetchone()
                if prior:
                    if old.restore(prior[0],prior[1],v.raw_sha)!=raw:raise old.Reject(409,'digest_conflict')
                    result.append((v.raw_sha,'duplicate'));continue
                reserve+=2*len(packed)+8*page
                if c.execute('PRAGMA page_count').fetchone()[0]*page+old.RESERVE+reserve>self.cap or shutil.disk_usage(self.path.parent).free<self.floor+old.RESERVE+reserve:raise old.Reject(507,'storage_review')
                conflict=c.execute('SELECT 1 FROM packets WHERE event_id=? LIMIT 1',(m.event,)).fetchone() is not None
                if conflict:c.execute('UPDATE packets SET identity_conflict=1 WHERE event_id=?',(m.event,))
                c.execute('INSERT INTO packets VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(v.raw_sha,m.event,m.symbol,m.close_ms,received,m.schema,m.config_sha,m.footprint_status,v.sent_rows,m.missing_rows,v.encoding,v.row_sha,v.row_bytes,m.science_claim,int(conflict),len(raw),packed))
                if c.execute('PRAGMA page_count').fetchone()[0]*page>self.cap:raise old.Reject(507,'storage_review')
                result.append((v.raw_sha,'archived_conflict' if conflict else 'archived'))
        # No network ACK: caller receives only after commit succeeds.
        return result
    def restore(self,digest):
        with closing(self.connect()) as c:
            r=c.execute('SELECT compressed,raw_bytes,row_sha FROM packets WHERE raw_sha=?',(digest,)).fetchone()
        if r is None:raise KeyError(digest)
        raw=old.restore(r[0],r[1],digest);v=verify(raw,digest)
        if v.row_sha!=r[2]:raise ValueError('row integrity')
        return raw,v
