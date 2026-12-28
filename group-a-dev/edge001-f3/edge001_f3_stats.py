"""EDGE-001 F3 v1: pure preregistered day-cluster planning and inference.
No database, provider, file, order, ledger or production access. Caller must
validate signed/pinned manifest, dates and F2 evidence before real use.
"""
from dataclasses import dataclass
from datetime import date
from math import ceil, floor, fsum, isfinite, sqrt
from random import Random
from statistics import NormalDist

VERSION = "EDGE-001-F3-v1"
B = 10_000
SEED = 20261228
SCHEDULED = 148
COVERAGE = 0.90
BLOCKS = (5, 10)
PLAN_BLOCKS = (1, 5, 10)
ALPHA_TAIL = 0.0125
Z_CRIT = NormalDist().inv_cdf(1 - ALPHA_TAIL)
Z_POWER = NormalDist().inv_cdf(.90)
EFFECT_GAP = .25
MISSING = {"entry_unknown", "exit_unknown"}
SCENARIOS = ("base", "stress")

def finite(x):
    return type(x) in (float, int) and isfinite(x)

@dataclass(frozen=True)
class Opportunity:
    # Derived only from the immutable shared armed decision and selected windows.
    high: bool
    status: str
    base: float | None = None
    stress: float | None = None

    def __post_init__(self):
        if type(self.high) is not bool:
            raise ValueError("activity_high must be the frozen bool")
        if self.status == "ok":
            if not all(finite(x) for x in (self.base, self.stress)):
                raise ValueError("missing or nonfinite observed outcome")
            if self.stress > self.base + 1e-10:
                raise ValueError("stress cannot improve identical fill")
        elif self.status not in MISSING | {"no_fill", "pending"}:
            raise ValueError("invalid F2 status")
        elif self.base is not None or self.stress is not None:
            raise ValueError("unknown/pending/no_fill cannot contain returns")

    def values(self, scenario, hypothetical=None):
        if scenario not in SCENARIOS:
            raise ValueError("scenario")
        if self.status == "no_fill":
            return (0., 0., 0.)
        if self.status in MISSING | {"pending"}:
            if hypothetical is None:
                return (None, None if self.high else 0., None)
            if self.status == "pending" or not finite(hypothetical):
                raise ValueError("pending or invalid hypothetical")
            x = float(hypothetical)
        else:
            x = float(getattr(self, scenario))
        y = x if self.high else 0.
        return (x, y, y-x)

@dataclass(frozen=True)
class Day:
    day: str
    confirmed: int
    opps: tuple[Opportunity, ...]

    def __post_init__(self):
        d = date.fromisoformat(self.day)
        if d.isoformat() != self.day or d.weekday() >= 5:
            raise ValueError("non-study weekday")
        if type(self.confirmed) is not int or not 0 <= self.confirmed <= SCHEDULED:
            raise ValueError("confirmed count")
        if not isinstance(self.opps, tuple) or not all(isinstance(o, Opportunity) for o in self.opps):
            raise ValueError("opportunity tuple required")
        if len(self.opps) > self.confirmed:
            raise ValueError("more arms than confirmed closes")

def validate_calendar(days, calendar):
    days = tuple(days)
    calendar = tuple(calendar)
    if not days or tuple(d.day for d in days) != calendar:
        raise ValueError("missing, extra or unordered calendar day")
    if len(set(calendar)) != len(calendar) or tuple(sorted(calendar)) != calendar:
        raise ValueError("nonunique or unordered calendar")
    return days

def census(days):
    opps = [o for d in days for o in d.opps]
    n = len(opps)
    high = sum(o.high for o in opps)
    return dict(days=len(days), n=n, high=high, low=n-high,
                unknown=sum(o.status in MISSING for o in opps),
                pending=sum(o.status=="pending" for o in opps),
                no_fill=sum(o.status=="no_fill" for o in opps),
                ok=sum(o.status=="ok" for o in opps),
                coverage=fsum(d.confirmed for d in days)/(SCHEDULED*len(days)))

