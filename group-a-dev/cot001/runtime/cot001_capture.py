"""COT-001 blind capture primitives. No PnL or sign computation in QA."""
import hashlib
import json
import os
import time
from datetime import datetime, timezone
from itertools import groupby
from pathlib import Path
from cot001_price_audit import State, times, SECOND, MAX_ROWS_DAY
from cot001_calendar import gate, utc
from cot001_science import select_ordered, match_overlap

VERSION="COT-001-capture-kernel-v1"
BREAKS=("sequence_break","session_interleave","session_switch")
PASS="planned_cot_availability_pass_only"

def digest(data):
    return hashlib.sha256(data).hexdigest()

def encode(value):
    return (json.dumps(value,sort_keys=True,separators=(",",":"),allow_nan=False)+"\n").encode()

def prefix(rows, cutoff):
    """Stable visibility prefix; a subsequently ended session is not future evidence."""
    out=[]
    for row in rows:
        if row[2]>=cutoff: continue
        row=list(row)
        if row[12] is not None and row[12]>=cutoff: row[12]=None
        out.append(row)
    return out

def _anchor(s,t):
    if not s.ready(t) or any(v[1]>=t or v[2]>=t for v in s.sides.values()):
        return None
    return (s.session,s.sides["bid"][0],s.sides["ask"][0])

def quote_path(rows,d,pre):
    """Read ordered raw events; anchors strictly before cutoff; no price-direction use."""
    a,b,c=times(d)
    end=b if pre else c
    limit=b-1 if pre else c+6*SECOND
    s=State(); marks={}; prev=a-10*SECOND; covered=0; pre_covered=0; pre_breaks=None
    for t,batch in groupby(rows,key=lambda r:r[2]):
        batch=list(batch)
        if not prev<=t<=limit or s.count["events"]+len(batch)>MAX_ROWS_DAY:
            raise ValueError("quote_window_or_cap")
        for key,x in (("start",a),("decision",b)):
            if key not in marks and t>=x:
                marks[key]=_anchor(s,x)
        expiry=s.expiry()
        if expiry is not None:
            covered+=max(0,min(t,end,expiry)-max(prev,a))
            pre_covered+=max(0,min(t,b,expiry)-max(prev,a))
        if t>=b and pre_breaks is None:
            pre_breaks=any(s.count[k] for k in BREAKS)
        for row in batch:s.event(row)
        if len(batch)==1 and s.ready(t):
            for key,x in (("entry",b),("exit",c)):
                if key not in marks and x+SECOND<t<=x+6*SECOND:
                    marks[key]=(s.session,s.sides["bid"][0],s.sides["ask"][0])
        prev=t
    for key,x in (("start",a),("decision",b)):
        if key not in marks: marks[key]=_anchor(s,x) if prev<x else None
    expiry=s.expiry()
    if expiry is not None:
        covered+=max(0,min(end,expiry)-max(prev,a))
        pre_covered+=max(0,min(b,expiry)-max(prev,a))
    breaks=any(s.count[k] for k in BREAKS)
    if pre_breaks is None:pre_breaks=breaks
    def same(keys):
        values=[marks.get(k) for k in keys]
        return all(v is not None for v in values) and len({v[0] for v in values})==1
    pre_support=bool(same(("start","decision")) and not pre_breaks and 5*pre_covered>=4*(b-a))
    full_support=bool(not pre and pre_support and same(("start","decision","entry","exit"))
                      and not breaks and 5*covered>=4*(c-a))
    return {"pre_support":pre_support,"full_support":full_support,"covered_us":covered,
            "pre_covered_us":pre_covered,"events":s.count["events"],
            "break":breaks,"marks":marks}

def cot_status(rows,cal,slot):
    """Validate all eligible COT revisions, never fall back to older valid report."""
    groups,_=select_ordered(rows,slot["decision_utc"])
    advanced=groups.get(("cot_categories_tff_v1","099741"),[])
    base=groups.get(("cot_tff","099741"),[])
    cur=advanced[-1] if advanced else None
    prev=advanced[-2] if len(advanced)>=2 else None
    return gate(cal,slot,slot["decision_utc"],cur,prev,base[-1] if base else None,
                match_overlap("tff","099741",cur,groups)),cur,prev

