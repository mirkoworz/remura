"""Independent COT-001 receipt readback, January gate and matured-only evaluator."""
from datetime import date,timedelta
from pathlib import Path
import cot001_records as rec
from cot001_calendar import ROME
from cot001_price_audit import times,SECOND,MAX_ROWS_DAY
from cot001_capture import VERSION,PASS
from cot001_qa import qa_gate
from cot001_dispatch import qa_day,pre_window,post_window

GATE_KEY="2027-01-qa"
GATE_LO=rec.at(date(2027,1,29),10,2)
GATE_HI=rec.at(date(2027,1,31),23,59)
BAD=(OSError,ValueError,TypeError,KeyError,OverflowError,AttributeError)

def read_pre(base,slot,pin,cal,confirm_allowed=False):
    """Independent byte/hash/time/identity readback; QA accepts aggregates only."""
    qa=slot["phase"]=="feasibility"
    if not qa and not confirm_allowed:raise ValueError("confirmatory_read_forbidden")
    sid=slot["release_date"].isoformat()
    day=slot["decision_utc"].astimezone(ROME).date()
    lo,hi=pre_window(day);_,b,_=times(day)
    ab=rec.read(Path(base)/"pre-attempt"/sid/"attempt.json",65536);a=rec.decode(ab)
    if a!={"schema":"COT001-attempt-v1","key":sid,"kind":"pre-attempt","pin":pin,"started_us":a["started_us"]} or type(a["started_us"]) is not int or not lo<=a["started_us"]<=hi:
        raise ValueError("pre_attempt")
    root=Path(base)/"pre"
    rb=rec.read(root/(sid+".receipt"),65536);r=rec.decode(rb)
    sb=rec.read(root/(sid+".seal"),65536);s=rec.decode(sb)
    raw=rec.read(root/(sid+".payload"),rec.MAX_DATA)
    proof=rec.calendar_proof(Path(base)/"calendar",slot["decision_utc"],pin,cal)
    expected={"release":pin,"calendar":proof,"attempt_sha256":rec.sha(ab)}
    if (r!={"version":VERSION,"slot":sid,"pins":expected,"decision_us":b,
           "snapshot_started_us":r["snapshot_started_us"],"payload_sha256":rec.sha(raw)}
        or s!={"receipt_sha256":rec.sha(rb),"completed_us":s["completed_us"]}
        or type(r["snapshot_started_us"]) is not int or type(s["completed_us"]) is not int
        or not a["started_us"]<=r["snapshot_started_us"] or not b<=r["snapshot_started_us"]<=s["completed_us"]<=hi):
        raise ValueError("pre_receipt_integrity")
    v=rec.decode(raw)
    fields={"slot","phase","calendar_verified","cot_status","pre_support","pre_covered_us","price_events"}
    if not qa:fields|={"price_rows","cot_rows"}
    if (set(v)!=fields or v["slot"]!=sid or v["phase"]!=slot["phase"]
        or v["calendar_verified"] is not proof["verified"] or not isinstance(v["cot_status"],str)
        or type(v["pre_support"]) is not bool or type(v["pre_covered_us"]) is not int
        or not 0<=v["pre_covered_us"]<=3600*SECOND or type(v["price_events"]) is not int
        or not 0<=v["price_events"]<=MAX_ROWS_DAY
        or (v["pre_support"] and 5*v["pre_covered_us"]<4*3600*SECOND)):
        raise ValueError("pre_payload")
    if not qa and (not isinstance(v["price_rows"],list) or len(v["price_rows"])!=v["price_events"] or not isinstance(v["cot_rows"],list)):
        raise ValueError("pre_confirm_payload")
    return v,rec.sha(sb)

