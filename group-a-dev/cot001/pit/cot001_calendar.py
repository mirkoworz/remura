"""COT-001 PIT calendar: planned publication, not evidence of availability."""
import hashlib
import json
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
from collections import Counter

UTC=timezone.utc
NY=ZoneInfo("America/New_York")
ROME=ZoneInfo("Europe/Rome")
START=date(2027,1,6)
END=date(2027,12,29)
CONFIRMATORY_START=date(2027,2,3)
TRANSITION=date(2026,12,16)
SOURCES=["https://www.cftc.gov/MarketReports/CommitmentsofTraders/ReleaseSchedule/index.htm",
         "https://www.cftc.gov/PressRoom/PressReleases/9336-26"]


def utc(x):
    v=datetime.fromisoformat(x.replace("Z","+00:00")) if isinstance(x,str) else x
    if not isinstance(v,datetime) or v.tzinfo is None or v.utcoffset() is None:
        raise ValueError("timezone_required")
    return v.astimezone(UTC)


def canonical_date(s):
    d=date.fromisoformat(s)
    if d.isoformat()!=s: raise ValueError("noncanonical_date")
    return d


def release_at(d):
    return datetime.combine(d,time(15,30),NY).astimezone(UTC)


def decision_at(d):
    """Fixed next weekday, not an inferred exchange holiday calendar."""
    d+=timedelta(days=1)
    while d.weekday()>=5: d+=timedelta(days=1)
    return datetime.combine(d,time(9),ROME).astimezone(UTC)


def report_mapping(d,delayed):
    if delayed:
        return None,"unmapped_holiday"
    if d<TRANSITION:
        if d not in (date(2026,12,4),date(2026,12,11)):
            return None,"unmapped_historical"
        return d-timedelta(days=3),"historical_nominal"
    if d.weekday() not in (2,4):
        return None,"unmapped_exception"
    return d-timedelta(days=2),"ordinary_nominal"


def adjacent(a,b):
    if a is None or b is None: return False
    if (a,b)==(date(2026,12,8),date(2026,12,14)): return True
    if b<date(2026,12,14):
        return a.weekday()==b.weekday()==1 and (b-a).days==7
    return a>=date(2026,12,14) and (a.weekday(),b.weekday(),(b-a).days) in ((0,2,2),(2,0,5))


def _no_duplicates(items):
    obj={}
    for k,v in items:
        if k in obj: raise ValueError("duplicate_json_key")
        obj[k]=v
    return obj


def load(path,expected_sha):
    """Pin explicit bytes. An updated calendar needs a new, observed snapshot."""
    blob=Path(path).read_bytes()
    if len(blob)>100000 or hashlib.sha256(blob).hexdigest()!=expected_sha:
        raise ValueError("calendar_digest")
    obj=json.loads(blob,object_pairs_hook=_no_duplicates)
    if (obj.get("schema")!="remura-cot-calendar-snapshot-v1" or obj.get("sources")!=SOURCES
        or obj.get("tentative") is not True or obj.get("timezone")!="America/New_York"
        or obj.get("release_local")!="15:30"):
        raise ValueError("calendar_contract")
    observed=utc(obj["observed_at"])
    lo,hi=map(canonical_date,(obj["scope_start"],obj["scope_end"]))
    if lo!=date(2026,12,1) or hi!=date(2027,12,31):
        raise ValueError("calendar_scope")
    rows=[]
    for item in obj["release_dates"]:
        if set(item)!={"date","delayed"} or type(item["delayed"]) is not bool:
            raise ValueError("date_schema")
        d=canonical_date(item["date"])
        if not lo<=d<=hi or (rows and d<=rows[-1]["release_date"]):
            raise ValueError("calendar_order")
        rd,basis=report_mapping(d,item["delayed"])
        rows.append(dict(release_date=d,scheduled_utc=release_at(d),report_date=rd,
                         mapping_basis=basis,decision_utc=decision_at(d)))
    if not rows: raise ValueError("empty_calendar")
    return {"observed_at":observed,"scope_start":lo,"scope_end":hi,"sha256":expected_sha,"rows":rows}