def capture_payload(price_rows,cot_rows,cal,slot,calendar_verified,qa):
    """Input is from one actual snapshot; session end normalized at decision.
    January payload deliberately contains neither prices, net positions nor signs.
    """
    if type(qa) is not bool or qa!=(slot["phase"]=="feasibility"):
        raise ValueError("phase")
    if slot["roster_status"]!="planned":raise ValueError("unplanned")
    d=slot["decision_utc"].astimezone(__import__("cot001_calendar").ROME).date()
    _,b,_=times(d)
    normalized=prefix(price_rows,b)
    if len(normalized)!=len(price_rows):raise ValueError("future_quote_row")
    if any(max(map(utc,row[2:5]))>=slot["decision_utc"] for row in cot_rows):
        raise ValueError("future_cot_row")
    q=quote_path(normalized,d,True)
    status,_,_=cot_status(cot_rows,cal,slot)
    summary={"slot":slot["release_date"].isoformat(),"phase":slot["phase"],
             "calendar_verified":calendar_verified is True,"cot_status":status,
             "pre_support":q["pre_support"],"pre_covered_us":q["pre_covered_us"],
             "price_events":q["events"]}
    if not qa:summary.update(price_rows=normalized,cot_rows=list(cot_rows))
    return summary

def qa_window(rows,d):
    q=quote_path(rows,d,False)
    return {"date":d.isoformat(),"all_support":q["full_support"],"events":q["events"],
            "covered_us":q["covered_us"],"pre_covered_us":q["pre_covered_us"]}

def now_us():return time.time_ns()//1000

def _exclusive(path,blob):
    flags=os.O_WRONLY|os.O_CREAT|os.O_EXCL|getattr(os,"O_NOFOLLOW",0)
    fd=os.open(path,flags,0o600)
    with os.fdopen(fd,"wb") as file:
        file.write(blob);file.flush();os.fsync(file.fileno())
    fd=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY)
    try:os.fsync(fd)
    finally:os.close(fd)

def seal_capture(directory,slot_id,payload,pins,started_us,decision_us):
    """Exclusive append-only-by-convention capture, no replacement or retries.
    Record completion after evidence+receipt are fsynced. Partial receipt=UNKNOWN.
    No clock oracle: native clock/visibility and externally audited pins required.
    """
    directory=Path(directory)
    if directory.is_symlink() or directory.stat().st_mode&0o077:
        raise ValueError("private_directory_required")
    if not isinstance(slot_id,str) or not __import__("re").fullmatch(r"20\d\d-\d\d-\d\d",slot_id):
        raise ValueError("slot_id")
    if payload.get("slot")!=slot_id:raise ValueError("slot_mismatch")
    if not decision_us<=started_us<=now_us()<=decision_us+SECOND:
        raise ValueError("capture_not_in_window")
    raw=encode(payload)
    receipt={"version":VERSION,"slot":slot_id,"pins":pins,"decision_us":decision_us,
             "snapshot_started_us":started_us,"payload_sha256":digest(raw)}
    receipt_bytes=encode(receipt)
    _exclusive(directory/(slot_id+".payload"),raw)
    _exclusive(directory/(slot_id+".receipt"),receipt_bytes)
    complete=now_us()
    seal={"receipt_sha256":digest(receipt_bytes),"completed_us":complete}
    _exclusive(directory/(slot_id+".seal"),encode(seal))
    return decision_us<=started_us<=complete<=decision_us+SECOND

def open_capture(directory,slot_id,pins,decision_us):
    """Readback validation only; absence/corruption/late receipt is not a known zero."""
    p=Path(directory);raw=(p/(slot_id+".payload")).read_bytes()
    rb=(p/(slot_id+".receipt")).read_bytes()
    r=json.loads(rb);s=json.loads((p/(slot_id+".seal")).read_bytes())
    if (r.get("version")!=VERSION or r["slot"]!=slot_id or r["pins"]!=pins
        or r["decision_us"]!=decision_us or r["payload_sha256"]!=digest(raw)
        or s["receipt_sha256"]!=digest(rb)
        or not decision_us<=r["snapshot_started_us"]<=s["completed_us"]<=decision_us+SECOND):
        raise ValueError("capture_integrity_or_deadline")
    v=json.loads(raw)
    if v.get("slot")!=slot_id:raise ValueError("payload_slot")
    return v
