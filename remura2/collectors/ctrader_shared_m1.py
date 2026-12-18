"""Durable private M1 work queue, served by the existing live connection."""
import argparse,json,time,uuid
from pathlib import Path
from collectors.ctrader_probe import frame
from engine.storage import Store
from collectors.ctrader_m1 import window,decode,persist,Truncated,SYMBOL,EXTRA_SYMBOLS,EXTRA_SOURCE,SERIES,stamp
from collectors.ctrader_live import disk_guard

SCHEMA="""CREATE TABLE IF NOT EXISTS ctrader_m1_jobs(
 id TEXT PRIMARY KEY, start_ms INTEGER NOT NULL,end_ms INTEGER NOT NULL,
 created_us INTEGER NOT NULL, updated_us INTEGER NOT NULL,
 state TEXT NOT NULL CHECK(state IN ('queued','inflight','done','failed','uncertain','cancelled')),
 detail TEXT NOT NULL DEFAULT '', CHECK(end_ms>start_ms)
);
CREATE INDEX IF NOT EXISTS ctrader_m1_jobs_state ON ctrader_m1_jobs(state,created_us);
CREATE TABLE IF NOT EXISTS ctrader_m1_job_markets(
 job_id TEXT PRIMARY KEY REFERENCES ctrader_m1_jobs(id),instrument TEXT NOT NULL
 CHECK(instrument IN ('XAUUSD','GBPUSD','USDJPY','USDCHF','AUDUSD','NZDUSD','USDCAD'))
);"""
def us():return time.time_ns()//1000

# Only the known v1 side-table is widened. The job table and bar archive stay untouched.
_MARKET_TABLE="ctrader_m1_job_markets"
_V1_SQL="""CREATE TABLE ctrader_m1_job_markets(
 job_id TEXT PRIMARY KEY REFERENCES ctrader_m1_jobs(id),instrument TEXT NOT NULL
 CHECK(instrument IN ('XAUUSD','GBPUSD','USDJPY','USDCHF'))
)"""
_V2_SQL=_V1_SQL.replace("'USDCHF'","'USDCHF','AUDUSD','NZDUSD','USDCAD'")

def _canonical(sql):
    return "".join(sql.replace('"',"").split()).rstrip(";")

def setup(store):
    with store.connect() as c:
        c.executescript(SCHEMA)
        c.execute("BEGIN IMMEDIATE")
        row=c.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name=?",(_MARKET_TABLE,)).fetchone()
        actual=_canonical(row[0]) if row and row[0] else None
        if actual==_canonical(_V2_SQL):return
        if actual!=_canonical(_V1_SQL):raise ValueError("unexpected M1 market table schema")
        # A future dependency must be reviewed before any schema change.
        dependencies=c.execute("SELECT name FROM sqlite_master WHERE name!=? AND sql IS NOT NULL AND lower(sql) LIKE ?",(_MARKET_TABLE,"%"+_MARKET_TABLE+"%")).fetchall()
        if dependencies:raise ValueError("M1 market table has dependent objects")
        if c.execute("SELECT 1 FROM ctrader_m1_jobs WHERE state='inflight' LIMIT 1").fetchone():
            raise ValueError("M1 migration requires no inflight jobs")
        before=c.execute("SELECT job_id,instrument FROM ctrader_m1_job_markets ORDER BY job_id").fetchall()
        c.execute(_V2_SQL.replace("CREATE TABLE "+_MARKET_TABLE,
                                  "CREATE TABLE "+_MARKET_TABLE+"_v2",1))
        c.execute("INSERT INTO ctrader_m1_job_markets_v2 SELECT job_id,instrument FROM ctrader_m1_job_markets")
        after=c.execute("SELECT job_id,instrument FROM ctrader_m1_job_markets_v2 ORDER BY job_id").fetchall()
        if before!=after:raise RuntimeError("M1 market row mismatch")
        c.execute("DROP TABLE ctrader_m1_job_markets")
        c.execute("ALTER TABLE ctrader_m1_job_markets_v2 RENAME TO ctrader_m1_job_markets")
        if c.execute("PRAGMA foreign_key_check(ctrader_m1_job_markets)").fetchall():
            raise RuntimeError("M1 market foreign key check")

