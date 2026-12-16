"""A-R2-NEW.003: private displayed-liquidity replay, no traded volume."""
import argparse
import bisect
import json
import sqlite3
from contextlib import closing
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from causal_bars import reconstruct, SECOND

VERSION = "A-R2-NEW.003"
MAX_DEPTH = 50000
MAX_SPOT = 200000
MAX_QUOTES = 20000
TTL = 5 * SECOND

def uint(v):
    if type(v) is int:
        n=v
    elif isinstance(v,str) and v.isascii() and v.isdigit() and len(v)<=20:
        n=int(v)
    else:
        raise ValueError("uint")
    if not 0<=n<2**64:
        raise ValueError("uint range")
    return n

def changes(text):
    if len(text)>1024*1024:
        raise ValueError("event size")
    x=json.loads(text)
    if type(x) is not dict or set(x)!={"up","gone"} or any(type(x[k]) is not list for k in x):
        raise ValueError("shape")
    if len(x["up"])+len(x["gone"])>4096:
        raise ValueError("changes cap")
    up={}
    for row in x["up"]:
        if type(row) is not list or len(row)!=4:
            raise ValueError("row")
        i,side,p,n=row
        i,p,n=uint(i),uint(p),uint(n)
        if i in up or side not in ("bid","ask") or not 0<p<=10**10 or not n:
            raise ValueError("quote")
        up[i]=(side,p,n)
    gone=[uint(i) for i in x["gone"]]
    if len(gone)!=len(set(gone)) or set(gone)&up.keys():
        raise ValueError("duplicate or ambiguous")
    return up,gone

def metrics(book):
    levels={s:defaultdict(int) for s in ("bid","ask")}
    for side,p,n in book.values():
        levels[side][p]+=n
    b=sorted(levels["bid"].items(),reverse=True)
    a=sorted(levels["ask"].items())
    out={"bid_levels":len(b),"ask_levels":len(a),"quote_count":len(book),
         "book_spread_1e5":a[0][0]-b[0][0] if a and b else None,
         "imbalance":{},"largest_level_share":{}}
    valid=bool(a and b and b[0][0]<a[0][0])
    out["state"]="observed_partial" if valid else ("empty" if not book else
                  "one_sided" if not a or not b else "crossed_or_locked")
    for k in (1,3,5):
        if valid and len(b)>=k and len(a)>=k:
            bs=sum(n for _,n in b[:k]); ass=sum(n for _,n in a[:k])
            out["imbalance"][str(k)]=(bs-ass)/(bs+ass)
            out["largest_level_share"][str(k)]={"bid":max(n for _,n in b[:k])/bs,
                                                 "ask":max(n for _,n in a[:k])/ass}
        else:
            out["imbalance"][str(k)]=None
            out["largest_level_share"][str(k)]=None
    return out

