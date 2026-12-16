"""Shared live-connection historical tick pairs; no new socket or reader."""
import argparse,json,time,uuid
from pathlib import Path
from engine.storage import Store
from collectors.ctrader_probe import frame
from collectors.ctrader_history import decode,SCHEMA as HISTORY_SCHEMA,SOURCE,SYMBOL
from collectors.ctrader_live import disk_guard
from collectors.ctrader_shared_m1 import SharedM1

SCHEMA="""CREATE TABLE IF NOT EXISTS ctrader_tick_jobs(
 id TEXT PRIMARY KEY, start_ms INTEGER NOT NULL,end_ms INTEGER NOT NULL,
 created_us INTEGER NOT NULL,updated_us INTEGER NOT NULL,
 state TEXT NOT NULL CHECK(state IN ('queued','inflight','done','failed','uncertain','cancelled')),
 detail TEXT NOT NULL DEFAULT '',CHECK(end_ms>=start_ms)
);
CREATE INDEX IF NOT EXISTS ctrader_tick_jobs_state ON ctrader_tick_jobs(state,created_us);"""
def us():return time.time_ns()//1000
def validate(a,b,now):
    if type(a) is not int or type(b) is not int or not 946684800000<=a<=b<now or b-a>=900000:
        raise ValueError("invalid closed tick window")
def split(a,b):
    if a>=b:return []
    mid=(a+b)//2
    return [[a,mid],[mid+1,b]]
def setup(store):
    with store.connect() as c:c.executescript(HISTORY_SCHEMA+SCHEMA)
def overlap(c,a,b):
    return c.execute("SELECT 1 FROM ctrader_history_pages WHERE source=? AND instrument=? AND from_ms<=? AND to_ms>=? LIMIT 1",(SOURCE,SYMBOL,b,a)).fetchone()
