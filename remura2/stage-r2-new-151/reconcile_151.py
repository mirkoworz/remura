"""R2-NEW.151 independent M1/M5 comparison, read-only and no trading signal.
A later observation never replaces the immutable RC3.4 raw or its historical QA.
"""
import json, hashlib, decimal
D=decimal.Decimal
def number(x):
    if type(x) not in (int,D): raise ValueError("number")
    t=D(x)
    if not t.is_finite():raise ValueError("nonfinite")
    return t
def check_bar(bar):
    if not isinstance(bar,list) or len(bar)!=5:raise ValueError("bar")
    o,h,l,c,v=map(number,bar)
    if h<max(o,c) or l>min(o,c) or v<0:raise ValueError("invalid bar")
    return (o,h,l,c,v)
def assess(m1,m5,start,end,tick):
    if type(start) is not int or type(end) is not int or end-start!=300000:raise ValueError("M5 interval")
    tick=number(tick)
    if tick<=0 or len(m1)!=5:raise ValueError("cadence")
    bars=[]
    for i,r in enumerate(m1):
        if not isinstance(r,list) or len(r)!=7 or type(r[0]) is not int or type(r[1]) is not int or r[0]!=start+60000*i or r[1]!=r[0]+60000:raise ValueError("M1 interval")
        bars.append(check_bar(r[2:]))
    m5=check_bar(m5)
    agg=(bars[0][0],max(a[1] for a in bars),min(a[2] for a in bars),bars[-1][3],sum(a[4] for a in bars))
    diff=tuple(a-b for a,b in zip(agg,m5))
    return {"m1_m5_ohlc_match":all(abs(x)<=tick/2 for x in diff[:4]),
            "m1_m5_volume_match":abs(diff[4])<=max(D("0.000001"),max(abs(m5[4]),agg[4])*D("0.000001")),
            "diff":[str(x) for x in diff]}
def loads(raw):return json.loads(raw,parse_float=D)
def original_state(raw,sha):
    if hashlib.sha256(raw).hexdigest()!=sha:raise ValueError("raw SHA")
    z=loads(raw);s=z["snapshot"];b=s["ohlc"]
    if s["confirmed"] is not True:raise ValueError("unconfirmed original")
    a=assess(z["m1"]["rows"],[b["open"],b["high"],b["low"],b["close"],z["chart"]["volume"]],s["bar_open_ms"],s["bar_close_ms"],z["chart"]["mintick"])
    return z,a
def compare(raw,sha,later_raw,ingested_ms,*,synthetic=False):
    z,first=original_state(raw,sha);s=z["snapshot"];x=loads(later_raw)
    if x["schema"]!="remura.qa.m1.reconcile.v1" or x["symbol"]!=z["chart"]["ticker_standard"] or x["session"]!=z["clock"]["chart_session"]:raise ValueError("identity")
    if x["bar_open_ms"]!=s["bar_open_ms"] or x["bar_close_ms"]!=s["bar_close_ms"] or number(x["mintick"])!=number(z["chart"]["mintick"]):raise ValueError("bar identity")
    end=s["bar_close_ms"]
    if x["contiguous"] is not True or x["capture_close_ms"]!=end+60000:raise ValueError("delayed cadence")
    if any(type(n) is not int for n in (ingested_ms,x["observed_ms"],x["capture_close_ms"])) or not end+60000<=x["observed_ms"]<=ingested_ms:raise ValueError("clock")
    late=assess(x["m1"],x["m5"],x["bar_open_ms"],end,x["mintick"])
    # Log export is available to REMURA at ingestion, never at the old close.
    return {"original_sha":sha,"later_sha":hashlib.sha256(later_raw).hexdigest(),
            "symbol":x["symbol"],"close_ms":end,"original":first,"later":late,
            "observed_ms":x["observed_ms"],"available_to_remura_ms":ingested_ms,
            "synthetic":synthetic,"original_immutable":True,
            "source":"independent_M1_chart_QA_log","provider_refetch_certified":False}
