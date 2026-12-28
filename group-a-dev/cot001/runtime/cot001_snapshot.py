"""Read-only, same-transaction candidate adapter. No scheduler or production CLI."""
import sqlite3
from pathlib import Path
from contextlib import closing
from cot001_science import canonical, stamp
from cot001_price_audit import times, MAX_ROWS_DAY, SECOND, SOURCE, INSTRUMENT
from cot001_calendar import ROME
from cot001_capture import capture_payload, now_us

MAX_COT=10000
SERIES=("cot_categories_tff_v1","cot_tff")
FILTER="source='cftc' AND synthetic=0 AND instrument='099741' AND series IN (?,?)"
PRICE_SQL="""SELECT t.session,t.seq,t.received_us,t.source_timestamp_raw,t.source_ms,
t.timestamp_state,t.bid_1e5,t.ask_1e5,t.spread_1e5,t.pre_ack,
s.started_us,s.subscribed_us,s.ended_us
FROM ctrader_ticks t JOIN ctrader_sessions s ON t.session=s.session
WHERE s.source=? AND s.instrument=? AND t.received_us>=? AND t.received_us<=?
ORDER BY t.received_us,t.session,t.seq LIMIT ?"""

def connect(path):
    c=sqlite3.connect(Path(path).resolve(strict=True).as_uri()+"?mode=ro",uri=True,timeout=0.1)
    c.execute("PRAGMA query_only=ON")
    return c

def prices(db,d,pre):
    a,b,c=times(d)
    rows=db.execute(PRICE_SQL,(SOURCE,INSTRUMENT,a-10*SECOND,b-1 if pre else c+6*SECOND,MAX_ROWS_DAY+1)).fetchall()
    if len(rows)>MAX_ROWS_DAY:raise ValueError("quote_row_cap")
    return rows

def cot(db,t):
    # All metadata, including ineligible rows, checked for canonical representation.
    for n,row in enumerate(db.execute("SELECT event_at,available_at,received_at FROM observations WHERE "+FILTER+" LIMIT ?",(*SERIES,MAX_COT+1)),1):
        if n>MAX_COT:raise ValueError("cot_inventory_cap")
        for value in row:canonical(value)
    cutoff=stamp(t)
    sql=("SELECT series,instrument,event_at,available_at,received_at,revision,payload FROM observations WHERE "
         +FILTER+" AND event_at<? AND available_at<? AND received_at<?"
         +" ORDER BY series,instrument,event_at,revision LIMIT ?")
    rows=db.execute(sql,(*SERIES,cutoff,cutoff,cutoff,MAX_COT+1)).fetchall()
    if len(rows)>MAX_COT:raise ValueError("cot_row_cap")
    return rows

def snapshot_candidate(path,cal,slot,calendar_verified):
    """Actual snapshot only at t..t+1s. Caller must durably seal by t+1s.
    SQLite pins on first read, not on BEGIN. Read both datasets in same transaction.
    This adapter is intentionally not invoked against live DB during synthetic QA.
    """
    day=slot["decision_utc"].astimezone(ROME).date()
    _,b,_=times(day)
    with closing(connect(path)) as db:
        started=now_us()
        if not b<=started<=b+SECOND:raise ValueError("snapshot_outside_window")
        db.execute("BEGIN")
        p=prices(db,day,True)
        rows=cot(db,slot["decision_utc"])
        qa=slot["phase"]=="feasibility"
        payload=capture_payload(p,rows,cal,slot,calendar_verified,qa)
        if now_us()>b+SECOND:raise ValueError("snapshot_too_late")
        return payload,started
