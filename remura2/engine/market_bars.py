"""Source-neutral bar validation and explicitly classified delta, no network."""
from datetime import datetime,timedelta
from decimal import Decimal,InvalidOperation
from engine.storage import stamp
def number(x):
    if isinstance(x,bool) or not isinstance(x,(str,int,Decimal)):raise ValueError("decimal string or integer required")
    try:n=Decimal(x)
    except InvalidOperation as e:raise ValueError("invalid decimal") from e
    if not n.is_finite() or abs(n)>Decimal("1e18"):raise ValueError("out of range")
    return n
def validate_bar(*,start,end,received,interval_seconds,ohlc,volume_kind,volume_unit=None,volume=None,buy=None,sell=None,side_basis=None):
    if type(interval_seconds) is not int or interval_seconds not in (60,300,900,3600,14400,86400):raise ValueError("unsupported interval")
    a,b,r=map(lambda x:datetime.fromisoformat(stamp(x)),(start,end,received))
    if a.microsecond or int(a.timestamp())%interval_seconds or b-a!=timedelta(seconds=interval_seconds) or b>r:raise ValueError("bar incomplete or misaligned")
    o,h,l,c=map(number,ohlc)
    if l<=0 or h<max(o,c) or l>min(o,c):raise ValueError("invalid OHLC")
    if volume_kind not in ("none","tick_count","traded"):raise ValueError("unknown volume kind")
    v=number(volume) if volume is not None else None
    if volume_kind=="none":
        if v is not None or volume_unit is not None:raise ValueError("unexpected volume")
    elif v is None or v<0 or not volume_unit:raise ValueError("missing volume or unit")
    elif volume_kind=="tick_count" and (volume_unit!="ticks" or v!=v.to_integral_value()):raise ValueError("invalid tick count")
    delta=None;delta_kind="unavailable"
    if buy is not None or sell is not None or side_basis is not None:
        if volume_kind!="traded" or side_basis not in ("exchange_aggressor","estimated") or buy is None or sell is None:raise ValueError("invalid side data")
        x,y=number(buy),number(sell)
        if x<0 or y<0 or x+y!=v:raise ValueError("side totals differ from volume")
        delta=x-y;delta_kind=side_basis
    fmt=lambda x:format(x,"f") if x is not None else None
    return {"start":stamp(start),"end":stamp(end),"interval_seconds":interval_seconds,"ohlc":[fmt(x) for x in (o,h,l,c)],"volume_kind":volume_kind,"volume_unit":volume_unit,"volume":fmt(v),"delta":fmt(delta),"delta_kind":delta_kind,"buy":fmt(number(buy)) if buy is not None else None,"sell":fmt(number(sell)) if sell is not None else None}
def cumulative_delta(bars):
    """Single instrument/source/unit series; gap or incompatible data breaks accumulation."""
    total=Decimal(0);prev=None;kind=None;unit=None;interval=None;result=[]
    for bar in bars:
        if bar["delta_kind"] not in ("exchange_aggressor","estimated") or bar["delta"] is None:raise ValueError("delta unavailable")
        if prev is not None and (bar["start"]!=prev or bar["delta_kind"]!=kind or bar["volume_unit"]!=unit or bar["interval_seconds"]!=interval):raise ValueError("gap or incompatible series")
        total+=number(bar["delta"]);result.append(format(total,"f"))
        prev=bar["end"];kind=bar["delta_kind"];unit=bar["volume_unit"];interval=bar["interval_seconds"]
    return result