def enqueue(store,a,b):
    validate(a,b,us()//1000);setup(store)
    with store.connect() as c:
        c.execute("BEGIN IMMEDIATE")
        row=c.execute("SELECT id,start_ms,end_ms FROM ctrader_tick_jobs WHERE state IN ('queued','inflight') AND start_ms<=? AND end_ms>=?",(b,a)).fetchone()
        if row:
            if row[1:]==(a,b):return row[0]
            raise ValueError("overlapping active job")
        if overlap(c,a,b):raise ValueError("existing historical overlap")
        ident=uuid.uuid4().hex;now=us()
        c.execute("INSERT INTO ctrader_tick_jobs VALUES (?,?,?,?,?,'queued','')",(ident,a,b,now,now))
        return ident
def status(store):
    with store.connect() as c:return c.execute("SELECT id,start_ms,end_ms,state,detail FROM ctrader_tick_jobs ORDER BY created_us DESC LIMIT 100").fetchall()
def cancel(store,ident):
    with store.connect() as c:return c.execute("UPDATE ctrader_tick_jobs SET state='cancelled',updated_us=? WHERE id=? AND state='queued'",(us(),ident)).rowcount==1
class SharedTicks:
    def __init__(self,store,quota,aid,sid,*,clock=time.monotonic):
        self.store=store;self.quota=quota;self.aid=aid;self.sid=sid;self.clock=clock
        self.pending=None;self.next_poll=clock()
        setup(store)
        with store.connect() as c:c.execute("UPDATE ctrader_tick_jobs SET state='uncertain',detail='previous_session_interrupted',updated_us=? WHERE state='inflight'",(us(),))
    def finish(self,state,detail):
        with self.store.connect() as c:
            c.execute("UPDATE ctrader_tick_jobs SET state=?,detail=?,updated_us=? WHERE id=? AND state='inflight'",(state,detail,us(),self.pending['id']))
        self.pending=None
    def close(self):
        if self.pending:self.finish("uncertain","connection_ended")
    def send(self,sock,side):
        p=self.pending;p['side']=side;p['msg']=uuid.uuid4().hex;p['deadline']=self.clock()+8
        sock.settimeout(3)
        sock.sendall(frame({"payloadType":2145,"clientMsgId":p['msg'],"payload":{"ctidTraderAccountId":self.aid,"symbolId":self.sid,"type":1 if side=="bid" else 2,"fromTimestamp":p['a'],"toTimestamp":p['b']}}))
    def poll(self,sock):
        now=self.clock()
        if self.pending:
            p=self.pending
            if p['msg'] is None:
                if now>=p['next_send']:self.send(sock,"ask")
            elif now>=p['deadline']:self.finish("uncertain","response_timeout")
            return
        if now<self.next_poll:return
        self.next_poll=now+2
        with self.store.connect() as c:
            c.execute("BEGIN IMMEDIATE")
            row=c.execute("SELECT id,start_ms,end_ms FROM ctrader_tick_jobs WHERE state='queued' ORDER BY created_us,id LIMIT 1").fetchone()
            if not row:return
            ident,a,b=row
            c.execute("UPDATE ctrader_tick_jobs SET state='inflight',updated_us=? WHERE id=?",(us(),ident))
        self.pending={'id':ident,'a':a,'b':b,'pages':[],'msg':None}
        try:
            validate(a,b,us()//1000);disk_guard(self.store.path)
            with self.store.connect() as c:
                if overlap(c,a,b):raise ValueError("existing overlap")
            decision=self.quota.reserve("ctrader_history","shared-ticks-"+ident,units=2)
        except Exception:
            self.finish("failed","local_validation_or_quota_error");return
        if decision=="denied":
            self.finish("failed","daily_budget_unavailable");self.next_poll=now+60;return
        if decision!="granted":
            self.finish("uncertain","reservation_already_exists");return
        self.send(sock,"bid")
    def commit(self):
        p=self.pending;disk_guard(self.store.path)
        with self.store.connect() as c:
            c.execute("BEGIN IMMEDIATE")
            if overlap(c,p['a'],p['b']):raise ValueError("existing overlap")
            counts={}
            for side,acquired,rows in p['pages']:
                page=uuid.uuid4().hex;counts[side]=len(rows)
                c.execute("INSERT INTO ctrader_history_pages VALUES (?,?,?,?,?,?,?,?,?)",(page,SOURCE,SYMBOL,side,p['a'],p['b'],acquired,0,len(rows)))
                c.executemany("INSERT INTO ctrader_history_ticks VALUES (?,?,?,?,?,?)",((page,*r) for r in rows))
            n=c.execute("UPDATE ctrader_tick_jobs SET state='done',detail=?,updated_us=? WHERE id=? AND state='inflight'",(json.dumps(counts,sort_keys=True),us(),p['id'])).rowcount
            if n!=1:raise RuntimeError("job state changed")
        self.pending=None
    def handle(self,m):
        kind=m["payloadType"];p=self.pending
        if not p or not p['msg'] or m.get("clientMsgId")!=p['msg']:return kind==2146
        if kind in (50,2142):self.finish("failed","provider_request_error");return True
        if kind!=2146:return False
        try:
            acquired=us();more,rows=decode(m["payload"],self.aid,p['a'],p['b'])
            if more:
                self.finish("failed",json.dumps({"reason":"truncated","split_windows":split(p['a'],p['b'])}));return True
            p['pages'].append((p['side'],acquired,rows))
            if p['side']=="bid":
                p['msg']=None;p['next_send']=self.clock()+.25
            else:self.commit()
        except Exception as e:
            self.finish("failed","decode_or_storage_"+type(e).__name__)
        return True

class SharedHistory:
    """Arbitrate both queues; exactly one pending job across both."""
    def __init__(self,store,quota,aid,sid):
        self.m1=SharedM1(store,quota,aid,sid);self.ticks=SharedTicks(store,quota,aid,sid);self.turn=0
    def poll(self,sock):
        if self.m1.pending:self.m1.poll(sock);return
        if self.ticks.pending:self.ticks.poll(sock);return
        order=(self.m1,self.ticks) if self.turn==0 else (self.ticks,self.m1)
        self.turn=1-self.turn
        for worker in order:
            worker.poll(sock)
            if worker.pending:break
    def handle(self,m):
        if m["payloadType"]==2138:return self.m1.handle(m)
        if m["payloadType"]==2146:return self.ticks.handle(m)
        if self.m1.pending:return self.m1.handle(m)
        if self.ticks.pending:return self.ticks.handle(m)
        return False
    def close(self):
        try:self.m1.close()
        finally:self.ticks.close()

def main():
    p=argparse.ArgumentParser();p.add_argument("--root",type=Path,required=True)
    s=p.add_subparsers(dest="action",required=True);e=s.add_parser("enqueue");e.add_argument("start_ms",type=int);e.add_argument("end_ms",type=int)
    s.add_parser("status");c=s.add_parser("cancel");c.add_argument("id")
    a=p.parse_args();store=Store(a.root/"data/remura.sqlite");setup(store)
    if a.action=="enqueue":print(enqueue(store,a.start_ms,a.end_ms))
    elif a.action=="cancel":print(json.dumps({"cancelled":cancel(store,a.id)}))
    else:print(json.dumps(status(store)))
if __name__=="__main__":main()
