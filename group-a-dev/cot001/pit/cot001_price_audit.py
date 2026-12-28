"""COT-001 independent price quality audit; never outputs prices or returns."""
import argparse
import json
import sqlite3
from collections import Counter
from contextlib import closing
from datetime import datetime, date, time, timedelta, timezone
from itertools import groupby
from pathlib import Path
from zoneinfo import ZoneInfo

UTC=timezone.utc
ROME=ZoneInfo("Europe/Rome")
SOURCE="ctrader_fp_live"
INSTRUMENT="EURUSD"
SECOND=1_000_000
TTL=5*SECOND
MAX_ROWS_DAY=100000
MAX_DAYS=10
EPOCH=datetime(1970,1,1,tzinfo=UTC)


def us(dt):
    d=dt.astimezone(UTC)-EPOCH
    return (d.days*86400+d.seconds)*SECOND+d.microseconds


def times(d):
    return tuple(us(datetime.combine(d,time(h),ROME)) for h in (8,9,10))


class State:
    """No cross-session carry; partial quote state requires fresh sides."""
    def __init__(self):
        self.session=None
        self.seq=None
        self.last=None
        self.seen=set()
        self.sides={}
        self.count=Counter()

    def clear(self): self.sides={}

    def expiry(self):
        if set(self.sides)!={"bid","ask"} or self.sides["bid"][0]>self.sides["ask"][0]:
            return None
        return min(min(v[1],v[2])+TTL for v in self.sides.values())

    def ready(self,t):
        expiry=self.expiry()
        return (expiry is not None and t<expiry and
                all(v[1]<=t and v[2]<=t for v in self.sides.values()))

    def event(self,row):
        session,seq,t,raw,ms,state,bid,ask,spread,pre,started,subscribed,ended=row
        self.count["events"]+=1
        if session!=self.session:
            if self.session is not None: self.count["session_switch"]+=1
            if session in self.seen: self.count["session_interleave"]+=1
            self.seen.add(session); self.session=session;self.seq=None;self.clear()
        if self.seq is not None and seq!=self.seq+1:
            self.count["sequence_break"]+=1;self.clear()
        self.seq=seq
        if self.last is not None and t<self.last:
            raise ValueError("receipt_order")
        self.last=t
        fields=(bid,ask)
        valid=(type(seq) is int and seq>=0 and type(t) is int and type(ms) is int
               and type(raw) is int and raw==ms and state=="plausible_ms"
               and pre==0 and type(started) is int and type(subscribed) is int
               and started<=subscribed<=t and (ended is None or t<=ended)
               and 0<=t-ms*1000<TTL and any(x is not None for x in fields)
               and all(x is None or (type(x) is int and x>0) for x in fields))
        if not valid:
            self.count["invalid_or_stale_event"]+=1;self.clear();return
        if bid is not None and ask is not None:
            if ask<bid or type(spread) is not int or spread!=ask-bid:
                self.count["spread_conflict"]+=1;self.clear();return
        elif spread is not None:
            self.count["spread_conflict"]+=1;self.clear();return
        if bid is not None: self.sides["bid"]=(bid,t,ms*1000)
        if ask is not None: self.sides["ask"]=(ask,t,ms*1000)
        if len(self.sides)==2 and self.sides["bid"][0]>self.sides["ask"][0]:
            self.count["crossed_reconstructed"]+=1;self.clear();return
        if self.ready(t):self.count["fresh_pair_event"]+=1


def endpoint_ready(state,t):
    return state.session if state.ready(t) else None


