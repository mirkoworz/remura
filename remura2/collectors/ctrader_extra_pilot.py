"""R2-NEW.072: batch auxiliary broker quote streams on existing cTrader reader."""
import json,time,uuid
from pathlib import Path
from collectors.ctrader_probe import frame,integer
from collectors.ctrader_multisymbol import candidates,subscription,Router,pilot_store,PRIORITY,MAX_EXTRA
from engine.ctrader_health import write_atomic

VERSION="R2-NEW.081"
NAME="XAUUSD"
def read_config(path):
    x=json.loads(Path(path).read_text())
    if x.get("version")==1 and x.get("symbol")==NAME:names=[NAME]
    elif x.get("version")==2:names=x.get("symbols")
    else:raise ValueError("config version")
    if not isinstance(names,list) or not 1<=len(names)<=MAX_EXTRA or names[0]!=NAME or any(not isinstance(n,str) or n not in PRIORITY for n in names) or len(set(names))!=len(names) or x.get("mode") not in ("disabled","metadata","pilot"):raise ValueError("config")
    return tuple(names),x["mode"]

def config(path):
    return read_config(path)[1]

def metadata(payload,aid,sid):
    if integer(payload["ctidTraderAccountId"])!=aid:raise ValueError("account")
    rows=payload.get("symbol",[])
    if len(rows)!=1 or integer(rows[0]["symbolId"])!=sid:raise ValueError("symbol")
    row=rows[0];digits=row["digits"];pip=row["pipPosition"]
    if type(digits) is not int or not 0<=digits<=5 or type(pip) is not int or not 0<=pip<=digits:raise ValueError("precision")
    unit=row.get("measurementUnits")
    if unit is not None and (not isinstance(unit,str) or len(unit)>32):raise ValueError("unit")
    lot=row.get("lotSize")
    return {"digits":digits,"pip_position":pip,"measurement_units":unit,"lot_size_raw":integer(lot) if lot is not None else None,"price_scale":100000,"contract_type":"broker_quote_not_exchange_futures","legal_product_classification":"not_established"}

def metadata_batch(payload,aid,mapping):
    if integer(payload["ctidTraderAccountId"])!=aid:raise ValueError("account")
    rows=payload.get("symbol",[])
    if not isinstance(rows,list) or len(rows)!=len(mapping):raise ValueError("metadata coverage")
    result={}
    for row in rows:
        sid=integer(row["symbolId"])
        if sid not in mapping or mapping[sid] in result:raise ValueError("metadata identity")
        result[mapping[sid]]=metadata({"ctidTraderAccountId":aid,"symbol":[row]},aid,sid)
    return result

