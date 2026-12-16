"""Offline Level II decoder and session-local book; never opens a connection."""
from collections import defaultdict
from dataclasses import dataclass
from collectors.ctrader_probe import integer
MAX_CHANGES=4096
MAX_QUOTES=20000

def uint(v):
    if type(v) is int:n=v
    elif isinstance(v,str) and v.isascii() and v.isdigit() and len(v)<=20:n=int(v)
    else:raise ValueError("invalid unsigned integer")
    if not 0<=n<2**64:raise ValueError("uint64 range")
    return n

@dataclass(frozen=True)
class Quote:
    id:int
    side:str
    price_1e5:int
    size_1e2:int

def decode(message,aid,sid):
    if message.get("payloadType")!=2155:raise ValueError("not depth event")
    p=message["payload"]
    if integer(p["ctidTraderAccountId"])!=aid or integer(p["symbolId"])!=sid:raise ValueError("identity mismatch")
    new=p.get("newQuotes",[]);deleted=p.get("deletedQuotes",[])
    if not isinstance(new,list) or not isinstance(deleted,list) or len(new)+len(deleted)>MAX_CHANGES:raise ValueError("change count")
    up={}
    for q in new:
        i=uint(q["id"]);size=uint(q["size"])
        bid=uint(q.get("bid",0));ask=uint(q.get("ask",0))
        if bool(bid)==bool(ask) or not size or i in up:raise ValueError("ambiguous or invalid quote")
        price=bid or ask
        if price>10**10:raise ValueError("unexpected price scale")
        up[i]=Quote(i,"bid" if bid else "ask",price,size)
    gone=tuple(uint(x) for x in deleted)
    if len(set(gone))!=len(gone) or set(gone)&up.keys():raise ValueError("ambiguous changes")
    return tuple(up.values()),gone

class Book:
    """Observed quotes only, never assert full snapshot or executed volume."""
    def __init__(self,aid,sid):
        self.aid=aid;self.sid=sid;self.reset()
    def reset(self):
        self.quotes={};self.sequence=0;self.received_us=None;self.unknown_deletes=0;self.invalid=False
    def invalidate(self):
        self.invalid=True
    def apply(self,message,received_us,sequence):
        if self.invalid:raise ValueError("book requires new session")
        try:
            if type(sequence) is not int or sequence!=self.sequence+1:raise ValueError("local sequence gap")
            if type(received_us) is not int or received_us<=0 or (self.received_us is not None and received_us<self.received_us):raise ValueError("receipt chronology")
            up,gone=decode(message,self.aid,self.sid)
            missing=sum(i not in self.quotes for i in gone)
            future=len(self.quotes)-len(gone)+missing+sum(q.id not in self.quotes for q in up)
            if future>MAX_QUOTES:raise ValueError("book capacity")
        except (ValueError,TypeError,KeyError,AttributeError):
            self.invalid=True;raise
        for i in gone:self.quotes.pop(i,None)
        for q in up:self.quotes[q.id]=q
        self.sequence=sequence;self.received_us=received_us;self.unknown_deletes+=missing
        return up,gone
    def view(self,now_us,levels=10,stale_us=5_000_000):
        if type(levels) is not int or not 1<=levels<=100:raise ValueError("levels")
        sides={"bid":defaultdict(int),"ask":defaultdict(int)}
        for q in self.quotes.values():sides[q.side][q.price_1e5]+=q.size_1e2
        bid=sorted(sides["bid"].items(),reverse=True)[:levels];ask=sorted(sides["ask"].items())[:levels]
        age=None if self.received_us is None else now_us-self.received_us
        crossed=bool(bid and ask and bid[0][0]>=ask[0][0])
        state="invalid" if self.invalid else "empty" if not self.quotes else "stale" if age is None or age<0 or age>stale_us else "crossed_or_locked" if crossed else "one_sided" if not bid or not ask else "observed_partial"
        return {"state":state,"snapshot_complete":False,"sequence":self.sequence,"received_us":self.received_us,"age_us":age,"unknown_deletes":self.unknown_deletes,"bid":bid,"ask":ask,"quote_count":len(self.quotes),"price_scale":100000,"size_scale":100,"source_timestamp":None,"volume_kind":"displayed_liquidity"}