def audit_rows(rows,d):
    """Fixed 08:00,09:00 pre-anchors, 09:00 and 10:00 after +1…+6s.
    Measures quote-support only; never compares price direction or computes PnL.
    """
    a,b,c=times(d)
    s=State()
    marks={}
    prev=a-10*SECOND
    cover=0
    for t,batch in groupby(rows,key=lambda r:r[2]):
        batch=list(batch)
        if s.count["events"]+len(batch)>MAX_ROWS_DAY: raise ValueError("daily_row_cap")
        if not a-10*SECOND<=t<=c+6*SECOND or t<prev: raise ValueError("window_or_order")
        # Previous state applies strictly before the next receipt time.
        for key,x in (("baseline_start",a),("decision",b)):
            if key not in marks and t>=x:
                marks[key]=endpoint_ready(s,x)
        expiry=s.expiry()
        if expiry is not None:
            cover+=max(0,min(t,c,expiry)-max(prev,a))
        if len(batch)>1:s.count["tied_receipt_batches"]+=1
        for row in batch:s.event(row)
        if len(batch)==1 and s.ready(t):
            for key,x in (("entry",b),("exit",c)):
                if key not in marks and x+SECOND<t<=x+6*SECOND:
                    marks[key]=s.session
        prev=t
    for key,x in (("baseline_start",a),("decision",b)):
        if key not in marks: marks[key]=endpoint_ready(s,x) if prev<x else None
    expiry=s.expiry()
    if expiry is not None:
        cover+=max(0,min(c,expiry)-max(prev,a))
    known=[marks.get(k) for k in ("baseline_start","decision","entry","exit")]
    endpoints={k:bool(marks.get(k)) for k in ("baseline_start","decision","entry","exit")}
    coverage=cover/(c-a)
    same=all(x is not None for x in known) and len(set(known))==1
    return {"date":d.isoformat(),**dict(s.count),"endpoints":endpoints,
            "coverage_proxy":round(coverage,6),"same_session_endpoints":same,
            "all_support":bool(same and not s.count["sequence_break"] and not s.count["session_interleave"]
                               and not s.count["session_switch"] and coverage>=0.80),
            "prices_or_returns_exported":False}


def audit(path,start,end):
    if not isinstance(start,date) or not isinstance(end,date) or not 1<=(end-start).days<=MAX_DAYS:
        raise ValueError("date_span")
    if end>datetime.now(ROME).date()+timedelta(days=1):
        raise ValueError("future_audit_window")
    days=[]
    with closing(sqlite3.connect(Path(path).resolve(strict=True).as_uri()+"?mode=ro",uri=True,timeout=3)) as db:
        db.execute("PRAGMA query_only=ON");db.execute("BEGIN")
        d=start
        while d<end:
            if d.weekday()<5:
                a,b,c=times(d)
                if c+6*SECOND>=us(datetime.now(UTC)): raise ValueError("incomplete_window")
                q="""SELECT t.session,t.seq,t.received_us,t.source_timestamp_raw,t.source_ms,
                   t.timestamp_state,t.bid_1e5,t.ask_1e5,t.spread_1e5,t.pre_ack,
                   s.started_us,s.subscribed_us,s.ended_us
                   FROM ctrader_ticks t JOIN ctrader_sessions s ON t.session=s.session
                   WHERE s.source=? AND s.instrument=? AND t.received_us>=? AND t.received_us<=?
                   ORDER BY t.received_us,t.session,t.seq LIMIT ?"""
                rows=db.execute(q,(SOURCE,INSTRUMENT,a-10*SECOND,c+6*SECOND,MAX_ROWS_DAY+1))
                days.append(audit_rows(rows,d))
            d+=timedelta(days=1)
    return {"version":"COT001-price-audit-v1","source":SOURCE,"instrument":INSTRUMENT,
            "scope":"hot_only_fixed_weekday_windows_no_archive_or_market_calendar_certification",
            "days":days,"windows":len(days),"all_support_windows":sum(x["all_support"] for x in days),
            "events":sum(x.get("events",0) for x in days),"fresh_pair_events":sum(x.get("fresh_pair_event",0) for x in days),
            "prices_or_returns_exported":False,"returns_calculated":False,"execution_attested":False,
            "independent_second_price_venue_verified":False}


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("database",type=Path)
    p.add_argument("--start",required=True,type=date.fromisoformat)
    p.add_argument("--end",required=True,type=date.fromisoformat)
    a=p.parse_args()
    print(json.dumps(audit(a.database,a.start,a.end),sort_keys=True,allow_nan=False))
