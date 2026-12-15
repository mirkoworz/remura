"""Official ECB daily reference rates, separate from executable prices."""
from datetime import datetime, date, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.error import HTTPError
import hashlib, json, re
import xml.etree.ElementTree as ET
from engine.storage import Store, stamp
from engine.quota import QuotaManager

URL="https://www.ecb.europa.eu/stats/eurofxref/eurofxref-hist-90d.xml"
NS="{http://www.ecb.int/vocabulary/2002-08-01/eurofxref}"
CURRENCIES=("USD","GBP","JPY","CHF","CAD","AUD","NZD")
MAX_BYTES=512000
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): return None
def clock():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")
def normalize(raw,received):
    if not isinstance(raw,bytes) or len(raw)>MAX_BYTES or b"<!DOCTYPE" in raw.upper() or b"<!ENTITY" in raw.upper():
        raise ValueError("invalid XML size or declaration")
    root=ET.fromstring(raw)
    today=date.fromisoformat(stamp(received)[:10])
    result={}
    dates=set()
    for day in root.findall(".//"+NS+"Cube[@time]"):
        d=date.fromisoformat(day.attrib["time"])
        if not today-timedelta(days=100)<=d<=today or d in dates:
            raise ValueError("unexpected report date")
        dates.add(d); found=set()
        for row in day.findall(NS+"Cube[@currency]"):
            code=row.attrib["currency"]
            if code not in CURRENCIES:continue
            if code in found:raise ValueError("duplicate currency")
            found.add(code)
            v=row.attrib.get("rate","")
            if not re.fullmatch(r"[0-9]{1,9}(?:\.[0-9]{1,12})?",v):raise ValueError("invalid rate")
            n=Decimal(v)
            if n<=0:raise ValueError("nonpositive rate")
            result[("EUR"+code,d.isoformat()+"T00:00:00.000000+00:00")]={"rate":format(n.normalize(),"f"),"base":"EUR","quote":code,"kind":"official_reference_rate","event_precision":"day","availability_basis":"first_observed_public_feed","source_url":URL,"attribution":"European Central Bank","volume":None,"delta":None}
        if found!=set(CURRENCIES):raise ValueError("incomplete daily currency coverage")
    if not 1<=len(dates)<=100:raise ValueError("missing or oversized date coverage")
    return result
def download():
    req=Request(URL,headers={"Accept":"application/xml,text/xml","User-Agent":"REMURA-FX-reference/2.0"})
    with build_opener(NoRedirect()).open(req,timeout=20) as r:
        if r.status!=200:raise ValueError("HTTP status")
        raw=r.read(MAX_BYTES+1)
    if len(raw)>MAX_BYTES:raise ValueError("response too large")
    return raw
def collect(store,quota,request_id,*,fetch=download,now=clock):
    decision=quota.reserve("ecb",request_id,now=now())
    if decision!="granted":return {"status":decision}
    try:raw=fetch()
    except HTTPError as exc:return {"status":"http_error","http_status":exc.code,"retry_after":exc.headers.get("Retry-After")}
    received=stamp(now())
    rows=normalize(raw,received)
    digest=hashlib.sha256(raw).hexdigest()
    inserted=unchanged=0
    with store.connect() as c:
        c.execute("BEGIN IMMEDIATE")
        for (pair,event),p in sorted(rows.items()):
            old=c.execute("""SELECT revision,payload,received_at FROM observations WHERE source='ecb' AND instrument=? AND series='fx_reference_daily' AND event_at=? AND synthetic=0 ORDER BY revision DESC LIMIT 1""",(pair,event)).fetchone()
            if old:
                if received<old[2]:raise ValueError("out of order capture")
                previous=json.loads(old[1]);previous.pop("response_sha256",None)
                if previous==p:unchanged+=1;continue
                if received==old[2]:raise ValueError("simultaneous conflicting capture")
            p["response_sha256"]=digest
            c.execute("INSERT INTO observations VALUES (?,?,?,?,?,?,?,?,?)",("ecb",pair,"fx_reference_daily",event,received,received,old[0]+1 if old else 0,json.dumps(p,sort_keys=True,separators=(",",":")),0))
            inserted+=1
    return {"status":"ok","inserted":inserted,"unchanged":unchanged,"currencies":len({k[0] for k in rows}),"dates":len({k[1] for k in rows}),"first_date":min(k[1][:10] for k in rows),"last_date":max(k[1][:10] for k in rows),"response_sha256":digest}
def main():
    import argparse
    p=argparse.ArgumentParser();p.add_argument("--root",type=Path,required=True);p.add_argument("--run-id",required=True);a=p.parse_args()
    s=Store(a.root/"data/remura.sqlite");s.init()
    result=collect(s,QuotaManager(s,a.root/"config/quotas.json"),a.run_id)
    print(json.dumps(result,sort_keys=True))
    return 0 if result["status"] in ("ok","duplicate") else 1
if __name__=="__main__":raise SystemExit(main())
