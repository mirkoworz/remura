"""Durable private M1 work queue, served by the existing live connection."""
import argparse,json,time,uuid
from pathlib import Path
from collectors.ctrader_probe import frame
from engine.storage import Store
from collectors.ctrader_m1 import window,decode,persist,Truncated
from collectors.ctrader_live import disk_guard

SCHEMA="""CREATE TABLE IF NOT EXISTS ctrader_m1_jobs(
 id TEXT PRIMARY KEY, start_ms INTEGER NOT NULL,end_ms INTEGER NOT NULL,
 created_us INTEGER NOT NULL, updated_us INTEGER NOT NULL,
 state TEXT NOT NULL CHECK(state IN ('queued','inflight','done','failed','uncertain','cancelled')),
 detail TEXT NOT NULL DEFAULT '', CHECK(end_ms>start_ms)
);
CREATE INDEX IF NOT EXISTS ctrader_m1_jobs_state ON ctrader_m1_jobs(state,created_us);"""
def us():return time.time_ns()//1000

def setup(store):
    with store.connect() as c:c.executescript(SCHEMA)

def enqueue(store,a,b):
    window(a,b,us()//1000)
    setup(store)
    with store.connect() as c:
        c.execute("BEGIN IMMEDIATE")
        row=c.execute("SELECT id FROM ctrader_m1_jobs WHERE start_ms=? AND end_ms=? AND state IN ('queued','inflight')",(a,b)).fetchone()
        if row:return row[0]
        ident=uuid.uuid4().hex;now=us()
        c.execute("INSERT INTO ctrader_m1_jobs VALUES (?,?,?,?,?,'queued','')",(ident,a,b,now,now))
        return ident

def cancel(store,ident):
    with store.connect() as c:
        return c.execute("UPDATE ctrader_m1_jobs SET state='cancelled',updated_us=? WHERE id=? AND state='queued'",(us(),ident)).rowcount==1

def status(store):
    with store.connect() as c:
        return c.execute("SELECT id,start_ms,end_ms,state,detail FROM ctrader_m1_jobs ORDER BY created_us DESC LIMIT 100").fetchall()

class SharedM1:
    """One outstanding request, matched by clientMsgId; never receives from socket."""
    def __init__(self,store,quota,aid,sid,*,clock=time.monotonic):
        self.store=store;self.quota=quota;self.aid=aid;self.sid=sid
        self.clock=clock;self.pending=None;self.next_poll=clock();self.disabled=False
        setup(store)
        with store.connect() as c:
            c.execute("UPDATE ctrader_m1_jobs SET state='uncertain',detail='previous_session_interrupted',updated_us=? WHERE state='inflight'",(us(),))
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
            row=c.execute("SELECT id,start_ms,end_ms FROM ctrader_m1_jobs WHERE state='queued' ORDER BY created_us,id LIMIT 1").fetchone()
            if not row:return
            ident,a,b=row
            c.execute("UPDATE ctrader_m1_jobs SET state='inflight',updated_us=? WHERE id=?",(us(),ident))
        self.pending=(ident,a,b,now+8)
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
            "ctidTraderAccountId":self.aid,"symbolId":self.sid,"period":1,"fromTimestamp":a,"toTimestamp":b-1}}))
    def handle(self,m):
        kind=m["payloadType"]
        if not self.pending or m.get("clientMsgId")!=self.pending[0]:
            return kind==2138  # stale historical response, not a quote
        if kind in (50,2142):
            self.finish("failed","provider_request_error");return True
        if kind!=2138:return False  # account/connection events still handled by live
        ident,a,b,_=self.pending
        acquired=us()//1000
        try:
            bars,more=decode(m["payload"],self.aid,self.sid,a,b,acquired)
            counts=persist(self.store,bars,acquired)
        except Truncated:
            self.finish("failed","truncated_split_manually");return True
        except Exception as e:
            self.finish("failed","decode_or_storage_"+type(e).__name__);return True
        self.finish("done",json.dumps({"expected":(b-a)//60000,"returned":len(bars),**counts},sort_keys=True))
        return True

def main():
    p=argparse.ArgumentParser();p.add_argument("--root",type=Path,required=True)
    s=p.add_subparsers(dest="action",required=True);e=s.add_parser("enqueue");e.add_argument("start_ms",type=int);e.add_argument("end_ms",type=int)
    s.add_parser("status");c=s.add_parser("cancel");c.add_argument("id")
    a=p.parse_args();store=Store(a.root/"data/remura.sqlite");setup(store)
    if a.action=="enqueue":print(enqueue(store,a.start_ms,a.end_ms))
    elif a.action=="cancel":print(json.dumps({"cancelled":cancel(store,a.id)}))
    else:print(json.dumps(status(store)))
if __name__=="__main__":main()
