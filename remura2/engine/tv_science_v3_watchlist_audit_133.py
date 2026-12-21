"""R2-NEW.133 read-only M5 continuity over an explicit receipt window.
Exact feeds remain independent; missing interior bars are candidates, not proven losses.
No exchange calendar/session inference; newest and oldest boundary are not counted as gaps.
"""
import argparse,json,statistics,time
from collections import Counter,defaultdict
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
from collectors.tv_watchlist_131 import WATCHLIST,PRODUCTION_COHORT
from collectors.tradingview_science_v3 import SCHEMA
from engine.tv_science_v3_storage_view import view

VERSION="R2-NEW.133"
DB=Path("/srv/remura2/private/tv-v3-production-real.sqlite")
BAR=300000
DAY=86400000
MAX_ROWS=20000
Z=ZoneInfo("Europe/Rome")

def market_id(symbol):
    if symbol not in PRODUCTION_COHORT:raise ValueError("unapproved feed")
    suffix=symbol.split(":",1)[1]
    return suffix if suffix=="QQQ" or PRODUCTION_COHORT[symbol]==("futures",) else symbol

def feed_class(symbol):
    if symbol not in PRODUCTION_COHORT:raise ValueError("unapproved feed")
    return "delayed" if symbol.split(":",1)[0].endswith("_DL") else "alternate_venue" if symbol=="BATS:QQQ" else "not_certified_realtime"

def iso(ms):return datetime.fromtimestamp(ms/1000,Z).isoformat(timespec="seconds")
def summarize(rows, start_us, end_us):
    if not 0<end_us-start_us<=DAY*1000:raise ValueError("window must be at most 24 hours")
    if len(rows)>MAX_ROWS:raise ValueError("window row bound exceeded")
    by=defaultdict(list)
    for symbol,close,received,sent,n,conflict,schema,config in rows:
        if not start_us<=received<end_us:raise ValueError("receipt outside window")
        market_id(symbol)
        by[symbol].append((close,received,sent,n,conflict,schema,config))
    feeds=[]
    for symbol,r in sorted(by.items()):
        closes=sorted({x[0] for x in r})
        gaps=[];other=[]
        for a,b in zip(closes,closes[1:]):
            if b-a>BAR and (b-a)%BAR==0:
                gaps.append({"after":iso(a),"before":iso(b),"candidate_missing_bars":(b-a)//BAR-1})
            elif b-a!=BAR:other.append({"after":iso(a),"before":iso(b),"delta_ms":b-a})
        lags=[x[1]//1000-x[0] for x in r]
        transfer=[x[1]//1000-x[2] for x in r if x[2] is not None]
        feeds.append({"symbol":symbol,"market":market_id(symbol),"feed_class":feed_class(symbol),
          "packets":len(r),"unique_closes":len(closes),"extra_same_close":len(r)-len(closes),
          "full_schema_packets":sum(x[5]==SCHEMA for x in r),"non_full_schema_packets":sum(x[5]!=SCHEMA for x in r),
          "full_schema_unique_closes":len({x[0] for x in r if x[5]==SCHEMA}),
          "first_close":iso(closes[0]),"last_close":iso(closes[-1]),"last_receipt":iso(max(x[1] for x in r)//1000),
          "receipt_age_ms":(end_us-max(x[1] for x in r))//1000,
          "stale_candidate":end_us-max(x[1] for x in r)>2*BAR*1000,
          "interior_gap_candidates":gaps,"candidate_missing_bars":sum(g["candidate_missing_bars"] for g in gaps),
          "non_m5_transitions":other,"close_to_edge_ms":{"min":min(lags),"median":statistics.median(lags),"max":max(lags)},
          "sent_to_edge_ms":{"min":min(transfer),"median":statistics.median(transfer),"max":max(transfer)} if transfer else None,
          "raw_bytes":sum(x[3] for x in r),"conflicts":sum(x[4] for x in r),"schemas":dict(Counter(x[5] for x in r)),
          "configuration_count":len({x[6] for x in r if x[6]})})
    expected={market_id(s) for s in WATCHLIST}
    seen={x["market"] for x in feeds}
    return {"version":VERSION,"window_start":iso(start_us//1000),"window_end":iso(end_us//1000),
      "markets_expected":len(expected),"markets_seen":len(seen),"missing_markets":sorted(expected-seen),
      "exact_feeds_seen":len(feeds),"packets":len(rows),
      "stale_candidates":[x["symbol"] for x in feeds if x["stale_candidate"]],"unique_feed_closes":sum(x["unique_closes"] for x in feeds),
      "candidate_missing_bars":sum(x["candidate_missing_bars"] for x in feeds),
      "conflicts":sum(x["conflicts"] for x in feeds),"raw_bytes":sum(x["raw_bytes"] for x in feeds),
      "full_schema_packets":sum(x["full_schema_packets"] for x in feeds),
      "non_full_schema_packets":sum(x["non_full_schema_packets"] for x in feeds),
      "max_m5_packets_day":len(expected)*288,
      "raw_projection_bytes_day":round(sum(x["raw_bytes"] for x in feeds)/len(rows)*len(expected)*288) if rows else None,
      "feeds":feeds,"note":"Observed interior close gaps only; closures and no-tick bars may be legitimate. No boundary completeness or realtime certification. Diagnostic packets count as observed deliveries, not full schema bars. Daily projection assumes one packet per market per M5 all day; no quota certification. Lag is receipt minus source close; transfer is receipt minus script sent clock."}

def report(path,start_us,end_us):
    if not 0<end_us-start_us<=DAY*1000:raise ValueError("window must be at most 24 hours")
    rows=[]
    with view(path) as (c,_):
        # The transfer contract admits reception within 24h of source close.
        # Use the per-symbol close index rather than scanning the entire ledger.
        for symbol in PRODUCTION_COHORT:
            rows.extend(c.execute("""SELECT symbol,close_ms,received_us,sent_ms,raw_bytes,identity_conflict,schema_name,config_sha256
              FROM packets WHERE symbol=? AND close_ms>=? AND close_ms<=? AND received_us>=? AND received_us<?
              ORDER BY close_ms LIMIT ?""",(symbol,start_us//1000-DAY,end_us//1000+DAY,start_us,end_us,MAX_ROWS-len(rows)+1)).fetchall())
            if len(rows)>MAX_ROWS:raise ValueError("window row bound exceeded")
    return summarize(rows,start_us,end_us)

def parse(s):
    d=datetime.fromisoformat(s)
    if d.tzinfo is None:raise ValueError("timezone required")
    return int(d.timestamp()*1000000)
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db",type=Path,default=DB)
    p.add_argument("--since",required=True,type=parse)
    p.add_argument("--until",type=parse,default=None)
    a=p.parse_args()
    print(json.dumps(report(a.db,a.since,a.until if a.until is not None else time.time_ns()//1000),sort_keys=True))
if __name__=="__main__":main()
