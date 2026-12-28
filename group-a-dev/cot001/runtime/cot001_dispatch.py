"""COT-001 production dispatcher: no sign, no PnL, no broker/order endpoint."""
from contextlib import closing
from datetime import date,timedelta
from pathlib import Path
import time
from cot001_calendar import ROME
from cot001_price_audit import times,SECOND
import cot001_capture as cap
import cot001_snapshot as snap
import cot001_records as rec

QA_START=date(2027,1,4)
QA_END=date(2027,1,29)
LAST=date(2027,12,30)

def planned_on(slots,day):
    s=[x for x in slots if x["roster_status"]=="planned" and x["decision_utc"].astimezone(ROME).date()==day]
    if len(s)>1:raise ValueError("ambiguous_slot")
    return s[0] if s else None

def qa_day(day):return QA_START<=day<=QA_END and day.weekday()<5

def day_now():return rec.dt(rec.clock()).astimezone(ROME).date()

def wait_until(target):
    while True:
        remain=target-rec.clock()
        if remain<=0:return
        time.sleep(min(remain/SECOND,0.2))

def pre_window(day):
    _,b,_=times(day)
    return b-15*SECOND,b+SECOND

def post_window(day):
    _,_,c=times(day)
    return c+6*SECOND+1,c+60*SECOND

def pre(base,db,cal,slots,pin):
    from cot001_review import activation_ok
    d=day_now()
    slot=planned_on(slots,d)
    if slot is None:return "SKIP_UNPLANNED"
    qa=slot["phase"]=="feasibility"
    if not qa and not activation_ok(base,pin,cal,slots):return "HOLD_ACTIVATION"
    sid=slot["release_date"].isoformat()
    _,b,_=times(d)
    lo,hi=pre_window(d)
    attempt,a=rec.claim(Path(base)/"pre-attempt",sid,"pre-attempt",pin,lo,hi)
    # Official evidence and all imports/prewarm precede the fixed snapshot time.
    proof=rec.calendar_proof(Path(base)/"calendar",slot["decision_utc"],pin,cal)
    pins={"release":pin,"calendar":proof,"attempt_sha256":rec.sha(rec.read(attempt/"attempt.json",65536))}
    wait_until(b)
    payload,started=snap.snapshot_candidate(db,cal,slot,proof["verified"])
    # Bound disk cost and memory before any evidence publication.
    if len(cap.encode(payload))>rec.MAX_DATA:raise ValueError("pre_payload_cap")
    if not cap.seal_capture(Path(base)/"pre",sid,payload,pins,started,b):
        raise ValueError("pre_receipt_late")
    return "PRE_RECEIPT_SEALED"

def post(base,db,cal,slots,pin):
    from cot001_review import activation_ok
    d=day_now()
    phase="feasibility" if qa_day(d) else "confirmatory"
    slot=planned_on(slots,d)
    if phase=="confirmatory":
        if slot is None or slot["phase"]!="confirmatory":return "SKIP_UNPLANNED"
        if not activation_ok(base,pin,cal,slots):return "HOLD_ACTIVATION"
        key=slot["release_date"].isoformat();parent=Path(base)/"post"
    else:
        key=d.isoformat();parent=Path(base)/"qa-window"
    lo,hi=post_window(d)
    p,a=rec.claim(parent,key,phase+"-post",pin,lo,hi)
    with closing(snap.connect(db)) as conn:
        started=rec.clock()
        if not lo<=started<=hi:raise ValueError("post_snapshot_late")
        conn.execute("BEGIN")
        rows=snap.prices(conn,d,False)
        if phase=="feasibility":
            # Never persist raw QA prices or compute direction/returns.
            payload=cap.qa_window(rows,d)
        else:
            payload={"slot":key,"phase":phase,"price_rows":rows}
    meta={"date":d.isoformat(),"phase":phase,"snapshot_started_us":started}
    if not rec.finish(p,a,rec.encode(payload),meta,hi):raise ValueError("post_receipt_late")
    return "QA_WINDOW_SEALED" if phase=="feasibility" else "POST_RECEIPT_SEALED"

