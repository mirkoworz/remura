"""F3.1 frozen chronological manifest helpers. No DB or outcome access."""
from datetime import datetime, date, time, timedelta, timezone
from zoneinfo import ZoneInfo
from hashlib import sha256
from pathlib import Path
import math
import json

TZ=ZoneInfo("Europe/Rome")
SEC=1_000_000
ANCHOR=int(datetime.fromisoformat("2026-12-28T12:49:25+00:00").timestamp()*SEC)
EARLIEST_HOLDOUT=date(2027,2,4)
VERSION="EDGE-001-F3.1-manifest-v1"
COHORT="67a5d71c26a50c759a4819960eccb6211db71af34657a278b376f0d4466d27ca"

def canon(x):
    return json.dumps(x,sort_keys=True,separators=(",",":"),allow_nan=False)

def digest(x):
    return sha256(canon(x).encode()).hexdigest()

def is_sha(x):
    return isinstance(x,str) and len(x)==64 and all(c in "0123456789abcdef" for c in x)

def day(s):
    d=date.fromisoformat(s)
    if d.isoformat()!=s:raise ValueError("noncanonical date")
    return d

def local(us):
    if type(us) is not int:raise ValueError("invalid microsecond clock")
    return datetime.fromtimestamp(us/SEC,timezone.utc).astimezone(TZ)

def midnight(d):
    return int(datetime.combine(d,time(),TZ).timestamp()*SEC)

def closure_days(closures,issued):
    if not isinstance(closures,list):raise ValueError("closures list")
    result=set()
    for c in closures:
        if set(c)!={"date","official_source","document_sha256","documented_us"}:
            raise ValueError("closure proof fields")
        d=day(c["date"])
        if d.weekday()>=5 or d in result or not is_sha(c["document_sha256"]):
            raise ValueError("closure date or hash")
        if not isinstance(c["official_source"],str) or not c["official_source"].strip():
            raise ValueError("closure source")
        if type(c["documented_us"]) is not int or c["documented_us"]>issued or c["documented_us"]>=midnight(d):
            raise ValueError("closure not documented before date and freeze")
        result.add(d)
    return result

def calendar(start,n,closed=()):
    if type(n) is not int or not 1<=n<=120:raise ValueError("number of days")
    out=[];d=start
    while len(out)<n:
        if d.weekday()<5 and d not in closed:out.append(d.isoformat())
        d+=timedelta(days=1)
    return out

def readiness_deadline(closed=()):
    return day(calendar(date(2027,1,5),60,closed)[-1])

def scheduled(d):
    """148 expected F1 eligible closes, Rome 07:05..19:20."""
    begin=datetime.combine(d,time(7,5),TZ)
    return tuple(int((begin+timedelta(minutes=5*i)).timestamp()*SEC) for i in range(148))

def seal(payload):
    return {"payload":payload,"sha256":digest(payload)}

def exact_envelope(env,expected,pins,cohort):
    if set(env)!={"payload","sha256"} or not is_sha(expected) or env["sha256"]!=expected:
        raise ValueError("manifest external hash mismatch")
    p=env["payload"]
    if digest(p)!=expected or p.get("version")!=VERSION or p.get("cohort")!=cohort:
        raise ValueError("manifest digest/version/cohort")
    if p.get("pins")!=pins or not pins or not all(is_sha(v) for v in pins.values()):
        raise ValueError("manifest pinned sources mismatch")
    return p

def dev_payload(ready,issued,pins,cohort=COHORT,closures=None):
    if closures is None:closures=[]
    closed=closure_days(closures,issued)
    r=day(ready["day"])
    if ready["close_us"] not in scheduled(r) or not ANCHOR<=ready["ack_us"]<=issued or not (
        ready["close_us"]<=ready["ack_us"]<=ready["close_us"]+90*SEC
    ) or local(ready["ack_us"]).date()!=r or r.weekday()>=5 or r in closed or r>readiness_deadline(closed):
        raise ValueError("invalid first readiness")
    # No retrospective exclusions of the readiness search by newly supplied closures.
    if any(d<=r for d in closed):raise ValueError("past closure in development freeze")
    ds=calendar(r+timedelta(days=1),20,closed)
    if issued>=midnight(day(ds[0])):raise ValueError("development freeze late")
    return dict(version=VERSION,kind="development",cohort=cohort,pins=pins,
                issued_us=issued,readiness=ready,closures=closures,dates=ds)