def lrv(values, lengths=PLAN_BLOCKS):
    """Circular overlapping block sum second moments; centered daily values."""
    v=tuple(float(x) for x in values)
    if not v or not all(finite(x) for x in v):
        raise ValueError("invalid daily series")
    m=fsum(v)/len(v)
    q=tuple(x-m for x in v)
    if any(not 1 <= l <= len(q) for l in lengths):
        raise ValueError("invalid block length")
    return max(fsum(fsum(q[(i+j)%len(q)] for j in range(l))**2
                    for i in range(len(q)))/(len(q)*l)
               for l in lengths)

def conservative_rate(counts):
    return max(0., fsum(counts)/len(counts)-Z_POWER*sqrt(2*lrv(counts)/len(counts)))

def hypothetical_rule(o, mode, k):
    if mode=="minus": return -k
    if mode=="plus": return k
    if mode=="adverse": return -k if o.high else k
    if mode=="favorable": return k if o.high else -k
    raise ValueError("hypothetical mode")

def daily_totals(days, scenario, mode=None, k=None):
    """(N, sum M0, sum M1, sum delta) incl. empty days.
    Explicit scenario substitution only for missingness sensitivity/planning.
    Unresolved unknown/pending in actual inference raise, never drop.
    """
    out=[]
    for d in days:
        vals=[]
        for o in d.opps:
            sub=hypothetical_rule(o,mode,k) if mode is not None and o.status in MISSING else None
            row=o.values(scenario,sub)
            if any(x is None for x in row):
                raise ValueError("unresolved outcome")
            vals.append(row)
        out.append((len(vals),*(fsum(v[j] for v in vals) for j in range(3))))
    return tuple(out)

def ratio(sums):
    n=fsum(s[0] for s in sums)
    if n<=0: raise ValueError("zero opportunity denominator")
    return tuple(fsum(s[j] for s in sums)/n for j in (1,2,3))

def missing_sensitivity(days, calendar):
    days=validate_calendar(days,calendar)
    if census(days)["pending"]: raise ValueError("pending outcomes")
    return {f"{s}_{k}_{mode}": ratio(daily_totals(days,s,mode,k))
            for s in SCENARIOS for k in (10,20,40)
            for mode in ("adverse","favorable")}

def planning(days, calendar, *, integrity_ok):
    days=validate_calendar(days,calendar)
    c=census(days)
    def hold(reason, **more): return dict(status=reason,census=c,**more)
    if not integrity_ok: return hold("HOLD_INTEGRITY")
    if len(days)!=20: return hold("HOLD_INSUFFICIENT")
    if c["coverage"]<COVERAGE: return hold("HOLD_QUALITY")
    if c["n"]<30 or min(c["high"],c["low"])<10:
        return hold("HOLD_INSUFFICIENT")
    if c["pending"] or c["unknown"]/c["n"]>.05:
        return hold("HOLD_MISSING")
    ns=[len(d.opps) for d in days]
    hs=[sum(o.high for o in d.opps) for d in days]
    ls=[n-h for n,h in zip(ns,hs)]
    rates=tuple(conservative_rate(x) for x in (ns,hs,ls))
    if min(rates)<=0: return hold("HOLD_FEASIBILITY",rates=rates)
    modes=("minus","plus","adverse","favorable") if c["unknown"] else (None,)
    vars_=[0.,0.]
    for mode in modes:
        t=daily_totals(days,"base",mode,40)
        mu=ratio(t)
        for j in (2,3):
            residual=[x[j]-mu[j-1]*x[0] for x in t]
            vars_[j-2]=max(vars_[j-2],2*lrv(residual)/rates[0]**2)
    if any(not finite(v) or v<=0 for v in vars_):
        return hold("HOLD_FEASIBILITY",rates=rates,variances=vars_)
    dd=tuple(ceil(v*(Z_CRIT+Z_POWER)**2/EFFECT_GAP**2) for v in vars_)
    d=max(60,*dd,ceil(200/rates[0]),ceil(30/rates[1]),ceil(30/rates[2]))
    if d>120:
        return hold("HOLD_FEASIBILITY",rates=rates,variances=vars_,days_required=d,power_days=dd)
    return dict(status="READY_FREEZE",version=VERSION,census=c,rates=rates,
                variances=vars_,power_days=dd,D=d,N_min=max(200,ceil(d*rates[0])),
                high_min=max(30,ceil(d*rates[1])),low_min=max(30,ceil(d*rates[2])))

