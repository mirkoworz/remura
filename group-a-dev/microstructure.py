"""A-R2-NEW.004: bounded receipt-clock microstructure features, no outcomes."""
import argparse, json, math, statistics
from collections import defaultdict, Counter
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from depth_science import ro, spot_samples, changes, TTL, SECOND

MINUTE=60*SECOND
VERSION="A-R2-NEW.004"
MAX_ROWS=200000
PERIODS=(1,5,15,60)
MIN_COVERAGE=.8

def union_us(intervals):
    total=0; last=None
    for a,b in sorted(intervals):
        if b<=a:continue
        if last is None or a>=last:total+=b-a
        elif b>last:total+=b-last
        last=b if last is None else max(last,b)
    return total

def spot_frame(rows,start,end):
    # rows: (session,seq,received,source,state,bid,ask,pre_ack)
    # Validity coverage is conservative: no extrapolation beyond last observation.
    by=defaultdict(list)
    for r in rows:by[r[0]].append(r)
    events=pre=valid=path=net=edges=0
    mids=[]; spreads=[]; intervals=[]; persistence=[]; session_count=0; breaks=0
    for rr in by.values():
        samples=list(spot_samples(rr))
        inside=[i for i,x in enumerate(samples) if start<=x[0]<end]
        if inside:session_count+=1
        for i in inside:
            t,reason,m,s,br,old=samples[i]
            breaks+=int(br)
            pre+=int(rr[i][-1]!=0)
            events+=int(rr[i][-1]==0)
            if reason!="valid" or old is None:continue
            valid+=1;mids.append(m);spreads.append(s)
            if i+1<len(samples):
                nxt=samples[i+1]
                # Only use a next observation before close; do not extend coverage using future arrivals.
                if nxt[0]<end and nxt[0]>=t and not nxt[4]:
                    stop=min(nxt[0],old+TTL)
                    if stop>t:intervals.append((max(t,start),stop))
            if i==0:continue
            pt,pr,pm,ps,pb,po=samples[i-1]
            if pt<start or pr!="valid" or po is None or br or not pt<t<=po+TTL:
                continue
            d=m-pm;path+=abs(d);net+=d;edges+=1
            if m==pm and s==ps:persistence.append(t-pt)
    coverage=union_us(intervals)/(end-start)
    # Multiple sessions or incomplete validity preclude outcome-like interpretation.
    eligible=session_count==1 and breaks==0 and coverage>=MIN_COVERAGE and edges>0
    return dict(events=events,pre_ack=pre,valid=valid,sessions=session_count,
                coverage=coverage,eligible=eligible,discontinuities=breaks,connected_edges=edges,
                tick_rate=events/((end-start)/SECOND) if events else None,
                midpoint_range_pips=(max(mids)-min(mids))/20 if mids else None,
                path_pips=path/20 if edges else None,
                net_segments_pips=net/20 if edges else None,
                efficiency=abs(net)/path if path else None,
                updates_per_path_pip=events/(path/20) if path and eligible else None,
                flat_observed=bool(edges and path==0),
                mean_spread_pips=statistics.mean(spreads)/10 if spreads else None,
                spread_range_pips=(max(spreads)-min(spreads))/10 if spreads else None,
                unchanged_pair_intervals=len(persistence),
                unchanged_pair_seconds=sum(persistence)/SECOND)

def depth_frame(rows,start,end):
    events=nonempty=ups=deletes=breaks=0; ts=[];sessions=set();previous={}
    for ident,seq,t,raw in rows:
        if not start<=t<end:continue
        u,g=changes(raw);events+=1
        nonempty+=bool(u or g);ups+=len(u);deletes+=len(g)
        if ident in previous and (seq!=previous[ident][0]+1 or t<previous[ident][1]):breaks+=1
        previous[ident]=(seq,t)
        sessions.add(ident);ts.append(t)
    ts.sort()
    max_gap=max([b-a for a,b in zip([start]+ts,ts+[end])]) if ts else end-start
    # coverage of messages, not a reconstruction of current book or complete market.
    return dict(events=events,nonempty=nonempty,up_entries=ups,delete_entries=deletes,
                sessions=len(sessions),discontinuities=breaks,max_gap_seconds=max_gap/SECOND,
                eligible=len(sessions)==1 and breaks==0 and len(ts)>=2 and max_gap<=10*SECOND)

def pearson(x,y):
    if len(x)!=len(y) or len(x)<3 or len(set(x))<2 or len(set(y))<2:return None
    return statistics.correlation(x,y)

