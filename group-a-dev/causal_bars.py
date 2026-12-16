"""A-R2-NEW.002 — private receipt-clock quote-event bars, stdlib only."""
import argparse
import json
import sqlite3
from pathlib import Path
from contextlib import closing
from datetime import datetime, timezone

VERSION = "A-R2-NEW.002"
SECOND = 1000000
MINUTE = 60 * SECOND
PERIODS = (1, 5, 15, 60)
MAX_ROWS = 200000
DEFAULT_TTL = 5 * SECOND
DEFAULT_GAP = 60 * SECOND

def reconstruct(rows, ttl=DEFAULT_TTL, gap=DEFAULT_GAP):
    """Ordered (session,seq,received_us,source_ms,state,bid,ask,pre_ack).
    Yield one diagnostic record per observed event, not per trade."""
    if ttl <= 0 or gap < ttl:
        raise ValueError("ttl/gap")
    session = last_seq = last_t = last_src = None
    bid = ask = None
    for s, seq, t, src, state, b, a, pre in rows:
        switch = s != session
        broken = not switch and (seq != last_seq+1 or t < last_t or t-last_t > gap)
        if switch or broken:
            bid = ask = None
            last_src = None
        first = switch
        valid = (state == "plausible_ms" and src is not None
                 and 0 <= t-src*1000 <= ttl
                 and (last_src is None or src >= last_src)
                 and all(v is None or type(v) is int and v > 0 for v in (b,a)))
        reason = "valid"
        if pre or first or broken or not valid:
            reason = ("pre_ack" if pre else "session_start" if first else
                      "gap_or_sequence" if broken else "invalid_or_stale_source")
            bid = ask = None
            last_src = None
        else:
            if b is not None:
                bid = (b, t, src*1000)
            if a is not None:
                ask = (a, t, src*1000)
            last_src = src
            if (bid is None or ask is None or
                t-min(bid[1],ask[1],bid[2],ask[2]) > ttl):
                reason = "missing_or_expired_side"
            elif bid[0] > ask[0]:
                reason = "crossed"
                bid = ask = None
        mid2 = bid[0]+ask[0] if reason == "valid" else None
        spread = ask[0]-bid[0] if reason == "valid" else None
        yield (t, reason, mid2, spread, switch or broken)
        session,last_seq,last_t = s,seq,t

def aggregate(rows, start, end, minutes):
    """Half-open fixed UTC buckets; no invented prices or empty-bar fills."""
    width = minutes*MINUTE
    if minutes not in PERIODS or start % width or end % width or start >= end:
        raise ValueError("aligned interval")
    bars = [{"start_us":t,"end_us":t+width,"events":0,"valid_samples":0,
             "discontinuities":0,"reasons":{},"mid2_ohlc":None,
             "spread_sum_1e5":0,"spread_max_1e5":None,
             "first_valid_us":None,"last_valid_us":None}
            for t in range(start,end,width)]
    for t,reason,mid,spread,break_flag in rows:
        if not start <= t < end:
            continue
        bar = bars[(t-start)//width]
        bar["events"] += 1
        bar["discontinuities"] += int(break_flag)
        if reason != "valid":
            bar["reasons"][reason] = bar["reasons"].get(reason,0)+1
            continue
        bar["valid_samples"] += 1
        if bar["mid2_ohlc"] is None:
            bar["mid2_ohlc"] = [mid,mid,mid,mid]
            bar["first_valid_us"] = t
        else:
            o,h,l,c = bar["mid2_ohlc"]
            bar["mid2_ohlc"] = [o,max(h,mid),min(l,mid),mid]
        bar["last_valid_us"] = t
        bar["spread_sum_1e5"] += spread
        bar["spread_max_1e5"] = max(bar["spread_max_1e5"] or 0,spread)
    for bar in bars:
        n = bar["valid_samples"]
        bar["spread_mean_1e5"] = bar.pop("spread_sum_1e5")/n if n else None
        bar["status"] = ("no_events" if not bar["events"] else "no_valid_quotes"
                         if not n else "partial_observed")
        bar["coverage_proven"] = False
    return bars

def read_bars(path, now_us=None, hours=24, ttl=DEFAULT_TTL, gap=DEFAULT_GAP):
    if not 1 <= hours <= 24:
        raise ValueError("hours")
    now_us = now_us if now_us is not None else int(datetime.now(timezone.utc).timestamp()*SECOND)
    # Start on hour boundary; only closed bars for each resolution.
    start = now_us//(60*MINUTE)*(60*MINUTE)-hours*60*MINUTE
    with closing(sqlite3.connect(Path(path).resolve(strict=True).as_uri()+"?mode=ro",
                                 uri=True,timeout=3)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        rows = db.execute("""SELECT t.session,t.seq,t.received_us,t.source_ms,
            t.timestamp_state,t.bid_1e5,t.ask_1e5,t.pre_ack
            FROM ctrader_ticks t JOIN ctrader_sessions s ON t.session=s.session
            WHERE s.source='ctrader_fp_live' AND s.instrument='EURUSD'
            AND t.received_us>=? AND t.received_us<?
            ORDER BY t.received_us,t.session,t.seq LIMIT ?""",
            (start,now_us,MAX_ROWS+1)).fetchall()
        if len(rows)>MAX_ROWS:
            raise ValueError("row cap exceeded; reduce hours")
    samples=list(reconstruct(rows,ttl,gap))
    bars={}
    for m in PERIODS:
        end=now_us//(m*MINUTE)*(m*MINUTE)
        bars[str(m)]=aggregate(samples,start,end,m)
    return dict(version=VERSION,cutoff_us=now_us,window_start_us=start,
                ttl_us=ttl,gap_us=gap,rows=len(rows),bars=bars,
                exact_online_availability_proven=False,
                traded_volume_available=False,edge_validated=False)

def summary(result):
    out={k:v for k,v in result.items() if k!="bars"}
    out["frames"]={}
    for m,bars in result["bars"].items():
        reasons={}
        for b in bars:
            for k,v in b["reasons"].items():
                reasons[k]=reasons.get(k,0)+v
        out["frames"][m] = dict(closed=len(bars),
            with_quotes=sum(b["valid_samples"]>0 for b in bars),
            empty=sum(b["events"]==0 for b in bars),
            without_valid_quotes=sum(b["events"]>0 and b["valid_samples"]==0 for b in bars),
            events=sum(b["events"] for b in bars),
            valid_samples=sum(b["valid_samples"] for b in bars),
            discontinuities=sum(b["discontinuities"] for b in bars),reasons=reasons)
    return out

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("database")
    p.add_argument("--hours",type=int,default=24)
    p.add_argument("--ttl-seconds",type=int,default=5)
    args=p.parse_args()
    print(json.dumps(summary(read_bars(args.database,hours=args.hours,
          ttl=args.ttl_seconds*SECOND)),indent=2,sort_keys=True))
