"""A-R2-NEW.001: bounded, private read-only science quality inventory."""
import argparse
import json
import sqlite3
from pathlib import Path
from datetime import datetime, timezone
from contextlib import closing

VERSION = "A-R2-NEW.001"
MAX_TICKS = 200000
DAY_US = 86400 * 1000000

def tick_quality(rows, now_us):
    out = dict(events=0, pre_ack=0, post_ack=0, bid_present=0, ask_present=0,
               same_event_spread=0, crossed=0, invalid_price=0,
               timestamp_plausible=0, timestamp_other=0, source_future=0,
               source_stale_5s=0, source_out_of_order=0, receive_out_of_order=0,
               sequence_gaps=0, receive_gaps_over_60s=0, max_receive_gap_us=0,
               first_received_us=None, last_received_us=None)
    previous = {}
    for session, seq, received, source_ms, state, bid, ask, spread, pre in rows:
        out["events"] += 1
        out["pre_ack" if pre else "post_ack"] += 1
        out["first_received_us"] = min(out["first_received_us"] or received, received)
        out["last_received_us"] = max(out["last_received_us"] or received, received)
        if pre:
            continue
        out["bid_present"] += bid is not None
        out["ask_present"] += ask is not None
        invalid = any(x is not None and x <= 0 for x in (bid, ask))
        crossed = bid is not None and ask is not None and ask < bid
        out["invalid_price"] += invalid
        out["crossed"] += crossed
        out["same_event_spread"] += (not invalid and not crossed and bid is not None
                                     and ask is not None and spread == ask-bid)
        valid_time = state == "plausible_ms" and source_ms is not None
        out["timestamp_plausible" if valid_time else "timestamp_other"] += 1
        if valid_time:
            lag = received - source_ms*1000
            out["source_future"] += lag < 0
            out["source_stale_5s"] += lag > 5000000
        if session in previous:
            prev_seq, prev_recv, prev_src = previous[session]
            out["sequence_gaps"] += max(0, seq-prev_seq-1)
            gap = received-prev_recv
            out["receive_out_of_order"] += gap < 0
            out["receive_gaps_over_60s"] += gap > 60000000
            out["max_receive_gap_us"] = max(out["max_receive_gap_us"],gap)
            if valid_time and prev_src is not None:
                out["source_out_of_order"] += source_ms < prev_src
        previous[session] = (seq, received, source_ms if valid_time else None)
    last = out["last_received_us"]
    out["last_event_age_seconds"] = None if last is None else (now_us-last)/1e6
    out["observed_sessions"] = len(previous)
    return out

def cot_features(points, min_history=26):
    """Chronologically sorted, distinct eligible weekly (net, OI) pairs."""
    if type(min_history) is not int or min_history < 2:
        raise ValueError("history")
    if any(type(n) is not int or type(oi) is not int or oi <= 0 or abs(n)>oi
           for n,oi in points):
        raise ValueError("positions")
    if not points:
        return dict(net=None, change=None, normalized=None, percentile=None)
    net, oi = points[-1]
    prior = [n/o for n,o in points[:-1]]
    value = net/oi
    percentile = None if len(prior)<min_history else (
        100*(sum(x<value for x in prior)+0.5*sum(x==value for x in prior))/len(prior))
    return dict(net=net, change=net-points[-2][0] if len(points)>1 else None,
                normalized=value, percentile=percentile)

def report(path, now=None):
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("timezone required")
    cutoff = now.astimezone(timezone.utc).isoformat(timespec="microseconds")
    end = int(now.timestamp()*1e6)
    with closing(sqlite3.connect(Path(path).resolve(strict=True).as_uri()+"?mode=ro",
                                 uri=True, timeout=3)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        observations = [dict(zip(("source","series","synthetic","rows","instruments",
                     "event_dates","first_event","last_event","first_available","last_available"),r))
                     for r in db.execute("""SELECT source,series,synthetic,count(*),
                     count(distinct instrument),count(distinct event_at),min(event_at),max(event_at),
                     min(available_at),max(available_at) FROM observations
                     WHERE event_at<=? AND available_at<=? AND received_at<=?
                     GROUP BY source,series,synthetic""",(cutoff,)*3)]
        rows=db.execute("""SELECT t.session,t.seq,t.received_us,t.source_ms,t.timestamp_state,
                         t.bid_1e5,t.ask_1e5,t.spread_1e5,t.pre_ack FROM ctrader_ticks t
                         JOIN ctrader_sessions s ON t.session=s.session
                         WHERE s.source='ctrader_fp_live' AND s.instrument='EURUSD'
                         AND t.received_us>? AND t.received_us<=?
                         ORDER BY t.received_us DESC LIMIT ?""",(end-DAY_US,end,MAX_TICKS+1)).fetchall()
        truncated=len(rows)>MAX_TICKS
        rows=rows[:MAX_TICKS]
        rows.sort(key=lambda r:(r[0],r[1]))
        ticks=tick_quality(rows,end)
        return dict(version=VERSION, as_of=cutoff, observations=observations,
                    tick_window_hours=24,tick_sample_truncated=truncated,ticks=ticks,
                    status="descriptive_only", raw_prices_exported=False,
                    source_clock_independently_verified=False,
                    complete_market_coverage=False, trading_edge_validated=False)

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("database")
    args=parser.parse_args()
    print(json.dumps(report(args.database),indent=2,sort_keys=True))