class Extra:
    def __init__(self,root,quota,aid,primary_sid,report,light,*,clock=time.monotonic,wall=lambda:time.time_ns()//1000,router_factory=Router):
        self.root=Path(root);self.quota=quota;self.aid=aid;self.primary_sid=primary_sid
        self.clock=clock;self.wall=wall;self.factory=router_factory
        self.path=self.root/"config/ctrader-extra-pilot.json";self.out=self.root/"private/ctrader-extra-status-v1.json"
        self.state="ready";self.reason=None;self.names,_=read_config(self.path)
        self.mapping=candidates(report,self.names);self.sid=next(iter(self.mapping))
        if primary_sid in self.mapping:raise ValueError("primary collision")
        self.descriptions={}
        for sid,name in self.mapping.items():
            rows=[r for r in light["symbol"] if integer(r["symbolId"])==sid and r.get("symbolName")==name]
            if len(rows)!=1:raise ValueError("light identity")
            self.descriptions[name]=str(rows[0].get("description") or "")[:160]
        self.description=self.descriptions[NAME]
        self.meta=None;self.metadata_by_market={};self.pending=None;self.deadline=0;self.flush_at=0;self.router=None
        self.next_config=0;self.mode="disabled";self.report_at=0;self.early=[];self.ack=False;self.unsub_ack=False;self.loss=0;self.seen_ids=set()
    def status(self):
        r=self.router
        per={name:{"description":self.descriptions[name],"metadata":self.metadata_by_market.get(name),"events_seen":r.seq[sid] if r else 0,"pending_events":sum(1 for event in r.batch if event[0]==r.sessions[sid]) if r else 0} for sid,name in self.mapping.items()}
        return {"version":VERSION,"generated_us":self.wall(),"market":NAME,"state":self.state,"reason":self.reason,"mode":self.mode,"description":self.description,"metadata":self.meta,"subscribe_ack":self.ack,"unsubscribe_ack":self.unsub_ack,"events_seen":per[NAME]["events_seen"],"pending_events":per[NAME]["pending_events"],"dropped_or_uncertain":self.loss,"markets":per,"total_events_seen":sum(x["events_seen"] for x in per.values()),"total_pending_events":sum(x["pending_events"] for x in per.values()),"subscription_scope":"batch_ack_events_verified_per_market"}
    def publish(self):
        try:write_atomic(self.out,self.status())
        except Exception:pass
    def send(self,sock,kind,body,state):
        ident=uuid.uuid4().hex;self.pending=ident;self.seen_ids.add(ident);self.deadline=self.clock()+8;self.state=state
        sock.settimeout(3);sock.sendall(frame({"payloadType":kind,"clientMsgId":ident,"payload":body}))
    def finish(self,reason,uncertain=False):
        self.reason=reason
        if self.router:
            if uncertain:
                self.loss+=len(self.router.batch);self.router.batch.clear()
            try:self.router.close(self.wall(),"local_error" if uncertain else "stopped")
            except Exception:
                self.loss+=len(self.router.batch);self.router.batch.clear()
                self.reason="archive_close_uncertain"
        self.loss+=len(self.early);self.early.clear()
        self.state="stopping" if self.state in ("subscribing","active") else "done";self.pending=None
    def poll(self,sock):
        now=self.clock()
        if now>=self.next_config:
            try:
                names,self.mode=read_config(self.path)
                if names!=self.names:self.mode="disabled"
            except Exception:self.mode="disabled"
            self.next_config=now+5
        if self.state=="ready" and self.mode in ("metadata","pilot"):
            try:ok=self.quota.reserve("ctrader_spot","extra-meta-"+uuid.uuid4().hex,units=1)=="granted"
            except Exception:ok=False
            if not ok:self.finish("metadata_quota")
            else:self.send(sock,2116,{"ctidTraderAccountId":self.aid,"symbolId":list(self.mapping)},"metadata_pending")
        elif self.state=="metadata_ready" and self.mode=="pilot":
            try:
                # Reserve subscribe AND unsubscribe before use, no retry.
                ok=self.quota.reserve("ctrader_spot","extra-sub-"+uuid.uuid4().hex,units=2)=="granted"
                if not ok:raise ValueError("quota")
            except Exception:self.finish("subscribe_quota")
            else:self.send(sock,2127,subscription(self.aid,self.mapping),"subscribing")
        elif self.state in ("metadata_pending","subscribing","unsubscribing") and now>=self.deadline:
            if self.state=="unsubscribing":self.state="done";self.reason="unsubscribe_unconfirmed"
            else:self.finish("response_timeout")
        elif self.state in ("subscribing","active") and self.mode!="pilot":self.finish("owner_disabled")
        elif self.state=="active" and now>=self.flush_at:
            try:self.router.guard();self.router.flush();self.flush_at=now+2
            except Exception:self.finish("archive_error",True)
        if self.state=="stopping":
            self.send(sock,2129,{"ctidTraderAccountId":self.aid,"symbolId":list(self.mapping)},"unsubscribing")
        if now>=self.report_at:self.publish();self.report_at=now+5
    def handle(self,m,received):
        kind=m.get("payloadType");ident=m.get("clientMsgId")
        if kind==2131:
            p=m["payload"]
            if integer(p["ctidTraderAccountId"])!=self.aid or integer(p["symbolId"]) not in self.mapping:return False
            if self.state=="subscribing":
                if len(self.early)>=256:self.loss+=1;self.finish("early_overflow")
                else:self.early.append((m,received))
            elif self.state=="active":
                try:self.router.record(m,received)
                except Exception:self.loss+=1;self.finish("record_error",True)
            return True
        if kind==2120 and self.state in ("subscribing","active"):
            p=m["payload"]
            if integer(p["ctidTraderAccountId"])==self.aid and set(self.mapping).intersection(integer(i) for i in p.get("symbolId",[])):self.finish("symbol_changed")
            return False
        if not ident or ident not in self.seen_ids:return False
        if kind not in (50,2142,2117,2128,2130):return False
        if ident!=self.pending:return True
        if kind in (50,2142):
            if self.state=="unsubscribing":self.state="done";self.reason="unsubscribe_unconfirmed"
            else:self.finish("provider_rejected")
            return True
        try:
            if self.state=="metadata_pending" and kind==2117:
                self.metadata_by_market=metadata_batch(m["payload"],self.aid,self.mapping);self.meta=self.metadata_by_market[NAME];self.pending=None;self.state="metadata_ready"
            elif self.state=="subscribing" and kind==2128:
                if integer(m["payload"]["ctidTraderAccountId"])!=self.aid:raise ValueError("ack")
                self.ack=True
                self.router=self.factory(pilot_store(self.root),self.aid,self.mapping,self.primary_sid,received)
                self.state="active";self.pending=None
                for ev,at in self.early:self.router.record(ev,at,True)
                self.early.clear()
            elif self.state=="unsubscribing" and kind==2130:
                if integer(m["payload"]["ctidTraderAccountId"])!=self.aid:raise ValueError("ack")
                self.unsub_ack=True;self.state="done";self.pending=None
        except Exception:self.finish("invalid_response_or_local_setup",True)
        self.publish()
        return True
    def close(self):
        if self.state!="done":self.finish("connection_closed");self.state="done"
        self.publish()