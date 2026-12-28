"""COT-001 final evaluator kernel. Pure functions; no access to live storage or CLI."""
from collections import Counter
from datetime import timedelta
from fractions import Fraction
from math import ceil
from random import Random
from cot001_calendar import ROME
from cot001_science import ratio
from cot001_price_audit import times
from cot001_capture import cot_status, quote_path, prefix, PASS

VERSION="COT-001-evaluator-kernel-v1"
UNKNOWN="unknown"

def sign(x):return (x>0)-(x<0)

def resolve(cal,slot,pre,post):
    """Call only after cohort maturity, with independently verified receipt input.
    No unproved no-fill is zero. No post data required for known pre-abstention.
    """
    day=slot["decision_utc"].astimezone(ROME).date()
    if pre is None:return {"status":UNKNOWN,"common":False,"reason":"missing_pre_receipt"}
    if pre.get("phase")!="confirmatory" or pre.get("slot")!=slot["release_date"].isoformat():
        raise ValueError("pre_slot")
    status,cur,prev=cot_status(pre["cot_rows"],cal,slot)
    p=quote_path(pre["price_rows"],day,True)
    if status!=pre["cot_status"] or p["pre_support"]!=pre["pre_support"]:
        raise ValueError("pre_replay_mismatch")
    support=pre["calendar_verified"] is True and status==PASS and p["pre_support"]
    if not support:return {"status":"known_zero","common":False,"gross_tenths":0,"m0":0,"m1":0}
    left,right=p["marks"]["start"],p["marks"]["decision"]
    sP=sign(right[1]+right[2]-left[1]-left[2])
    sC=sign(ratio(cur,"leveraged_money")-ratio(prev,"leveraged_money"))
    if sP==0:return {"status":"known_zero","common":True,"gross_tenths":0,"m0":0,"m1":0}
    if post is None:return {"status":UNKNOWN,"common":False,"reason":"missing_post_receipt"}
    _,b,_=times(day)
    if prefix(post["price_rows"],b)!=pre["price_rows"]:
        return {"status":UNKNOWN,"common":False,"reason":"prefix_visibility_mismatch"}
    q=quote_path(post["price_rows"],day,False)
    if not q["full_support"]:
        return {"status":UNKNOWN,"common":False,"reason":"post_support_or_no_fill_unproved"}
    e,x=q["marks"]["entry"],q["marks"]["exit"]
    gross=x[1]-e[2] if sP>0 else e[1]-x[2]
    return {"status":"filled","common":True,"gross_tenths":gross,"m0":1,"m1":int(sP==sC)}

def week_start(d):return d-timedelta(days=d.weekday())

def _validate_row(r):
    if r["status"]==UNKNOWN:
        if r["common"] is not False:raise ValueError("unknown_common")
        return
    if type(r["common"]) is not bool or type(r["gross_tenths"]) is not int:
        raise ValueError("row_type")
    if type(r["m0"]) is not int or type(r["m1"]) is not int or not 0<=r["m1"]<=r["m0"]<=1:
        raise ValueError("paired_structure")
    if r["status"]=="filled":
        if not (r["m0"]==1 and r["common"]):raise ValueError("fill_support")
    elif r["status"]=="known_zero":
        if r["m0"] or r["m1"] or r["gross_tenths"]:raise ValueError("known_zero")
    else:raise ValueError("row_status")

def weekly(rows,cost):
    """Integer tenths of pips, preserving consecutive empty ISO weeks."""
    if not rows:raise ValueError("empty_census")
    weeks={}
    start=week_start(rows[0][0]);end=week_start(rows[-1][0])
    cursor=start
    while cursor<=end:
        weeks[cursor]=[0,0,0];cursor+=timedelta(days=7)
    for d,r in rows:
        v=weeks[week_start(d)]
        net=r["gross_tenths"]-10*cost
        v[0]+=r["m1"]*net
        v[1]+=(r["m1"]-r["m0"])*net
        v[2]+=1
    return list(weeks.values())

def bootstrap(weeks,block):
    """Fixed 20,000 resamples, 2/4/8 with separate same seed, ratio of sums."""
    if block not in (2,4,8) or len(weeks)<block:raise ValueError("block")
    rng=Random(20261228);n=len(weeks);vals=[[],[]];empty=0
    for _ in range(20000):
        a=b=k=0
        for offset in range(0,n,block):
            start=rng.randrange(n)
            for i in range(min(block,n-offset)):
                x,y,z=weeks[(start+i)%n];a+=x;b+=y;k+=z
        if not k:empty+=1;continue
        vals[0].append(Fraction(a,10*k));vals[1].append(Fraction(b,10*k))
    if not vals[0]:return {"empty":empty,"lower_m1":None,"lower_d":None,"pass":False}
    idx=max(0,ceil(Fraction(25,1000)*len(vals[0]))-1)
    lm,ld=(sorted(series)[idx] for series in vals)
    return {"empty":empty,"lower_m1":float(lm),"lower_d":float(ld),
            "pass":empty==0 and lm>0 and ld>Fraction(1,4)}

def score(rows,expected_days):
    """Final fixed denominator only; absent/unknown is HOLD, never imputed."""
    if len(expected_days)!=87 or len(set(expected_days))!=87 or sorted(expected_days)!=expected_days:
        raise ValueError("frozen_census")
    if [d for d,_ in rows]!=expected_days:raise ValueError("census_order_or_missing")
    for _,r in rows:_validate_row(r)
    counts=Counter(r["status"] for _,r in rows)
    common=sum(r["common"] for _,r in rows)
    weeks=len({week_start(d) for d,r in rows if r["common"]})
    m1=sum(r.get("m1",0) for _,r in rows if r["status"]!="unknown")
    m0_only=sum(r.get("m0",0)-r.get("m1",0) for _,r in rows if r["status"]!="unknown")
    result={"planned":87,"statuses":dict(counts),"common":common,"supported_weeks":weeks,
            "m1_fills":m1,"m0_only_fills":m0_only,"verdict":"HOLD"}
    if counts[UNKNOWN]:return dict(result,reason="unresolved_unknown_no_imputation")
    sample_gate=common>=80 and weeks>=40 and m1>=20 and m0_only>=20
    point={}
    for cost in (1,2,3):
        w=weekly(rows,cost)
        a,b,n=map(sum,zip(*w))
        m,d=Fraction(a,10*n),Fraction(b,10*n)
        point[cost]={"m1":float(m),"d":float(d),"pass":m>0 and d>(Fraction(1,4) if cost==1 else 0)}
    bounds={block:bootstrap(weekly(rows,1),block) for block in (4,2,8)}
    ok=sample_gate and all(v["pass"] for v in point.values()) and all(v["pass"] for v in bounds.values())
    return dict(result,point=point,bootstrap=bounds,sample_gate=sample_gate,
                verdict="PASS_CONDITIONAL_PAPER_ONLY" if ok else "HOLD")

def maturity_gate(now,slots,activation_verified,independent_receipt_verification):
    """No production caller should read private outcomes until this gate passes."""
    if len(slots)!=87 or any(s["phase"]!="confirmatory" or s["roster_status"]!="planned" for s in slots):
        raise ValueError("wrong_confirmatory_population")
    last=max(s["decision_utc"] for s in slots)
    return (activation_verified is True and independent_receipt_verification is True
            and now>last+timedelta(seconds=3606))
