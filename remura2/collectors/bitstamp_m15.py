"""Bitstamp public EUR/USD M15 pilot for private analysis; no orders or redistribution."""
from datetime import datetime, timezone, timedelta
from pathlib import Path
from decimal import Decimal
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.error import HTTPError
import hashlib,json,re
from engine.storage import Store,stamp
from engine.quota import QuotaManager
from engine.market_bars import validate_bar
URL="https://www.bitstamp.net/api/v2/ohlc/eurusd/?step=900&limit=192&exclude_current_candle=true"
MAX_BYTES=512000
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None
def clock():return datetime.now(timezone.utc).isoformat(timespec="microseconds")
def normalize(raw,received,requested):
    if not isinstance(raw,bytes) or len(raw)>MAX_BYTES:raise ValueError("invalid response size")
    obj=json.loads(raw)
    if not isinstance(obj,dict) or not isinstance(obj.get("data"),dict):raise ValueError("invalid response")
    data=obj["data"]
    if data.get("pair") not in ("EUR/USD","EURUSD","eurusd"):raise ValueError("unexpected market")
    rows=data.get("ohlc")
    if not isinstance(rows,list) or not 1<=len(rows)<=192:raise ValueError("invalid row count")
    r=datetime.fromisoformat(stamp(received)); req=datetime.fromisoformat(stamp(requested))
    if r<req:raise ValueError("invalid request chronology")
    result={}
    for item in rows:
        t=item["timestamp"]
        if not isinstance(t,str) or not re.fullmatch(r"[0-9]{1,11}",t):raise ValueError("invalid timestamp")
        start=datetime.fromtimestamp(int(t),timezone.utc);end=start+timedelta(minutes=15)
        if start<req-timedelta(days=4) or end>req:raise ValueError("future, open or unexpected historical bar")
        b=validate_bar(start=start.isoformat(),end=end.isoformat(),received=received,interval_seconds=900,
            ohlc=[item[k] for k in ("open","high","low","close")],volume_kind="traded",volume_unit="EUR",volume=item["volume"])
        b.update({"venue":"Bitstamp","market":"EUR/USD","market_scope":"single_venue_spot","source_url":URL,
                  "availability_basis":"first_observed_public_api","usage_scope":"private_research_no_redistribution"})
        key=b["end"]
        if key in result:raise ValueError("duplicate interval")
        result[key]=b
    return result
def download():
    req=Request(URL,headers={"Accept":"application/json","User-Agent":"REMURA-private-research/2.0"})
    with build_opener(NoRedirect()).open(req,timeout=20) as res:
        if res.status!=200:raise ValueError("HTTP status")
        if res.headers.get_content_type()!="application/json":raise ValueError("unexpected content type")
        raw=res.read(MAX_BYTES+1)
    if len(raw)>MAX_BYTES:raise ValueError("oversized response")
    return raw
def collect(store,quota,request_id,*,fetch=download,now=clock):
    requested=now()
    decision=quota.reserve("bitstamp",request_id,now=requested)
    if decision!="granted":return {"status":decision}
    try:raw=fetch()
    except HTTPError as exc:return {"status":"http_error","http_status":exc.code,"retry_after":exc.headers.get("Retry-After") if exc.headers else None}
    received=stamp(now());rows=normalize(raw,received,requested)
    digest=hashlib.sha256(raw).hexdigest();inserted=unchanged=0
    with store.connect() as c:
        c.execute("BEGIN IMMEDIATE")
        for end,p in sorted(rows.items()):
            old=c.execute("""SELECT revision,payload,received_at FROM observations WHERE source='bitstamp' AND instrument='EURUSD' AND series='ohlcv_m15' AND event_at=? AND synthetic=0 ORDER BY revision DESC LIMIT 1""",(end,)).fetchone()
            if old:
                if received<old[2]:raise ValueError("out-of-order capture")
                previous=json.loads(old[1]);previous.pop("response_sha256",None)
                if previous==p:unchanged+=1;continue
                if received==old[2]:raise ValueError("conflicting simultaneous capture")
            p["response_sha256"]=digest
            c.execute("INSERT INTO observations VALUES (?,?,?,?,?,?,?,?,?)",("bitstamp","EURUSD","ohlcv_m15",end,received,received,old[0]+1 if old else 0,json.dumps(p,sort_keys=True,separators=(",",":")),0))
            inserted+=1
    ends=sorted(rows);gaps=sum(int((datetime.fromisoformat(b)-datetime.fromisoformat(a)).total_seconds())//900-1 for a,b in zip(ends,ends[1:]))
    return {"status":"ok","inserted":inserted,"unchanged":unchanged,"bars":len(ends),"first_end":ends[0],"last_end":ends[-1],"missing_intervals":gaps,"zero_volume":sum(Decimal(p["volume"])==0 for p in rows.values()),"delta_available":0}
def main():
    import argparse
    p=argparse.ArgumentParser();p.add_argument("--root",type=Path,required=True);p.add_argument("--run-id",required=True);a=p.parse_args()
    s=Store(a.root/"data/remura.sqlite");s.init()
    rid=a.run_id
    if rid=="scheduled-auto":
        t=datetime.now(timezone.utc)
        rid="scheduled-"+t.strftime("%Y-%m-%d")+f"-{t.hour//6}"
    result=collect(s,QuotaManager(s,a.root/"config/quotas.json"),rid)
    print(json.dumps(result,sort_keys=True))
    return 0 if result["status"] in ("ok","duplicate") else 1
if __name__=="__main__":raise SystemExit(main())