def validate_dev(env,expected,pins,cohort=COHORT):
    p=exact_envelope(env,expected,pins,cohort)
    if p.get("kind")!="development":raise ValueError("wrong manifest kind")
    if p!=dev_payload(p["readiness"],p["issued_us"],pins,cohort,p["closures"]):
        raise ValueError("development calendar changed")
    return p

def valid_plan(plan):
    """Check internally consistent planning fields, not independent outcome provenance.
    Production creator must call preregistered planning on validated development rows."""
    if plan.get("status")!="READY_FREEZE" or plan.get("version")!="EDGE-001-F3-v1":
        raise ValueError("planning not ready")
    r=plan["rates"];v=plan["variances"];dd=plan["power_days"]
    if len(r)!=3 or len(v)!=2 or len(dd)!=2 or not all(
        type(x) in (float,int) and math.isfinite(x) and x>0 for x in [*r,*v]):
        raise ValueError("invalid planning rate/variance")
    from statistics import NormalDist
    z=NormalDist().inv_cdf(.9875)+NormalDist().inv_cdf(.90)
    days=[math.ceil(x*z*z/.25**2) for x in v]
    if list(dd)!=days:raise ValueError("power days altered")
    d=max(60,*days,math.ceil(200/r[0]),math.ceil(30/r[1]),math.ceil(30/r[2]))
    if not 60<=d<=120 or any(type(plan[k]) is not int for k in ("D","N_min","high_min","low_min")):
        raise ValueError("invalid planned days")
    if (plan["D"],plan["N_min"],plan["high_min"],plan["low_min"])!=(d,max(200,math.ceil(d*r[0])),
             max(30,math.ceil(d*r[1])),max(30,math.ceil(d*r[2]))):
        raise ValueError("planned targets altered")
    c=plan["census"]
    if c["days"]!=20 or c["n"]<30 or min(c["high"],c["low"])<10 or c["high"]+c["low"]!=c["n"] or c["coverage"]<.90 or c["pending"] or c["unknown"]/c["n"]>.05:
        raise ValueError("development gate")
    return d

def holdout_payload(dev,dev_sha,plan,issued,pins,cohort=COHORT,closures=None,cost_evidence=None):
    if closures is None:closures=[]
    closed=closure_days(closures,issued)
    if issued<midnight(day(dev["dates"][-1])+timedelta(days=1)):
        raise ValueError("development not mature")
    if any(d<=local(issued).date() for d in closed):
        raise ValueError("past closure in holdout freeze")
    if not isinstance(cost_evidence,dict) or set(cost_evidence)!={"mapping_sha256","cost_sha256","clock_sha256"} or not all(is_sha(v) for v in cost_evidence.values()):
        raise ValueError("cost/mapping/clock evidence required")
    # The evidence digests must match independently reviewed private documents.
    # This structural checker alone does NOT certify broker costs or mapping.
    ds=calendar(max(EARLIEST_HOLDOUT,local(issued).date()+timedelta(days=1)),valid_plan(plan),closed)
    if issued>=midnight(day(ds[0])):raise ValueError("late holdout freeze")
    return dict(version=VERSION,kind="holdout",cohort=cohort,pins=pins,issued_us=issued,
                development_sha256=dev_sha,development_dates=dev["dates"],plan=plan,
                closures=closures,cost_evidence=cost_evidence,dates=ds)

def validate_holdout(env,expected,dev_env,dev_expected,pins,cohort=COHORT):
    dev=validate_dev(dev_env,dev_expected,pins,cohort)
    p=exact_envelope(env,expected,pins,cohort)
    if p.get("kind")!="holdout":raise ValueError("wrong manifest kind")
    if canon(p)!=canon(holdout_payload(dev,dev_expected,p["plan"],p["issued_us"],pins,cohort,p["closures"],p["cost_evidence"])):
        raise ValueError("holdout calendar/targets changed")
    return p

def ensure_mature(p,asof):
    if asof<midnight(day(p["dates"][-1])+timedelta(days=1)):
        raise ValueError("UNBLIND_TOO_EARLY")
