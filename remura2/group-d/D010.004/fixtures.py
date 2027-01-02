"""Synthetic source with representative sections; not native Pine data."""
import json, sys
from pathlib import Path
from footprint_codec_156 import encode, legacy
LO=1800000000000
HI=LO+3600000
SYMBOL="OANDA:XAGUSD"
V="1.0.0-rc3.6"
SCHEMA="remura.tv.flow.science.v3.codec1"
M1="open_ms close_ms open high low close volume".split()
FP="price_low price_high buy sell delta total buy_imbalance sell_imbalance".split()
ROWS=[["1.00000","1.00001","-0","1e+1","-1e1","10.00",True,False],
      ["1.00001","1.00002","null","0","0.0","0",False,True]]
def event(t,v=V):return f"{SYMBOL}|regular|5|{t}|profile-1|{v}"
def compact(x):return json.dumps(x,separators=(",",":"),ensure_ascii=True)
def body(t,v=V,kind="compressed",z=None):
    if kind=="error":return compact(dict(schema=SCHEMA+".error",reason="CORE_SIZE_LIMIT",symbol=SYMBOL,event_id=event(t,v),bar_close_ms=t))
    m=[[t-300000+i*60000,t-240000+i*60000,1,1,1,1,1] for i in range(5)]
    x=dict(schema=SCHEMA,snapshot=dict(schema="remura.tv.flow.science.snapshot.v3",source="TRADINGVIEW_INTRABAR_ESTIMATE",indicator="REMURA_ALL_IN_ONE_PREMIUM",
       version=v,confirmed=True,realtime=True,event_type="HEARTBEAT",timeframe="5",symbol=SYMBOL,feed="OANDA",bar_open_ms=t-300000,bar_close_ms=t,sent_clock_ms=t+5,event_id=event(t,v),profile="profile-1",
       ohlc=dict(open=1,high=1,low=1,close=1,prev_close=1,atr14=1),footprint={},levels={},level_scores={},level_origin_ms={},events={},quality={}),
       configuration=dict(symbol=SYMBOL,timeframe="5",indicator_version=v,profile="profile-1",lower_tf="1",telemetry_enabled=True,telemetry_heartbeat=True),
       cvd=dict(model="D08_SEGMENT_MULTIMARKET_RC3.4"),clock=dict(bar_duration_ms=300000,chart_session="regular"),
       chart=dict(ticker_standard=SYMBOL,instrument_type="forex",futures_continuous=False,futures_roll_history_verified=False,volume=5,mintick=0.00001,volume_type="tick"),
       delta_qa=dict(science_eligible=False,m1_count=5),level_state={},cvd_quality={},vwap_configuration={},
       vwap_day=dict(z_close=z,zone="N/D" if z is None else "SOPRA"),vwap_week=dict(z_close=z,zone="N/D" if z is None else "SOPRA"),
       m1=dict(status="COMPLETE_ARRAY",columns=M1,rows=m),footprint_bounds={})
    f=dict(status="COMPLETE_ARRAY",total_rows=2,sent_rows=2,columns=FP,rows=encode(ROWS)[0])
    if kind=="legacy":f["rows"]="__LEXICAL_ROWS__"
    if kind=="partial":f.update(status="PARTIAL_SIZE_LIMIT",total_rows=3)
    if kind=="unavailable":f.update(status="UNAVAILABLE",total_rows=0,sent_rows=0,rows=None)
    x["footprint_detail"]=f
    return compact(x).replace('"__LEXICAL_ROWS__"',legacy(ROWS))
def delayed(t,lane):
    sh=lane=="154B"
    x=dict(schema="remura.qa.m5shift.reconcile.v1" if sh else "remura.qa.m1.reconcile.v1",symbol=SYMBOL,session="regular",bar_open_ms=t-300000,bar_close_ms=t,observed_ms=t+65000,mintick=0.00001,contiguous=True,
       m1=[[t-300000+i*60000,t-240000+i*60000,1,1,1,1,1] for i in range(5)])
    x["m5_previous_chart" if sh else "m5"]=[1,1,1,1,5]
    x["first_next_m1_ms" if sh else "capture_close_ms"]=t if sh else t+60000
    return compact(x)
def fixtures():
    ts=[LO+(i+1)*300000 for i in range(4)]
    return dict(lo=LO,hi=HI,original=[body(t,kind=k,z=None if i==0 else .7) for i,(t,k) in enumerate(zip(ts,["compressed","legacy","partial","error"]))],
       legacy35=body(ts[0],"1.0.0-rc3.5"),error35=body(ts[0],"1.0.0-rc3.5","error"),unavailable=body(ts[0],kind="unavailable"),
       delayed={k:delayed(ts[0],k) for k in ("154B","152")},closes=ts)
if __name__=="__main__":Path(sys.argv[1]).write_text(json.dumps(fixtures()))
