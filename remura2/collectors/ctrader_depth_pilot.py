"""Bounded opt-in depth pilot on the native spot socket; no receive calls."""
import time,uuid
from collectors.ctrader_probe import frame,integer
from collectors.ctrader_depth_journal import Journal,Recorder,now_us

class Pilot:
    def __init__(self,journal,quota,aid,sid,seconds,*,continuous=False,clock=time.monotonic,wall=now_us):
        if type(continuous) is not bool or type(seconds) is not int or (seconds!=0 if continuous else not 1<=seconds<=120):raise ValueError("depth duration")
        self.continuous=continuous;self.subscribe_ack=False;self.unsubscribe_ack=False;self.guard_at=0
        self.journal=journal;self.quota=quota;self.aid=aid;self.sid=sid
        self.seconds=seconds;self.clock=clock;self.wall=wall
        self.state="ready";self.reason=None;self.rec=None;self.sub=None;self.unsub=None
        self.deadline=None;self.flush_at=None;self.end_at=None
        self.journal.init()
        # Exclusive native collector lock is held by caller; no concurrent writer.
        with self.journal.connect() as c:
            c.execute("UPDATE sessions SET state='interrupted' WHERE state='recording'")
    def send(self,sock,kind,ident):
        sock.settimeout(3)
        sock.sendall(frame({"payloadType":kind,"clientMsgId":ident,"payload":{"ctidTraderAccountId":self.aid,"symbolId":[self.sid]}}))
    def start(self,sock):
        if self.state!="ready":raise ValueError("pilot already started")
        try:
            self.journal.guard()
            if self.quota.reserve("ctrader_spot","depth-pilot-"+uuid.uuid4().hex,units=2)!="granted":
                self.state="done";self.reason="quota_unavailable";return
            self.rec=Recorder(self.journal,self.aid,self.sid,started_us=self.wall())
        except Exception:
            self.state="done";self.reason="local_setup_error";return
        self.sub=uuid.uuid4().hex;self.state="subscribing";self.deadline=self.clock()+8;self.flush_at=self.clock()+1
        self.send(sock,2156,self.sub)
    def finish_record(self,state):
        if self.rec is None or self.rec.closed:return
        try:self.rec.close(state,ended_us=self.wall())
        except Exception:
            # Preserve committed prefix; never retry an ambiguous write.
            try:
                with self.journal.connect() as c:c.execute("UPDATE sessions SET state='interrupted' WHERE id=? AND state='recording'",(self.rec.id,))
            except Exception:pass
            self.rec.closed=True
            self.reason="journal_close_uncertain"
    def stop(self,reason,state="interrupted"):
        if self.state in ("ready","done","stopping","unsubscribing"):return
        self.reason=reason;self.state="stopping";self.finish_record(state)
    def poll(self,sock):
        now=self.clock()
        if self.state in ("subscribing","active"):
            if self.state=="subscribing" and now>=self.deadline:self.stop("subscribe_timeout")
            elif self.state=="active" and self.end_at is not None and now>=self.end_at:self.stop("duration_elapsed","complete")
            elif now>=self.guard_at:
                try:self.journal.guard();self.guard_at=now+5
                except Exception:
                    self.rec.batch.clear();self.stop("storage_limit","storage_limit")
            if self.state in ("subscribing","active") and now>=self.flush_at:
                try:self.rec.flush();self.flush_at=now+1
                except Exception:
                    # Do not retry potentially failed batch.
                    self.rec.batch.clear()
                    self.stop("journal_error","storage_limit")
        if self.state=="stopping":
            self.unsub=uuid.uuid4().hex;self.state="unsubscribing";self.deadline=now+8
            self.send(sock,2158,self.unsub)
        elif self.state=="unsubscribing" and now>=self.deadline:
            self.state="done";self.reason="unsubscribe_unconfirmed"
    def handle(self,m,received_us):
        kind=m["payloadType"];ident=m.get("clientMsgId")
        if kind==2155:
            if self.state in ("subscribing","active"):
                try:self.rec.record(m,received_us)
                except Exception:
                    # A flush error leaves pending batch ambiguous; do not retry.
                    if not self.rec.book.invalid:self.rec.batch.clear()
                    self.stop("depth_record_error","invalid")
            return True
        if kind in (2157,2159):
            if kind==2157 and self.state=="subscribing" and ident==self.sub:
                try:
                    if integer(m["payload"]["ctidTraderAccountId"])!=self.aid:raise ValueError("account mismatch")
                except Exception:self.stop("invalid_subscribe_ack");return True
                self.state="active";self.subscribe_ack=True;self.end_at=None if self.continuous else self.clock()+self.seconds
            elif kind==2159 and self.state=="unsubscribing" and ident==self.unsub:
                try:
                    if integer(m["payload"]["ctidTraderAccountId"])!=self.aid:raise ValueError("account mismatch")
                except Exception:self.reason="unsubscribe_unconfirmed"
                else:self.unsubscribe_ack=True
                self.state="done"
            return True
        if kind in (50,2142):
            if ident==self.sub and self.sub is not None and self.state=="subscribing":
                self.stop("subscribe_rejected");return True
            if ident==self.unsub and self.unsub is not None and self.state=="unsubscribing":
                self.state="done";self.reason="unsubscribe_unconfirmed";return True
        return False
    def status(self):
        r=self.rec
        return {"version":"R2-NEW.024","generated_us":self.wall(),"continuous":self.continuous,
                "state":self.state,"reason":self.reason,"subscribe_ack":self.subscribe_ack,
                "unsubscribe_ack":self.unsubscribe_ack,"session":r.id if r else None,
                "observed_events":r.book.sequence if r else 0,
                "pending_events":len(r.batch) if r else 0,
                "last_received_us":r.book.received_us if r else None,
                "unknown_deletes":r.book.unknown_deletes if r else 0,
                "book_state":r.book.view(self.wall())["state"] if r else "empty",
                "snapshot_complete":False}
    def close(self):
        if self.state not in ("ready","done"):
            self.finish_record("interrupted")
            self.state="done"
            if self.reason is None:self.reason="connection_closed"