def latest_schedule(cal,cutoff):
    """Only describes the schedule known by cutoff; never retrodates the snapshot."""
    c=utc(cutoff)
    if cal["observed_at"]>=c:
        return {"status":"calendar_not_yet_observed"}
    local_date=c.astimezone(NY).date()
    if not cal["scope_start"]<=local_date<=cal["scope_end"]:
        return {"status":"outside_snapshot_scope"}
    eligible=[r for r in cal["rows"] if r["scheduled_utc"]<c]
    if not eligible: return {"status":"no_prior_scheduled_release"}
    r=eligible[-1]
    return {"status":"planned_mapping" if r["report_date"] is not None else "mapping_unknown",
            "slot":r,"previous":eligible[-2] if len(eligible)>1 else None}


def roster(cal):
    """All frozen 2027 slots; unknown mapping or adjacency pre-excluded, never substituted."""
    result=[]
    decisions=set()
    for j,r in enumerate(cal["rows"]):
        if not START<=r["release_date"]<=END: continue
        p=cal["rows"][j-1] if j else None
        status=("calendar_hold_mapping" if r["report_date"] is None else
                "calendar_hold_previous_or_gap" if p is None or not adjacent(p["report_date"],r["report_date"])
                else "planned")
        if r["decision_utc"] in decisions: raise ValueError("duplicate_decision")
        decisions.add(r["decision_utc"])
        result.append(dict(r,previous=p,roster_status=status,
                           phase="confirmatory" if r["release_date"]>=CONFIRMATORY_START else "feasibility"))
    return result


def chronology(record,cutoff,slot):
    """record is validated v1 COT row metadata, not report-date imputation."""
    if not record or record.get("valid") is not True: return False
    try:
        e=utc(record["event"]); first=utc(record["first_received"])
        a=utc(record["available"]); r=utc(record["received"])
        return (e.date()==slot["report_date"] and e.time()==time(0)
                and e<=first<=r and e<=a<=r and max(a,r,first)<cutoff
                and min(first,a)>=slot["scheduled_utc"])
    except (ValueError,TypeError,KeyError,AttributeError): return False


def gate(cal,slot,cutoff,advanced_latest,advanced_previous,base_latest,overlap_status):
    """Eligibility only for fixed future slots and strict predecision observations.
    Actual capture time/commit receipt, source integrity, price and scheduler gates
    remain separate. This function never arms trading or evaluates prices.
    """
    c=utc(cutoff)
    # Reject fabricated slots; compare full frozen roster entries.
    pinned=[r for r in roster(cal) if r["release_date"]==slot.get("release_date")]
    if len(pinned)!=1 or pinned[0]!=slot: return "hold_slot_not_in_frozen_roster"
    if slot["roster_status"]!="planned": return slot["roster_status"]
    if c!=slot["decision_utc"] or cal["observed_at"]>=slot["scheduled_utc"]:
        return "hold_calendar_or_cutoff"
    # If official schedule has since changed, caller must abstain (no substituting slot).
    p=slot["previous"]
    if not (chronology(advanced_latest,c,slot) and chronology(base_latest,c,slot)
            and advanced_latest.get("series")=="cot_categories_tff_v1"
            and base_latest.get("series")=="cot_tff"
            and advanced_latest.get("instrument")==base_latest.get("instrument")=="099741"):
        return "hold_current_missing_late_or_identity"
    if not (chronology(advanced_previous,c,p) and advanced_previous.get("series")=="cot_categories_tff_v1"
            and advanced_previous.get("instrument")=="099741"):
        return "hold_previous_missing_late_or_identity"
    if utc(advanced_previous["received"])>=slot["scheduled_utc"]:
        return "hold_previous_revision_not_known_before_current_release"
    if overlap_status!="same_date_overlap_match":
        return "hold_base_overlap"
    return "planned_cot_availability_pass_only"


def summarize(cal):
    slots=roster(cal)
    return {"calendar_sha256":cal["sha256"],"observed_at":cal["observed_at"].isoformat(),
            "scheduled_dates":len(cal["rows"]),"roster_slots":len(slots),
            "roster_status":dict(Counter(r["roster_status"] for r in slots)),
            "confirmatory_planned":sum(r["phase"]=="confirmatory" and r["roster_status"]=="planned" for r in slots),
            "feasibility_planned":sum(r["phase"]=="feasibility" and r["roster_status"]=="planned" for r in slots),
            "planned_by_month":dict(sorted(Counter(r["release_date"].strftime("%Y-%m")
                                  for r in slots if r["roster_status"]=="planned").items())),
            "scope_end":cal["scope_end"].isoformat(),"actual_publication_attested":False,
            "historical_availability_reconstructed":False}