def block_indices(n,l,rng):
    if not 1<=l<=n: raise ValueError("block length")
    i=[]
    while len(i)<n:
        start=rng.randrange(n)
        i.extend((start+j)%n for j in range(l))
    return i[:n]

def bootstrap(totals, block, *, reps=B, seed=SEED):
    """Paired circular moving-block percentile CIs. Reps/seed override is
    for isolated synthetic tests only; final_gate always uses constants."""
    if type(reps) is not int or reps<2: raise ValueError("replicates")
    n=len(totals)
    point=ratio(totals)
    samples=[[],[],[]]
    rng=Random(seed)
    for _ in range(reps):
        values=ratio([totals[i] for i in block_indices(n,block,rng)])
        for j,v in enumerate(values): samples[j].append(v)
    result=[]
    lo=floor((reps-1)*ALPHA_TAIL)
    hi=ceil((reps-1)*(1-ALPHA_TAIL))
    for j,s in enumerate(samples):
        s.sort()
        result.append(dict(point=point[j],lower=s[lo],upper=s[hi]))
    return dict(zip(("m0","m1","delta"),result))

def robust_leave_five(totals):
    # Every actual (noncircular) contiguous five-day deletion.
    for i in range(len(totals)-4):
        _,y,z=ratio(totals[:i]+totals[i+5:])
        if not (y>0 and z>.25): return False
    return True

def final_gate(days, calendar, frozen_plan, *, integrity_ok, costs_ok):
    """Use only with immutable validated forward manifest. No calendar
    extension, early outcomes or tuning. Inputs must be complete days."""
    days=validate_calendar(days,calendar)
    c=census(days)
    def hold(reason, **more): return dict(status=reason,census=c,**more)
    if not integrity_ok: return hold("HOLD_INTEGRITY")
    if not costs_ok: return hold("HOLD_COST_MAPPING")
    if frozen_plan.get("status")!="READY_FREEZE" or frozen_plan.get("version")!=VERSION:
        raise ValueError("missing frozen planning")
    targets=[frozen_plan[k] for k in ("D","N_min","high_min","low_min")]
    if any(type(x) is not int for x in targets) or not 60<=targets[0]<=120 or targets[1]<200 or min(targets[2:])<30:
        raise ValueError("invalid frozen targets")
    if len(days)!=targets[0] or any(c[k]<v for k,v in zip(("n","high","low"),targets[1:])):
        return hold("HOLD_INSUFFICIENT")
    if c["coverage"]<COVERAGE: return hold("HOLD_QUALITY")
    if c["pending"] or c["unknown"]:
        return hold("HOLD_MISSING")
    totals={s:daily_totals(days,s) for s in SCENARIOS}
    try:
        cis={s:{str(l):bootstrap(totals[s],l) for l in BLOCKS} for s in SCENARIOS}
        robust=robust_leave_five(totals["base"])
    except ValueError:
        return hold("HOLD_INSUFFICIENT")
    base=list(cis["base"].values()); stress=list(cis["stress"].values())
    if (all(x["m1"]["lower"]>0 and x["delta"]["lower"]>.25 for x in base)
        and all(x["m1"]["lower"]>0 and x["delta"]["lower"]>0 for x in stress)
        and robust):
        reason="PASS_PAPER"
    elif (all(x["m1"]["upper"]<=0 for x in base) or
          all(x["delta"]["upper"]<=.25 for x in base)):
        reason="STOP_ECONOMIC"
    else:
        reason="HOLD_INCONCLUSIVE"
    return dict(status=reason,census=c,ci=cis,leave_five=robust)