def frames(spot,depth,start,end,m):
    width=m*MINUTE
    if m not in PERIODS or start%width or end%width or start>=end:raise ValueError("aligned window")
    # Assign warmup and in-window rows by receipt bucket. At most one minute of
    # pre-window spot context, never a full-session replay.
    sb=defaultdict(list);db=defaultdict(list)
    for r in spot:sb[r[2]//width*width].append(r)
    for r in depth:db[r[2]//width*width].append(r)
    out=[];previous=None
    for a in range(start,end,width):
        prior=[r for r in sb[a-width] if r[2]>=a-MINUTE]
        s=spot_frame(prior+sb[a],a,a+width)
        d=depth_frame(db[a],a,a+width)
        s["tick_rate_ratio_prior"]=s["tick_rate"]/previous["tick_rate"] if (
            previous and previous["eligible"] and s["eligible"] and previous["tick_rate"] and s["tick_rate"]) else None
        s["spread_change_prior_pips"]=s["mean_spread_pips"]-previous["mean_spread_pips"] if (
            previous and previous["eligible"] and s["eligible"]) else None
        out.append(dict(start_us=a,end_us=a+width,spot=s,depth=d))
        previous=s
    return out

def report(root,cutoff=None,hours=4):
    if not 1<=hours<=24:raise ValueError("hours")
    cutoff=cutoff if cutoff is not None else int(datetime.now(timezone.utc).timestamp()*SECOND)
    # all frames same whole-hour study interval, no open candle.
    end=cutoff//(60*MINUTE)*(60*MINUTE)
    start=end-hours*60*MINUTE
    p=Path(root)
    with closing(ro(p/"data/remura.sqlite")) as c:
        spot=c.execute("""SELECT t.session,t.seq,t.received_us,t.source_ms,t.timestamp_state,
            t.bid_1e5,t.ask_1e5,t.pre_ack FROM ctrader_ticks t JOIN ctrader_sessions s ON t.session=s.session
            WHERE s.source='ctrader_fp_live' AND s.instrument='EURUSD' AND t.received_us>=?
            AND t.received_us<? ORDER BY t.session,t.seq LIMIT ?""",(start-MINUTE,end,MAX_ROWS+1)).fetchall()
    with closing(ro(p/"data/ctrader-depth.sqlite")) as c:
        depth=c.execute("""SELECT e.session,e.seq,e.received_us,e.changes FROM events e JOIN sessions s ON s.id=e.session
            WHERE s.synthetic=0 AND s.source='ctrader_fp_depth' AND s.instrument='EURUSD'
            AND e.received_us>=? AND e.received_us<? ORDER BY e.received_us,e.session,e.seq LIMIT ?""",
            (start,end,MAX_ROWS+1)).fetchall()
    if max(len(spot),len(depth))>MAX_ROWS:raise ValueError("row cap; reduce window")
    return dict(version=VERSION,start_us=start,end_us=end,cutoff_us=cutoff,
                frames={str(m):frames(spot,depth,start,end,m) for m in PERIODS},
                ttl_us=TTL,min_coverage=MIN_COVERAGE,online_availability_proven=False,
                traded_volume=False,edge_validated=False)

def summary(r):
    out={k:v for k,v in r.items() if k!="frames"};out["frames"]={}
    for m,rs in r["frames"].items():
        s=[x["spot"] for x in rs];d=[x["depth"] for x in rs]
        paired=[x for x in rs if x["spot"]["eligible"] and x["depth"]["eligible"]]
        out["frames"][m]=dict(windows=len(rs),spot_with_events=sum(x["events"]>0 for x in s),
            spot_eligible=sum(x["eligible"] for x in s),depth_eligible=sum(x["eligible"] for x in d),
            paired=len(paired),spot_events=sum(x["events"] for x in s),
            depth_events=sum(x["events"] for x in d),
            count_correlation=pearson([x["spot"]["events"] for x in paired],[x["depth"]["nonempty"] for x in paired]),
            acceleration_available=sum(x["tick_rate_ratio_prior"] is not None for x in s),
            effort_available=sum(x["updates_per_path_pip"] is not None for x in s),
            median_coverage=statistics.median(x["coverage"] for x in s))
    return out

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("root");p.add_argument("--hours",type=int,default=4)
    a=p.parse_args();print(json.dumps(summary(report(a.root,hours=a.hours)),indent=2))