def replay(rows, started, gap=TTL):
    """One full committed prefix of one session, in local sequence order."""
    book={}; prev=started; seq0=0; unknown_total=0
    for seq,t,raw in rows:
        if type(seq) is not int or seq!=seq0+1 or type(t) is not int or t<prev:
            raise ValueError("sequence/receipt chronology")
        up,gone=changes(raw)
        unknown=sum(i not in book for i in gone)
        if len(book)-len(gone)+unknown+sum(i not in book for i in up)>MAX_QUOTES:
            raise ValueError("book cap")
        # Flow refers to displayed amounts only. Repricing counts old and new sides.
        delta={s:dict(new_id=0,removed_id=0,updated_id=0,repriced_id=0,
                      added_size_1e2=0,removed_size_1e2=0) for s in ("bid","ask")}
        for i in gone:
            old=book.pop(i,None)
            if old:
                s,p,n=old
                delta[s]["removed_id"]+=1; delta[s]["removed_size_1e2"]+=n
        for i,q in up.items():
            s,p,n=q; old=book.get(i)
            if old is None:
                delta[s]["new_id"]+=1; delta[s]["added_size_1e2"]+=n
            elif old[:2]==q[:2]:
                d=n-old[2]; delta[s]["updated_id"]+=1
                delta[s]["added_size_1e2"]+=max(d,0)
                delta[s]["removed_size_1e2"]+=max(-d,0)
            else:
                delta[s]["repriced_id"]+=1
                delta[old[0]]["removed_size_1e2"]+=old[2]
                delta[s]["added_size_1e2"]+=n
            book[i]=q
        unknown_total+=unknown
        m=metrics(book)
        first=seq==1; long_gap=t-prev>gap
        # First batch is a snapshot candidate, not flow; after quiet periods the
        # book is still reconstructed, but flow comparison abstains at that event.
        m.update(received_us=t,seq=seq,first_event=first,gap_over_ttl=long_gap,
                 unknown_deletes=unknown,unknown_deletes_total=unknown_total,
                 flow=None if first or long_gap or unknown_total else delta,
                 eligible=not first and not long_gap and not unknown_total
                          and m["state"]=="observed_partial",
                 snapshot_complete=False)
        yield m
        prev=t;seq0=seq

def spot_samples(rows, ttl=TTL):
    """Attach the oldest actual side clock, never extend its expiry."""
    oldest={}
    for raw, sample in zip(rows,reconstruct(rows,ttl=ttl)):
        _,_,t,src,_,bid,ask,_=raw
        reason=sample[1]
        if reason not in ("valid","missing_or_expired_side"):
            oldest.clear()
        else:
            if bid is not None: oldest["bid"]=min(t,src*1000)
            if ask is not None: oldest["ask"]=min(t,src*1000)
        yield (*sample,min(oldest.values()) if reason=="valid" and len(oldest)==2 else None)

def join_spot(event, times, samples, ttl=TTL):
    t=event["received_us"]
    # No same-receipt timestamp tie; no future, no fallback to older valid sample.
    j=bisect.bisect_left(times,t)
    if j<len(times) and times[j]==t:
        return {"status":"equal_time_ambiguous"}
    if j==0:
        return {"status":"no_prior_spot"}
    st,reason,mid,spread,br,oldest=samples[j-1]
    if t-st>ttl:
        return {"status":"stale_spot"}
    if reason!="valid" or br:
        return {"status":"invalid_latest_spot"}
    if oldest is None or t-oldest>ttl:
        return {"status":"expired_spot_side"}
    return {"status":"matched","age_us":t-st,"oldest_side_age_us":t-oldest,
            "mid2":mid,"spread_1e5":spread}

def ro(path):
    c=sqlite3.connect(Path(path).resolve(strict=True).as_uri()+"?mode=ro",uri=True,timeout=3)
    c.execute("PRAGMA query_only=ON");c.execute("BEGIN")
    return c