def read_post(base,day,pin,slot=None):
    if slot is None:
        if not qa_day(day):raise ValueError("not_qa_day")
        phase="feasibility";key=day.isoformat();parent="qa-window"
    else:
        phase="confirmatory";key=slot["release_date"].isoformat();parent="post"
        if slot["phase"]!=phase or slot["decision_utc"].astimezone(ROME).date()!=day:raise ValueError("post_slot")
    lo,hi=post_window(day)
    raw,meta,start,done,seal=rec.verified(Path(base)/parent/key,phase+"-post",key,pin,lo,hi)
    if (meta!={"date":day.isoformat(),"phase":phase,"snapshot_started_us":meta["snapshot_started_us"]}
        or type(meta["snapshot_started_us"]) is not int or not start<=meta["snapshot_started_us"]<=done):
        raise ValueError("post_snapshot_clock")
    v=rec.decode(raw)
    if phase=="feasibility":
        if (set(v)!={"date","all_support","events","covered_us","pre_covered_us"} or v["date"]!=key
            or type(v["all_support"]) is not bool or not all(type(v[k]) is int for k in ("events","covered_us","pre_covered_us"))
            or not 0<=v["events"]<=MAX_ROWS_DAY or not 0<=v["pre_covered_us"]<=3600*SECOND
            or not 0<=v["covered_us"]<=7200*SECOND or v["pre_covered_us"]>v["covered_us"]
            or (v["all_support"] and (5*v["covered_us"]<4*7200*SECOND or 5*v["pre_covered_us"]<4*3600*SECOND))):
            raise ValueError("qa_payload")
    elif set(v)!={"slot","phase","price_rows"} or v["slot"]!=key or v["phase"]!=phase or not isinstance(v["price_rows"],list) or len(v["price_rows"])>MAX_ROWS_DAY:
        raise ValueError("post_payload")
    return v,seal

def review_qa(base,slots,pin,cal,observed):
    """Independent readback of fixed denominator; missing/error counts as failed.
    January raw prices and directions are never persisted or output.
    """
    if not GATE_LO<=observed<=GATE_HI:raise ValueError("qa_review_window")
    qs={};pre={};evidence={"windows":{},"slots":{}}
    d=date(2027,1,4)
    while d<=date(2027,1,29):
        if qa_day(d):
            key=d.isoformat()
            try:
                v,s=read_post(base,d,pin);qs[key]=v;evidence["windows"][key]=s
            except BAD:evidence["windows"][key]="MISSING_OR_INVALID"
        d+=timedelta(days=1)
    for slot in slots:
        if slot["phase"]!="feasibility" or slot["roster_status"]!="planned":continue
        key=slot["release_date"].isoformat()
        try:
            v,s=read_pre(base,slot,pin,cal);pre[key]=v;evidence["slots"][key]=s
        except BAD:evidence["slots"][key]="MISSING_OR_INVALID"
    result=qa_gate(qs,pre,slots,rec.dt(observed),True)
    state="ACTIVE_CONFIRMATORY" if result["status"]=="QA_PASS_PENDING_INDEPENDENT_ACTIVATION" else "HOLD"
    return {"schema":"COT001-qa-review-v1","state":state,"reviewed_us":observed,
            "qa":result,"evidence":evidence,"no_outcomes":True}

def gate_run(base,slots,pin,cal):
    p,a=rec.claim(Path(base)/"gate",GATE_KEY,"qa-gate",pin,GATE_LO,GATE_HI)
    review=review_qa(base,slots,pin,cal,rec.clock())
    if not rec.finish(p,a,rec.encode(review),{"no_outcomes":True},GATE_HI):raise ValueError("gate_late")
    return review["state"],review["qa"]

def get_gate(base,pin):
    raw,meta,start,done,seal=rec.verified(Path(base)/"gate"/GATE_KEY,"qa-gate",GATE_KEY,pin,GATE_LO,GATE_HI)
    v=rec.decode(raw);q=v["qa"]
    if (meta!={"no_outcomes":True} or v["schema"]!="COT001-qa-review-v1" or v["no_outcomes"] is not True
        or type(v["reviewed_us"]) is not int or not start<=v["reviewed_us"]<=done
        or v["state"] not in ("ACTIVE_CONFIRMATORY","HOLD") or q["outcomes_calculated"] is not False
        or q["total_windows"]!=20 or q["total_cot_slots"]!=7
        or not 0<=q["support_windows"]<=20 or not 0<=q["cot_slots"]<=7
        or len(v["evidence"]["windows"])!=20 or len(v["evidence"]["slots"])!=7):
        raise ValueError("qa_gate_integrity")
    if v["state"]=="ACTIVE_CONFIRMATORY" and (q["status"]!="QA_PASS_PENDING_INDEPENDENT_ACTIVATION"
            or q["support_windows"]<18 or q["cot_slots"]<6):
        raise ValueError("gate_threshold")
    return v,seal