def enqueue(store,a,b,*,instrument=SYMBOL):
    if instrument not in (SYMBOL,*EXTRA_SYMBOLS):raise ValueError("history instrument")
    window(a,b,us()//1000)
    setup(store)
    with store.connect() as c:
        c.execute("BEGIN IMMEDIATE")
        row=c.execute("""SELECT j.id FROM ctrader_m1_jobs j LEFT JOIN ctrader_m1_job_markets m ON m.job_id=j.id
            WHERE coalesce(m.instrument,'EURUSD')=? AND j.start_ms=? AND j.end_ms=? AND j.state IN ('queued','inflight')""",(instrument,a,b)).fetchone()
        if row:return row[0]
        if instrument!=SYMBOL:
            if c.execute("""SELECT 1 FROM ctrader_m1_jobs j JOIN ctrader_m1_job_markets m ON m.job_id=j.id
                WHERE m.instrument=? AND j.start_ms<? AND j.end_ms>? AND j.state!='cancelled' LIMIT 1""",(instrument,b,a)).fetchone():
                raise ValueError("existing job overlap")
            if c.execute("SELECT 1 FROM observations WHERE source=? AND instrument=? AND series=? AND synthetic=0 AND event_at>? AND event_at<=? LIMIT 1",(EXTRA_SOURCE,instrument,SERIES,stamp(a),stamp(b))).fetchone():
                raise ValueError("existing bar overlap")
        ident=uuid.uuid4().hex;now=us()
        c.execute("INSERT INTO ctrader_m1_jobs VALUES (?,?,?,?,?,'queued','')",(ident,a,b,now,now))
        if instrument!=SYMBOL:c.execute("INSERT INTO ctrader_m1_job_markets VALUES (?,?)",(ident,instrument))
        return ident

def cancel(store,ident):
    with store.connect() as c:
        return c.execute("UPDATE ctrader_m1_jobs SET state='cancelled',updated_us=? WHERE id=? AND state='queued'",(us(),ident)).rowcount==1

def status(store):
    with store.connect() as c:
        return c.execute("SELECT id,start_ms,end_ms,state,detail FROM ctrader_m1_jobs j WHERE NOT EXISTS (SELECT 1 FROM ctrader_m1_job_markets m WHERE m.job_id=j.id) ORDER BY created_us DESC LIMIT 100").fetchall()

def market_status(store):
    with store.connect() as c:
        return c.execute("""SELECT j.id,coalesce(m.instrument,'EURUSD'),j.start_ms,j.end_ms,j.state,j.detail
            FROM ctrader_m1_jobs j LEFT JOIN ctrader_m1_job_markets m ON m.job_id=j.id ORDER BY j.created_us DESC LIMIT 100""").fetchall()

class SharedM1:
    """One outstanding request, matched by clientMsgId; never receives from socket."""
    def __init__(self,store,quota,aid,sid,*,clock=time.monotonic):
        self.store=store;self.quota=quota;self.aid=aid;self.sid=sid
        self.clock=clock;self.pending=None;self.next_poll=clock();self.disabled=False;self.markets={SYMBOL:sid}
        setup(store)
        with store.connect() as c:
            c.execute("UPDATE ctrader_m1_jobs SET state='uncertain',detail='previous_session_interrupted',updated_us=? WHERE state='inflight'",(us(),))
    def set_spot_markets(self, mapping):
        # The spot roster can be larger than the independently validated M1 roster.
        from collectors.ctrader_multisymbol import PRIORITY
        if (len(mapping)>len(PRIORITY) or
                any(type(k) is not int or k==self.sid or v not in PRIORITY for k,v in mapping.items()) or
                len(set(mapping.values()))!=len(mapping)):
            raise ValueError("spot market mapping")
        self.set_markets({k:v for k,v in mapping.items() if v in EXTRA_SYMBOLS})
    def set_markets(self,mapping):
        # Mapping comes only from the current, metadata-confirmed auxiliary stream.
        if len(mapping)>len(EXTRA_SYMBOLS) or any(type(k) is not int or k==self.sid or v not in EXTRA_SYMBOLS for k,v in mapping.items()) or len(set(mapping.values()))!=len(mapping):
            raise ValueError("history market mapping")
        self.markets={SYMBOL:self.sid,**{v:k for k,v in mapping.items()}}
    def mark(self,ident,state,detail):
        with self.store.connect() as c:
            c.execute("UPDATE ctrader_m1_jobs SET state=?,detail=?,updated_us=? WHERE id=? AND state='inflight'",(state,detail,us(),ident))
    def finish(self,state,detail):
        ident,*_=self.pending
        self.mark(ident,state,detail)
        self.pending=None
    def close(self):
        if self.pending:self.finish("uncertain","connection_ended")
    def poll(self,sock):
        now=self.clock()
        if self.pending:
            if now>=self.pending[3]:self.finish("uncertain","response_timeout")
            return
        if self.disabled or now<self.next_poll:return
        self.next_poll=now+2
        with self.store.connect() as c:
            c.execute("BEGIN IMMEDIATE")
            placeholders=",".join("?" for _ in self.markets)
            row=c.execute(f"""SELECT j.id,j.start_ms,j.end_ms,coalesce(m.instrument,'EURUSD')
                FROM ctrader_m1_jobs j LEFT JOIN ctrader_m1_job_markets m ON m.job_id=j.id
                WHERE j.state='queued' AND coalesce(m.instrument,'EURUSD') IN ({placeholders})
                ORDER BY j.created_us,j.id LIMIT 1""",tuple(self.markets)).fetchone()
            if not row:return
            ident,a,b,instrument=row
            c.execute("UPDATE ctrader_m1_jobs SET state='inflight',updated_us=? WHERE id=?",(us(),ident))
        sid=self.markets[instrument]
        self.pending=(ident,a,b,now+8,instrument,sid)
        try:
            window(a,b,us()//1000)
            disk_guard(self.store.path)
            decision=self.quota.reserve("ctrader_history","shared-m1-"+ident,units=1)
        except Exception:
            self.finish("failed","local_validation_or_quota_error");return
        if decision=="denied":
            self.finish("failed","daily_budget_unavailable");self.next_poll=now+60;return
        if decision!="granted":
            self.finish("uncertain","reservation_already_exists");return
        # A partial send can invalidate the transport: let the live collector reconnect.
        sock.settimeout(3)
        sock.sendall(frame({"payloadType":2137,"clientMsgId":ident,"payload":{
            "ctidTraderAccountId":self.aid,"symbolId":sid,"period":1,"fromTimestamp":a,"toTimestamp":b-1}}))
    def handle(self,m):
        kind=m["payloadType"]
        if not self.pending or m.get("clientMsgId")!=self.pending[0]:
            return kind==2138  # stale historical response, not a quote
        if kind in (50,2142):
            self.finish("failed","provider_request_error");return True
        if kind!=2138:return False  # account/connection events still handled by live
        ident,a,b,_,instrument,sid=self.pending
        acquired=us()//1000
        try:
            bars,more=decode(m["payload"],self.aid,sid,a,b,acquired)
            counts=persist(self.store,bars,acquired,instrument=instrument)
        except Truncated:
            self.finish("failed","truncated_split_manually");return True
        except Exception as e:
            self.finish("failed","decode_or_storage_"+type(e).__name__);return True
        self.finish("done",json.dumps({"expected":(b-a)//60000,"returned":len(bars),**counts},sort_keys=True))
        return True

def main():
    p=argparse.ArgumentParser();p.add_argument("--root",type=Path,required=True)
    s=p.add_subparsers(dest="action",required=True);e=s.add_parser("enqueue");e.add_argument("start_ms",type=int);e.add_argument("end_ms",type=int);e.add_argument("--market",choices=(SYMBOL,*EXTRA_SYMBOLS),default=SYMBOL)
    s.add_parser("status");s.add_parser("markets");c=s.add_parser("cancel");c.add_argument("id")
    a=p.parse_args();store=Store(a.root/"data/remura.sqlite");setup(store)
    if a.action=="enqueue":print(enqueue(store,a.start_ms,a.end_ms,instrument=a.market))
    elif a.action=="cancel":print(json.dumps({"cancelled":cancel(store,a.id)}))
    elif a.action=="markets":print(json.dumps(market_status(store)))
    else:print(json.dumps(status(store)))
if __name__=="__main__":main()
