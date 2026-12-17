"""A-R2-NEW.006: receipt-clock M15 common feature population, no real outcomes."""
import argparse,json,math,sqlite3
from collections import defaultdict,Counter
from contextlib import closing
from datetime import datetime,timezone,time,timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
from depth_science import spot_samples,ro,TTL,SECOND
from microstructure import spot_frame
from cot_science import select_asof,features,utc

VERSION="A-R2-NEW.006"
WIDTH=900*SECOND
MAX_ROWS=200000
FREEZE="2026-12-18T00:00:00+00:00"
EPOCH=datetime(1970,1,1,tzinfo=timezone.utc)
def dt(us):return EPOCH+timedelta(microseconds=us)
def us(d):return (utc(d)-EPOCH)//timedelta(microseconds=1)

def sessions(t):
    x=dt(t)
    return {name:local.weekday()<5 and lo<=local.hour<hi
            for name,zone,lo,hi in (
            ("tokyo","Asia/Tokyo",9,18),("london","Europe/London",8,17),
            ("new_york","America/New_York",8,17))
            for local in [x.astimezone(ZoneInfo(zone))]}

def cot_at(rows,t):
    # Strictly earlier than decision, including receipt. 1us avoids equality.
    cutoff=dt(t-1)
    group=select_asof(rows,cutoff).get(("cot_tff","099741"),[])
    m=features(group,cutoff)
    if not m or not m["weekly_comparison"] or m["report_age_days"]>14:
        return None
    a=m["categories"]["asset_manager"];l=m["categories"]["leveraged_money"]
    return dict(report_date=m["report_date"],revision=m["revision"],
                available_at=m["available_at"],received_at=m["received_at"],
                asset_net_oi=a["net_oi"],leveraged_net_oi=l["net_oi"],
                asset_delta_pp=a["delta_net_oi_pp"],leveraged_delta_pp=l["delta_net_oi_pp"],
                oi_delta_pct=m["delta_oi_pct"],asset_percentile_26=a["percentile_26"],
                leveraged_percentile_26=l["percentile_26"])

def window(rows,a,b):
    # Only observations strictly before close. Warmup from preceding minute.
    rr=[r for r in rows if a-60*SECOND<=r[2]<b]
    m=spot_frame(rr,a,b)
    ids={r[0] for r in rr if r[2]>=a}
    if len(ids)!=1 or not m["eligible"]:
        return None,m,"coverage_or_session"
    sid=next(iter(ids));r1=[r for r in rr if r[0]==sid]
    samples=[x for x in spot_samples(r1) if a<=x[0]<b]
    if not samples:return None,m,"no_samples"
    first,last=samples[0],samples[-1]
    # Endpoints must themselves be valid, untied, near both boundaries.
    if (first[1]!="valid" or last[1]!="valid" or first[0]-a>TTL or
        last[5] is None or b-last[5]>TTL or len(samples)<2 or
        samples[1][0]==first[0] or samples[-2][0]==last[0]):
        return None,m,"boundary_quote"
    mids=[x[2] for x in samples if x[1]=="valid"]
    price=dict(return_pips=(last[2]-first[2])/20,range_pips=(max(mids)-min(mids))/20,
               close_mid2=last[2],open_mid2=first[2])
    return price,m,"ok"