def activation_ok(base,pin,cal,slots):
    try:
        g,_=get_gate(base,pin)
        return g["state"]=="ACTIVE_CONFIRMATORY" and review_qa(base,slots,pin,cal,g["reviewed_us"])==g
    except BAD:return False

def mature_census(base,slots,pin,cal):
    """No outcome reads before actual maturity and successful independent QA replay.
    Verify all evidence first, then replay each slot without holding all raw data in RAM.
    """
    import cot001_evaluator as ev
    conf=[s for s in slots if s["phase"]=="confirmatory" and s["roster_status"]=="planned"]
    last=max(s["decision_utc"] for s in slots if s["phase"]=="confirmatory")
    if last.astimezone(ROME).date()!=date(2027,12,30):raise ValueError("fixed_final_date")
    now=rec.dt(rec.clock())
    if not now>last+timedelta(seconds=3606):raise ValueError("cohort_not_mature")
    try:
        g,gseal=get_gate(base,pin)
        if g["state"]!="ACTIVE_CONFIRMATORY" or review_qa(base,slots,pin,cal,g["reviewed_us"])!=g:
            raise ValueError("qa_replay_hold")
    except BAD:
        return {"verdict":"HOLD_ACTIVATION","planned":87,"outcomes_calculated":False}
    # First pass reads/checks byte integrity, no price direction or PnL calculations.
    evidence={}
    for slot in conf:
        sid=slot["release_date"].isoformat();day=slot["decision_utc"].astimezone(ROME).date()
        try:_,ps=read_pre(base,slot,pin,cal,True)
        except BAD:ps=None
        try:_,xs=read_post(base,day,pin,slot)
        except BAD:xs=None
        evidence[sid]=(ps,xs)
    if not ev.maturity_gate(now,conf,True,True):raise ValueError("maturity_gate")
    rows=[];statuses=[]
    for slot in conf:
        sid=slot["release_date"].isoformat();day=slot["decision_utc"].astimezone(ROME).date()
        ps,xs=evidence[sid]
        p=x=None
        try:
            if ps is not None:
                p,pcheck=read_pre(base,slot,pin,cal,True)
                if pcheck!=ps:raise ValueError("pre_changed_after_audit")
            if xs is not None:
                x,xcheck=read_post(base,day,pin,slot)
                if xcheck!=xs:raise ValueError("post_changed_after_audit")
            r=ev.resolve(cal,slot,p,x)
        except BAD:r={"status":"unknown","common":False,"reason":"malformed_or_changed_evidence"}
        rows.append((day,r))
        statuses.append({"slot":sid,"decision_day":day.isoformat(),"status":r["status"],"common":r["common"],
                         "reason":r.get("reason"),"pre_seal":ps,"post_seal":xs})
    days=[s["decision_utc"].astimezone(ROME).date() for s in conf]
    result=ev.score(rows,days)
    return {"schema":"COT001-final-v1","activation_seal":gseal,"maturity_verified":True,
            "census":statuses,"frozen_calendar_holds":sum(s["roster_status"]!="planned" for s in slots),
            "results":result,"outcomes_calculated":True,"paper_not_execution":True}

def final_run(base,slots,pin,cal):
    conf=[s for s in slots if s["phase"]=="confirmatory" and s["roster_status"]=="planned"]
    last=max(s["decision_utc"] for s in slots if s["phase"]=="confirmatory")
    if last.astimezone(ROME).date()!=date(2027,12,30):raise ValueError("fixed_final_date")
    start=rec.clock()
    if not rec.dt(start)>last+timedelta(seconds=3606):raise ValueError("cohort_not_mature")
    p,a=rec.claim(Path(base)/"final","2027-final","final-review",pin,start,start+SECOND)
    result=mature_census(base,slots,pin,cal)
    if not rec.finish(p,a,rec.encode(result),{"mature":True},start+600*SECOND):raise ValueError("final_receipt_late")
    return "FINAL_REPORT_SEALED"
