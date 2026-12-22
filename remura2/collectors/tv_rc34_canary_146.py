"""R2-NEW.146 isolated XAG canary drain; production remains RC3.3 only.
One existing service invocation; no separate timer. Not active without explicit window file.
"""
import hashlib, json, os, stat, time
from pathlib import Path
from collectors import tradingview_science_v3_dual_146 as v
from collectors.tv_watchlist_131 import PRODUCTION_COHORT
SYMBOL="OANDA:XAGUSD"
RELEASE="1.0.0-rc3.4"
MODE="XAG_RC34_CANARY_146"
NAME="tv-rc34-xag-canary-146.sqlite"
CONFIG="tv-rc34-xag-canary-146-window.json"
CAP=32*1024**2
BATCH=4
def validate(raw):
    m=v.validate(raw)
    parts=m.event.split("|")
    if m.symbol!=SYMBOL or parts[0]!=SYMBOL or parts[1]!="regular" or parts[4]!="profile-1" or parts[5]!=RELEASE:raise ValueError("canary identity")
    if m.schema==v.SCHEMA:
        x=json.loads(raw);ch=x["chart"];s=x["snapshot"]
        if ch["ticker_standard"]!=SYMBOL or ch["instrument_type"] not in PRODUCTION_COHORT[SYMBOL] or s["feed"]!="OANDA":raise ValueError("canary feed")
    return m
class CanaryArchive(v.Archive):
    def __init__(self,path,*,floor=v.FLOOR):
        if Path(path).name!=NAME:raise ValueError("dedicated canary archive required")
        super().__init__(path,synthetic=False,cap=CAP,floor=floor)
    def accept_many(self,packets):
        for raw,_ in packets:validate(raw)
        return super().accept_many(packets)
def sync_once(archive,transport):
    if not isinstance(archive,CanaryArchive) or archive.synthetic is not False:raise ValueError("dedicated archive")
    batch=transport.pull()
    if not isinstance(batch,dict) or batch.get("mode")!=MODE or not isinstance(batch.get("packets"),list) or len(batch["packets"])>BATCH:raise ValueError("canary transport mode")
    verified=[]
    for packet in batch["packets"]:
        if not isinstance(packet,dict) or set(packet)!={"sha","received_ms","body","raw_bytes"}:raise ValueError("packet fields")
        sha,ms,body,size=(packet[k] for k in ("sha","received_ms","body","raw_bytes"))
        if type(size) is not int or not isinstance(body,str):raise ValueError("packet types")
        raw=body.encode("utf-8")
        if not 0<size<=v.MAX_BODY or len(raw)!=size or hashlib.sha256(raw).hexdigest()!=sha:raise ValueError("transport integrity")
        v.epoch(ms);m=validate(raw)
        if abs(ms-m.close_ms)>86400000:raise ValueError("receipt time")
        verified.append((sha,raw,ms*1000))
    if len({s for s,_,_ in verified})!=len(verified):raise ValueError("duplicate batch identity")
    if not verified:return {"received":0,"acknowledged":0}
    out=archive.accept_many([(raw,stamp) for _,raw,stamp in verified])
    if len(out)!=len(verified) or any(x not in ("archived","archived_conflict","duplicate") for x in out):raise ValueError("archive receipt")
    ack=transport.ack([sha for sha,_,_ in verified])
    if not isinstance(ack,dict) or ack.get("status")!="acknowledged" or type(ack.get("deleted")) is not int or not 0<=ack["deleted"]<=len(out):raise ValueError("ack")
    return {"received":len(out),"acknowledged":ack["deleted"],"results":out}
def read_window(path):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as f:
        s=os.fstat(f.fileno())
        if not stat.S_ISREG(s.st_mode) or s.st_nlink!=1 or s.st_uid!=os.geteuid() or stat.S_IMODE(s.st_mode)!=0o600:raise ValueError("private window")
        data=f.read(1025)
    if len(data)>1024:raise ValueError("window size")
    x=json.loads(data,object_pairs_hook=v.pairs)
    if set(x)!={"from_ms","until_ms"}:raise ValueError("window fields")
    lo,hi=x["from_ms"],x["until_ms"]
    v.epoch(lo);v.epoch(hi)
    if not 0<hi-lo<=5400000:raise ValueError("window duration")
    return lo,hi
def due(now_ms,elapsed,result,lo,hi):
    # Poll after the M5 burst, with <=1h drain grace. Never preempt primary drain.
    return (lo<=now_ms<hi+3600000 and (now_ms//60000)%5==1
            and 0<=elapsed<15 and result.get("received",24)<24 and not result.get("ack_shortfall",True)
            and result.get("state")!="lifecycle_busy")
def run_if_due(parent,result,started,transport_factory,*,now=time.time,clock=time.monotonic):
    parent=Path(parent)
    try:
        try:lo,hi=read_window(parent/CONFIG)
        except FileNotFoundError:return {"state":"disabled"}
        if not due(int(now()*1000),clock()-started,result,lo,hi):return {"state":"not_due"}
        # The primary cycle has already committed; isolate all canary exceptions.
        a=CanaryArchive(parent/NAME)
        return {"state":"polled",**sync_once(a,transport_factory())}
    except Exception as e:
        return {"state":"ERROR:"+type(e).__name__}