def build(spot,cot,start,end):
    buckets=defaultdict(list)
    for r in spot:buckets[r[2]//WIDTH*WIDTH].append(r)
    result=[];prev=None;cache={}
    # cache uses only timestamps at which input eligibility changes; age changes daily.
    gates=sorted({max(us(r[i]) for i in (2,3,4)) for r in cot})
    import bisect
    for a in range(start,end,WIDTH):
        b=a+WIDTH
        price,m,status=window(buckets[a-WIDTH]+buckets[a],a,b)
        key=(bisect.bisect_left(gates,b),dt(b-1).date())
        if key not in cache:cache[key]=cot_at(cot,b)
        c=cache[key]
        micro=None
        if price is not None and prev is not None and prev["end_us"]==a and prev["price"] is not None:
            pm=prev["spot_diagnostic"]
            # no ratio across a reconnection, even if both individual windows qualify
            ids={r[0] for r in buckets[a]};pids={r[0] for r in buckets[a-WIDTH]}
            if ids==pids and len(ids)==1 and m["efficiency"] is not None and pm["tick_rate"]>0:
                micro=dict(tick_rate=m["tick_rate"],tick_ratio=m["tick_rate"]/pm["tick_rate"],
                           mean_spread=m["mean_spread_pips"],spread_delta=m["mean_spread_pips"]-pm["mean_spread_pips"],
                           efficiency=m["efficiency"],path_pips=m["path_pips"],
                           unchanged_seconds=m["unchanged_pair_seconds"])
        common=price is not None and micro is not None and c is not None
        row=dict(end_us=b,start_us=a,utc_day=dt(b).date().isoformat(),
                 session_flags=sessions(b),price=price,micro=micro,cot=c,
                 spot_diagnostic=m,price_status=status,common=common,
                 prospective=b>=us(FREEZE))
        result.append(row);prev=row
    return result

def quote_cost(entry,exit,commission_pips=.7,slippage_per_side=.2):
    """Pure scenario helper; bid/ask integer 1e5 EURUSD. Not actual fills."""
    if (any(type(v) is not int or v<=0 for v in (*entry,*exit)) or
        entry[0]>entry[1] or exit[0]>exit[1] or
        any(not math.isfinite(v) or v<0 for v in (commission_pips,slippage_per_side))):
        raise ValueError("quote/cost")
    cost=commission_pips+2*slippage_per_side
    return {"long_net_pips":(exit[0]-entry[1])/10-cost,
            "short_net_pips":(entry[0]-exit[1])/10-cost}

def folds(days,train=60,test=10,embargo=1):
    """Rolling complete UTC-day groups, one day embargo; caller must purge labels."""
    days=sorted(set(days))
    if train<1 or test<1 or embargo<1:raise ValueError("fold")
    for i in range(train+embargo,len(days)-test+1,test):
        yield dict(train=days[i-embargo-train:i-embargo],embargo=days[i-embargo:i],test=days[i:i+test])

def report(root,cutoff=None,hours=48):
    if type(hours) is not int or not 1<=hours<=48:raise ValueError("hours")
    cutoff=cutoff or us(datetime.now(timezone.utc));end=cutoff//WIDTH*WIDTH
    start=end-hours*3600*SECOND
    with closing(ro(Path(root)/"data/remura.sqlite")) as c:
        spot=c.execute("""SELECT t.session,t.seq,t.received_us,t.source_ms,t.timestamp_state,
            t.bid_1e5,t.ask_1e5,t.pre_ack FROM ctrader_ticks t JOIN ctrader_sessions s ON t.session=s.session
            WHERE s.source='ctrader_fp_live' AND s.instrument='EURUSD' AND t.received_us>=?
            AND t.received_us<? ORDER BY t.session,t.seq LIMIT ?""",(start-60*SECOND,end,MAX_ROWS+1)).fetchall()
        cot=c.execute("""SELECT instrument,series,event_at,available_at,received_at,revision,payload FROM observations
            WHERE source='cftc' AND synthetic=0 AND series='cot_tff' AND instrument='099741'
            LIMIT 50001""").fetchall()
        counts=c.execute("select source,series,synthetic,count(*) from observations group by 1,2,3").fetchall()
        live=c.execute("select count(*) from ctrader_ticks").fetchone()[0]
        hist=c.execute("select count(*) from ctrader_history_ticks").fetchone()[0]
    if len(spot)>MAX_ROWS or len(cot)>50000:raise ValueError("bounded inventory exceeded")
    rows=build(spot,cot,start,end)
    return dict(version=VERSION,start_us=start,end_us=end,cutoff_us=cutoff,rows=rows,
                live_inventory=live,history_inventory=hist,observation_inventory=counts,
                spot_rows=len(spot),cot_rows=len(cot),freeze=FREEZE,
                labels_generated=False,edge_validated=False,online_availability_proven=False)

def summary(r):
    rows=r["rows"];common=[x for x in rows if x["common"]]
    return {**{k:v for k,v in r.items() if k!="rows"},
            "windows":len(rows),"price_eligible":sum(x["price"] is not None for x in rows),
            "micro_eligible":sum(x["micro"] is not None for x in rows),
            "cot_eligible":sum(x["cot"] is not None for x in rows),
            "common":len(common),"common_days":len({x["utc_day"] for x in common}),
            "common_cot_dates":len({x["cot"]["report_date"] for x in common}),
            "common_percentile_ready":sum(x["cot"]["asset_percentile_26"] is not None and x["cot"]["leveraged_percentile_26"] is not None for x in common),
            "prospective_common":sum(x["prospective"] for x in common),
            "price_status":dict(Counter(x["price_status"] for x in rows))}

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("root");p.add_argument("--hours",type=int,default=48)
    a=p.parse_args();print(json.dumps(summary(report(a.root,hours=a.hours)),indent=2))
