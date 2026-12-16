"""Private depth event journal and deterministic offline replay."""
import json,os,sqlite3,time,uuid,shutil
from pathlib import Path
from contextlib import contextmanager
from collectors.ctrader_depth import Book,decode
SCHEMA="""CREATE TABLE IF NOT EXISTS sessions(
 id TEXT PRIMARY KEY, source TEXT NOT NULL, instrument TEXT NOT NULL,
 started_us INTEGER NOT NULL, ended_us INTEGER, state TEXT NOT NULL,
 events INTEGER NOT NULL DEFAULT 0, last_received_us INTEGER,
 synthetic INTEGER NOT NULL CHECK(synthetic IN (0,1))
);
CREATE TABLE IF NOT EXISTS events(
 session TEXT NOT NULL REFERENCES sessions(id), seq INTEGER NOT NULL,
 received_us INTEGER NOT NULL, changes TEXT NOT NULL,
 PRIMARY KEY(session,seq)
) WITHOUT ROWID;"""
CAP=1024**3
FLOOR=12*1024**3
MAX_BATCH=128
def now_us():return time.time_ns()//1000
class Journal:
    def __init__(self,path,*,cap=CAP,floor=FLOOR):
        self.path=Path(path);self.cap=cap;self.floor=floor
    @contextmanager
    def connect(self,readonly=False):
        if readonly:c=sqlite3.connect(self.path.resolve().as_uri()+"?mode=ro",uri=True,timeout=2)
        else:
            c=sqlite3.connect(self.path,timeout=2)
        try:
            c.execute("PRAGMA foreign_keys=ON")
            yield c
            if not readonly:c.commit()
        except BaseException:
            c.rollback();raise
        finally:c.close()
    def guard(self):
        size=sum(p.stat().st_size for p in (self.path,Path(str(self.path)+"-wal"),Path(str(self.path)+"-shm")) if p.exists())
        if size>=self.cap or shutil.disk_usage(self.path.parent).free<self.floor:raise RuntimeError("depth_storage_limit")
    def init(self):
        self.guard()
        if not self.path.exists():
            fd=os.open(self.path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600);os.close(fd)
        if self.path.is_symlink() or self.path.stat().st_mode&0o077:raise PermissionError("private depth journal required")
        with self.connect() as c:
            c.execute("PRAGMA journal_mode=WAL")
            c.executescript(SCHEMA)
    def start(self,*,synthetic=False,started_us=None):
        if type(synthetic) is not bool:raise ValueError("synthetic flag")
        started_us=now_us() if started_us is None else started_us
        if type(started_us) is not int or started_us<=0:raise ValueError("start chronology")
        self.guard();ident=uuid.uuid4().hex
        with self.connect() as c:
            c.execute("INSERT INTO sessions(id,source,instrument,started_us,state,synthetic) VALUES (?,?,?,?,?,?)",(ident,"ctrader_fp_depth","EURUSD",started_us,"recording",int(synthetic)))
        return ident
    def append(self,ident,batch):
        if not batch:return
        if len(batch)>MAX_BATCH:raise ValueError("batch bound")
        self.guard()
        with self.connect() as c:
            c.execute("BEGIN IMMEDIATE")
            row=c.execute("SELECT events,started_us,last_received_us,state FROM sessions WHERE id=?",(ident,)).fetchone()
            if not row or row[3]!="recording":raise ValueError("session not recording")
            n,start,last,_=row;last=start if last is None else last
            records=[]
            for seq,received,up,gone in batch:
                if type(seq) is not int or seq!=n+1 or type(received) is not int or received<last:raise ValueError("sequence/receipt chronology")
                # Canonical representation of validated changes; uint64 kept as strings.
                changes={"up":[[str(q.id),q.side,q.price_1e5,str(q.size_1e2)] for q in up],"gone":[str(i) for i in gone]}
                encoded=json.dumps(changes,separators=(",",":"),allow_nan=False)
                if len(encoded)>1024*1024:raise ValueError("event size")
                records.append((ident,seq,received,encoded));n=seq;last=received
            c.executemany("INSERT INTO events VALUES (?,?,?,?)",records)
            c.execute("UPDATE sessions SET events=?,last_received_us=? WHERE id=?",(n,last,ident))
    def end(self,ident,state,ended_us=None):
        if state not in ("complete","interrupted","invalid","storage_limit"):raise ValueError("end state")
        ended_us=now_us() if ended_us is None else ended_us
        with self.connect() as c:
            n=c.execute("UPDATE sessions SET state=?,ended_us=? WHERE id=? AND state='recording' AND started_us<=? AND COALESCE(last_received_us,started_us)<=?",(state,ended_us,ident,ended_us,ended_us)).rowcount
            if n!=1:raise ValueError("invalid end transition")
    def replay(self,ident,cutoff_us=None,*,allow_synthetic=False):
        with self.connect(readonly=True) as c:
            c.execute("BEGIN")
            s=c.execute("SELECT started_us,ended_us,state,events,synthetic,last_received_us FROM sessions WHERE id=?",(ident,)).fetchone()
            if not s:raise ValueError("unknown session")
            if s[4] and not allow_synthetic:raise ValueError("synthetic session")
            cutoff=now_us() if cutoff_us is None else cutoff_us
            if type(cutoff) is not int or cutoff<s[0]:raise ValueError("cutoff")
            b=Book(1,2)
            for seq,received,text in c.execute("SELECT seq,received_us,changes FROM events WHERE session=? AND received_us<=? ORDER BY seq",(ident,cutoff)):
                x=json.loads(text)
                m={"payloadType":2155,"payload":{"ctidTraderAccountId":1,"symbolId":2,"newQuotes":[{"id":i,side:price,"size":size} for i,side,price,size in x["up"]],"deletedQuotes":x["gone"]}}
                b.apply(m,received,seq)
            if (s[5] is None or cutoff>=s[5]) and b.sequence!=s[3]:raise ValueError("journal count mismatch")
            ended=s[1] is not None and cutoff>=s[1]
            v=b.view(cutoff)
            if ended:v["state"]="session_ended_"+s[2]
            v["session_state"]=s[2] if ended else "recorded_prefix"
            v["journal_state_at_query"]=s[2]
            v["termination_time_unknown"]=s[2]!="recording" and s[1] is None
            v["synthetic"]=bool(s[4])
            v["availability_basis"]="local_receipt_not_commit"
            return v
class Recorder:
    """Bounded in-memory batches; errors stop depth only when caller isolates them."""
    def __init__(self,journal,aid,sid,*,synthetic=False,started_us=None):
        self.journal=journal;self.book=Book(aid,sid);self.id=journal.start(synthetic=synthetic,started_us=started_us);self.batch=[];self.closed=False
    def record(self,message,received_us):
        if self.closed:raise ValueError("closed recorder")
        up,gone=self.book.apply(message,received_us,self.book.sequence+1)
        self.batch.append((self.book.sequence,received_us,up,gone))
        if len(self.batch)>=MAX_BATCH:self.flush()
    def flush(self):
        if self.batch:self.journal.append(self.id,self.batch);self.batch.clear()
    def close(self,state="complete",ended_us=None):
        if self.closed:return
        self.flush();self.journal.end(self.id,state,ended_us);self.closed=True
