"""R2-NEW.015: private cTrader M1 historical trendbar import."""
import argparse,fcntl,json,os,socket,ssl,stat,sys,time,uuid
from datetime import datetime,timezone
from decimal import Decimal
from pathlib import Path
from engine.storage import Store
from engine.quota import QuotaManager
from engine.market_bars import validate_bar
from collectors.ctrader_history import signed
from collectors.ctrader_live import disk_guard
from collectors.ctrader_probe import ENDPOINTS,JsonStream,frame,request,integer,ProbeError,ERRORS
from collectors.ctrader_spot_probe import select_account,select_symbol,market_request
from collectors.ctrader_refresh import load_private

SOURCE="ctrader_fp_history"
EXTRA_SOURCE="ctrader_fp_extra_history"
EXTRA_SYMBOLS=("XAUUSD","GBPUSD","USDJPY","USDCHF","AUDUSD","NZDUSD","USDCAD")
SERIES="ohlcv_m1"
SYMBOL="EURUSD"
MINUTE=60000
MAX_MINUTES=720
MAX_REQUESTS=6
class Truncated(ValueError):pass

def split_window(a,b):
    if b-a<=MINUTE:return None
    m=a+((b-a)//MINUTE//2)*MINUTE
    return (a,m),(m,b)

def process_windows(windows,fetch_decode,commit,allowed,limit=MAX_REQUESTS):
    from collections import deque
    queue=deque(windows);completed=[];attempts=0;splits=0
    while queue:
        a,b=queue.popleft()
        try:
            if attempts>=limit or not allowed(a,b):
                return {"completed":completed,"unresolved":[list(w) for w in [(a,b),*queue]],"failure":"budget_or_batch_limit","attempts":attempts,"splits":splits}
            attempts+=1
            bars,more,acquired=fetch_decode(a,b)
            counts=commit(bars,acquired,a,b)
            completed.append({"start_ms":a,"end_ms":b,"expected_slots":(b-a)//MINUTE,"returned":len(bars),"missing_slots":(b-a)//MINUTE-len(bars),"has_more":more,**counts})
        except Truncated:
            parts=split_window(a,b)
            if parts is None:
                return {"completed":completed,"unresolved":[list(w) for w in [(a,b),*queue]],"failure":"single_minute_truncated","attempts":attempts,"splits":splits}
            queue.appendleft(parts[1]);queue.appendleft(parts[0]);splits+=1
        except Exception as e:
            return {"completed":completed,"unresolved":[list(w) for w in [(a,b),*queue]],"failure":type(e).__name__,"attempts":attempts,"splits":splits}
    return {"completed":completed,"unresolved":[],"failure":None,"attempts":attempts,"splits":splits}

def stamp(ms):return datetime.fromtimestamp(ms/1000,timezone.utc).isoformat(timespec="microseconds")
def period(v):return v in (1,"1","M1") and type(v) is not bool
def window(a,b,now):
    if not 946684800000<=a<b<=min(now,2147483646000) or a%MINUTE or b%MINUTE or b-a>MAX_MINUTES*MINUTE:
        raise ValueError("invalid closed minute window")
def decode(payload,aid,sid,a,b,acquired):
    window(a,b,acquired)
    if integer(payload["ctidTraderAccountId"])!=aid or not period(payload["period"]):
        raise ValueError("response identity")
    if "symbolId" in payload and integer(payload["symbolId"])!=sid:raise ValueError("symbol mismatch")
    more=payload.get("hasMore")
    if more is not None and type(more) is not bool:raise ValueError("hasMore")
    if more is True:raise Truncated("truncated response")
    raw=payload.get("trendbar",[])
    if not isinstance(raw,list) or len(raw)>MAX_MINUTES:raise ValueError("bar count")
    result={}
    for x in raw:
        if "period" in x and not period(x["period"]):raise ValueError("bar period")
        start=signed(x["utcTimestampInMinutes"])*MINUTE
        if not a<=start<b or start in result:raise ValueError("outside or duplicate minute")
        low=signed(x["low"]);ds=[signed(x.get(k,0)) for k in ("deltaOpen","deltaHigh","deltaClose")]
        if low<=0 or any(d<0 for d in ds):raise ValueError("relative price")
        prices=[Decimal(v)/100000 for v in (low+ds[0],low+ds[1],low,low+ds[2])]
        bar=validate_bar(start=stamp(start),end=stamp(start+MINUTE),received=stamp(acquired),
            interval_seconds=60,ohlc=prices,volume_kind="tick_count",volume_unit="ticks",volume=signed(x["volume"]))
        bar.update({"provider_basis":"trendbar_unspecified_quote_side","availability_basis":"first_observed","source_url":"https://help.ctrader.com/open-api/symbol-data/"})
        result[start]=bar
    return result,more

def persist(store,bars,acquired,*,instrument=SYMBOL):
    if instrument not in (SYMBOL,*EXTRA_SYMBOLS):raise ValueError("history instrument")
    source=SOURCE if instrument==SYMBOL else EXTRA_SOURCE
    disk_guard(store.path)
    new=rev=duplicate=0
    received=stamp(acquired)
    with store.connect() as c:
        c.execute("BEGIN IMMEDIATE")
        for start,bar in sorted(bars.items()):
            event=stamp(start+MINUTE)
            payload=json.dumps(bar,sort_keys=True,separators=(",",":"),allow_nan=False)
            old=c.execute("SELECT revision,payload FROM observations WHERE source=? AND instrument=? AND series=? AND event_at=? AND synthetic=0 ORDER BY revision DESC LIMIT 1",(source,instrument,SERIES,event)).fetchone()
            if old and old[1]==payload:duplicate+=1;continue
            revision=old[0]+1 if old else 0
            c.execute("INSERT INTO observations VALUES (?,?,?,?,?,?,?,?,0)",(source,instrument,SERIES,event,received,received,revision,payload))
            if old:rev+=1
            else:new+=1
    return {"new":new,"revised":rev,"duplicates":duplicate}

def fetch(sock,stream,aid,sid,a,b):
    ident=uuid.uuid4().hex
    sock.settimeout(4)
    sock.sendall(frame({"payloadType":2137,"clientMsgId":ident,"payload":{
      "ctidTraderAccountId":aid,"symbolId":sid,"period":1,"fromTimestamp":a,"toTimestamp":b-1}}))
    deadline=time.monotonic()+8
    for _ in range(100):
        m=stream.receive(deadline)
        if m["payloadType"] in ERRORS or m["payloadType"]==2164:raise ProbeError("trendbar provider error")
        if m["payloadType"]==2138 and m.get("clientMsgId")==ident:return m["payload"]
    raise ProbeError("trendbar response missing")

def run(root,windows):
    now=time.time_ns()//1_000_000
    if not 1<=len(windows)<=4:raise ValueError("window count")
    windows=sorted(windows)
    for i,(a,b) in enumerate(windows):
        window(a,b,now)
        if i and windows[i-1][1]>a:raise ValueError("overlap")
    store=Store(root/"data/remura.sqlite");quota=QuotaManager(store,root/"config/quotas.json")
    fd=os.open(root/"private/.collector.lock",os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    try:
        s=os.fstat(fd)
        if not stat.S_ISREG(s.st_mode) or s.st_uid!=os.geteuid() or stat.S_IMODE(s.st_mode)!=0o600:raise PermissionError("lock")
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        disk_guard(store.path)
        if quota.reserve("ctrader_spot","m1-setup-"+uuid.uuid4().hex,units=5)!="granted":raise ProbeError("setup budget")
        v=load_private(root/"private");host=ENDPOINTS["live"];results=[]
        with socket.create_connection((host,5036),timeout=8) as raw:
            with ssl.create_default_context().wrap_socket(raw,server_hostname=host) as sock:
                stream=JsonStream(sock)
                request(sock,2100,{"clientId":v["client_id"],"clientSecret":v["client_secret"]},stream)
                aid=select_account(request(sock,2149,{"accessToken":v["access_token"]},stream))
                p=market_request(sock,stream,2102,{"ctidTraderAccountId":aid,"accessToken":v["access_token"]})
                if integer(p["ctidTraderAccountId"])!=aid:raise ProbeError("account mismatch")
                sid=select_symbol(market_request(sock,stream,2114,{"ctidTraderAccountId":aid,"includeArchivedSymbols":False}),aid)
                def allowed(a,b):
                    disk_guard(store.path)
                    return quota.reserve("ctrader_history","m1-"+uuid.uuid4().hex,units=1)=="granted"
                def fetch_decode(a,b):
                    sock.settimeout(3);sock.sendall(frame({"payloadType":51,"payload":{}}));time.sleep(.25)
                    p=fetch(sock,stream,aid,sid,a,b);acquired=time.time_ns()//1_000_000
                    bars,more=decode(p,aid,sid,a,b,acquired)
                    return bars,more,acquired
                return process_windows(windows,fetch_decode,lambda bars,acquired,a,b:persist(store,bars,acquired),allowed)
    finally:os.close(fd)

def main():
    p=argparse.ArgumentParser();p.add_argument("--root",type=Path,required=True)
    p.add_argument("--window",nargs=2,type=int,action="append",required=True);a=p.parse_args()
    try:
        r=run(a.root,[tuple(w) for w in a.window]);print(json.dumps(r));return 2 if r["unresolved"] else 0
    except Exception as e:
        print("M1 import failed:",type(e).__name__,file=sys.stderr);return 1
if __name__=="__main__":raise SystemExit(main())
