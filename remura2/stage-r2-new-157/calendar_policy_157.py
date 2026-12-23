"""R2-NEW.157 offline calendar reasoning. Never changes production eligibility.
A broker's generic schedule is a candidate, not an exact chart calendar.
All intervals are half-open UTC milliseconds; calendar input must be finite.
"""
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from math import isfinite

M5=300_000
def integer(x): return type(x) is int
def finite(x): return type(x) in (float,int) and isfinite(x)

def civil_ms(local, zone):
    """Reject ambiguous/nonexistent wall times; no silent DST coercion."""
    if local.tzinfo is not None: raise ValueError("naive local datetime required")
    tz=ZoneInfo(zone)
    candidates=set()
    for fold in (0,1):
        a=local.replace(tzinfo=tz,fold=fold)
        b=a.astimezone(timezone.utc)
        if b.astimezone(tz).replace(tzinfo=None)==local:
            candidates.add(int(b.timestamp()*1000))
    if len(candidates)!=1: raise ValueError("ambiguous/nonexistent local time")
    return candidates.pop()

def classify(v, op, cl, expected_anchor):
    a,f,n,g=v.get('anchor_ms'),v.get('first_observed_open_ms'),v.get('bars_observed'),v.get('gap_transitions_observed')
    valid=v.get('valid_observed') is True
    value=finite(v.get('vwap'))
    strict=v.get('coverage_contiguous_from_anchor') is True
    flags=v.get('anchor_open_observed') is True
    base={'value':value,'valid':valid,'strict':strict,'offset_ms':f-a if integer(a) and integer(f) else None}
    if not valid:
        reason='NO_VALID_VALUE' if not value else 'INCONSISTENT_INVALID_VALUE'
    elif not (value and finite(v.get('sigma')) and v['sigma']>=0 and finite(v.get('sum_volume')) and v['sum_volume']>0
              and all(integer(x) for x in (a,f,n,g,op,cl,expected_anchor))
              and a==expected_anchor and f<=op<cl and n>=1 and 0<=g<n):
        reason='INCONSISTENT_METADATA'
    elif flags!=(f==a) or strict!=(f==a and g==0):
        reason='INCONSISTENT_FLAGS'
    elif f<a:
        reason='FIRST_BEFORE_ANCHOR'
    elif strict:
        reason='CLOCK_CONTIGUOUS'
    elif f>a and g:
        reason='LATE_FIRST_AND_GAPS'
    elif f>a:
        reason='LATE_FIRST_ONLY'
    else:
        reason='GAPS_ONLY'
    return dict(base,reason=reason)

def trace_calendar(identity, anchor, end, observed, evidence, asof_ms, step=M5):
    """Research-only match of independently attested exact chart open intervals.
    identity is (ticker, session, profile, config, timezone).
    Evidence must be exact/date bounded and known as of evaluated packet receipt.
    No historical reinterpretation as a live signal. No automatic promotion.
    """
    if not isinstance(evidence,dict) or evidence.get('kind')!='EXACT_CHART':
        return 'CALENDAR_UNVERIFIED'
    if (evidence.get('identity')!=identity or not isinstance(evidence.get('provenance_sha256'),str) or len(evidence['provenance_sha256'])!=64 or any(c not in '0123456789abcdef' for c in evidence['provenance_sha256']) or
        not integer(evidence.get('available_ms')) or not integer(asof_ms) or evidence['available_ms']>asof_ms):
        return 'CALENDAR_UNVERIFIED'
    start,stop=evidence.get('start_ms'),evidence.get('end_ms')
    if not all(integer(x) for x in (start,stop,anchor,end,step,asof_ms)) or step!=M5 or not start<=anchor<end<=stop or stop-start>15*86400000:
        return 'CALENDAR_OUT_OF_SCOPE'
    intervals=evidence.get('open_intervals')
    if not isinstance(intervals,list) or len(intervals)>1000: return 'CALENDAR_MALFORMED'
    expected=[];prev=start
    for interval in intervals:
        if not isinstance(interval,(tuple,list)) or len(interval)!=2:return 'CALENDAR_MALFORMED'
        lo,hi=interval
        if not integer(lo) or not integer(hi) or not start<=prev<=lo<hi<=stop or (hi-lo)%step:
            return 'CALENDAR_MALFORMED'
        prev=hi
        for t in range(lo,hi,step):
            if t<end and t+step>anchor:
                if t<anchor or t+step>end: return 'CALENDAR_PARTIAL_BAR'
                expected.append((t,t+step))
    if not expected:return 'NO_EXPECTED_BARS'
    if observed!=expected:return 'TRACE_MISMATCH'
    return 'EXACT_TRACE_MATCH_RESEARCH_ONLY'

def transition(p,q):
    """Source counter evidence compared to consecutive archived packets in same epoch."""
    if q['open']<p['close']:return 'OVERLAP_OR_DUPLICATE'
    db=q['n']-p['n'];dg=q['g']-p['g']
    if db<1 or dg<0 or dg>db:return 'COUNTER_DISCONTINUITY'
    if db>1:
        return 'ARCHIVE_MISSING_SOURCE_BARS' if q['open']>p['close'] else 'COUNTER_DISCONTINUITY'
    if q['open']==p['close']:return 'ADJACENT' if dg==0 else 'COUNTER_DISCONTINUITY'
    return 'SOURCE_GAP_OBSERVED' if dg==1 else 'COUNTER_DISCONTINUITY'