def report(root, cutoff=None, hours=4):
    if type(hours) is not int or not 1<=hours<=24:
        raise ValueError("hours")
    cutoff=cutoff if cutoff is not None else int(datetime.now(timezone.utc).timestamp()*SECOND)
    start=cutoff-hours*3600*SECOND
    root=Path(root)
    with closing(ro(root/"data/ctrader-depth.sqlite")) as d:
        ds=d.execute("""SELECT id,started_us,ended_us,state,events,last_received_us FROM sessions
              WHERE synthetic=0 AND source='ctrader_fp_depth' AND instrument='EURUSD'
              AND started_us< ? AND (ended_us IS NULL OR ended_us>=?) ORDER BY started_us""",
              (cutoff,start)).fetchall()
        prefixes=[]
        for ident,begin,end,state,n,last in ds:
            # Always replay from session start, never reconstruct from truncated tail.
            rows=d.execute("SELECT seq,received_us,changes FROM events WHERE session=? AND received_us<? ORDER BY seq LIMIT ?",
                           (ident,cutoff,MAX_DEPTH+1)).fetchall()
            if sum(len(x[1]) for x in prefixes)+len(rows)>MAX_DEPTH:
                raise ValueError("depth prefix cap exceeded")
            if (last is None or last<cutoff) and len(rows)!=n:
                raise ValueError("journal count mismatch")
            prefixes.append(((begin,end,state),rows))
    with closing(ro(root/"data/remura.sqlite")) as c:
        ss=c.execute("""SELECT session,started_us,subscribed_us,ended_us FROM ctrader_sessions
            WHERE source='ctrader_fp_live' AND instrument='EURUSD' AND started_us<?
            AND (ended_us IS NULL OR ended_us>=?) ORDER BY started_us""",(cutoff,start)).fetchall()
        records=[]
        total_spot=0
        for (begin,end,state),rows in prefixes:
            candidates=[s for s in ss if s[2] is not None and s[2]<=begin
                        and (s[3] is None or begin<s[3])]
            match=candidates[0] if len(candidates)==1 else None
            samples=[];times=[]
            if match:
                sid,sbegin,ack,send=match
                stop=min(cutoff,send if send is not None else cutoff)
                q=c.execute("""SELECT session,seq,received_us,source_ms,timestamp_state,
                    bid_1e5,ask_1e5,pre_ack FROM ctrader_ticks
                    WHERE session=? AND received_us<? ORDER BY seq LIMIT ?""",
                    (sid,stop,MAX_SPOT+1)).fetchall()
                total_spot+=len(q)
                if total_spot>MAX_SPOT:
                    raise ValueError("spot prefix cap exceeded")
                samples=list(spot_samples(q));times=[x[0] for x in samples]
                if times!=sorted(times):
                    match=None; samples=[];times=[]
            for e in replay(rows,begin):
                t=e["received_us"]
                if not start<=t<cutoff:
                    continue
                # Association by unique session interval only, not a shared connection ID.
                if not match or (match[3] is not None and t>=match[3]) or (end is not None and t>=end):
                    e["spot"]={"status":"session_unmatched"}
                else:
                    e["spot"]=join_spot(e,times,samples)
                e["session_start_us"]=begin
                records.append(e)
    return dict(version=VERSION,cutoff_us=cutoff,start_us=start,ttl_us=TTL,
                sessions=len(prefixes),records=records,spot_association="unique_time_interval_not_connection_id",
                exact_online_availability_proven=False,global_book=False,traded_volume=False,edge_validated=False)

def summary(r):
    rows=r["records"]
    counts=Counter(x["state"] for x in rows)
    joins=Counter(x["spot"]["status"] for x in rows)
    eligible=[x for x in rows if x["eligible"] and x["spot"]["status"]=="matched"]
    kstats={}
    for k in ("1","3","5"):
        vals=[x["imbalance"][k] for x in eligible if x["imbalance"][k] is not None]
        kstats[k]={"samples":len(vals),"bid_dominant":sum(v>0 for v in vals),
                   "ask_dominant":sum(v<0 for v in vals),"balanced":sum(v==0 for v in vals)}
    flow=[x["flow"] for x in rows if x["flow"] is not None]
    flow_counts={s:{k:sum(f[s][k] for f in flow) for k in
                 ("new_id","removed_id","updated_id","repriced_id")} for s in ("bid","ask")}
    return {**{k:v for k,v in r.items() if k!="records"},
            "events":len(rows),"states":dict(counts),"joins":dict(joins),
            "eligible_joined":len(eligible),"gap_events":sum(x["gap_over_ttl"] for x in rows),
            "unknown_deletes":sum(x["unknown_deletes"] for x in rows),
            "flow_events":len(flow),"flow_counts":flow_counts,"imbalance":kstats}

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("root");p.add_argument("--hours",type=int,default=4)
    a=p.parse_args();print(json.dumps(summary(report(a.root,hours=a.hours)),indent=2))
