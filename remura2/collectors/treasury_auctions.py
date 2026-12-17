"""R2-NEW.058: Treasury auction allotments from public Fiscal Data API."""
import argparse,decimal,hashlib,json,os,re,shutil,zlib
from datetime import date,datetime,timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request,build_opener,HTTPRedirectHandler
from engine.storage import Store,stamp
from engine.quota import QuotaManager
VERSION="R2-NEW.058"
BASE="https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v1/accounting/od/auctions_query"
KEYS=("cusip","auction_date","security_type","security_term","issue_date","maturity_date","inflation_index_security","floating_rate")
AMOUNTS=("offering_amt","total_tendered","total_accepted","comp_accepted","primary_dealer_accepted","direct_bidder_accepted","indirect_bidder_accepted")
RATES=("bid_to_cover_ratio","high_yield","high_investment_rate")
FIELDS=KEYS+AMOUNTS+RATES
LIMIT=4000; MAX_BYTES=4*1024**2
SCHEMA="""CREATE TABLE IF NOT EXISTS auction_captures(id TEXT PRIMARY KEY,received_at TEXT NOT NULL,start_date TEXT NOT NULL,end_date TEXT NOT NULL,sha256 TEXT NOT NULL,raw_bytes INTEGER NOT NULL,compressed BLOB NOT NULL,rows INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS auction_rows(capture_id TEXT NOT NULL REFERENCES auction_captures(id),auction_date TEXT NOT NULL,cusip TEXT NOT NULL,payload TEXT NOT NULL,PRIMARY KEY(capture_id,auction_date,cusip));"""
class Reject(ValueError):pass
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*a,**k):return None
def now():return datetime.now(timezone.utc).isoformat()
def day(s):
    if not isinstance(s,str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}",s):raise Reject("date")
    return date.fromisoformat(s)
def url(a,b,at):
    if not date(2008,4,7)<=day(a)<=day(b)<=datetime.fromisoformat(stamp(at)).date() or (day(b)-day(a)).days>1830:raise Reject("window")
    return BASE+"?"+urlencode({"fields":",".join(FIELDS),"filter":f"auction_date:gte:{a},auction_date:lte:{b}","sort":"auction_date,cusip","page[size]":LIMIT,"page[number]":1})
def fetch(a,b,at):
    req=Request(url(a,b,at),headers={"Accept":"application/json","User-Agent":"REMURA-Treasury/2.0 public research"})
    with build_opener(NoRedirect()).open(req,timeout=30) as r:
        if r.status!=200 or r.headers.get_content_type()!="application/json":raise Reject("response")
        return r.read(MAX_BYTES+1)
def number(v,nonnegative=False):
    if v is None or v in ("null",""):return None
    if not isinstance(v,str) or len(v)>64 or not re.fullmatch(r"[+-]?\d+(?:\.\d+)?",v):raise Reject("number")
    n=decimal.Decimal(v)
    if abs(n)>decimal.Decimal("1e16") or (nonnegative and n<0):raise Reject("range")
    return v
def normalize(raw,a,b):
    if not isinstance(raw,bytes) or not 1<=len(raw)<=MAX_BYTES:raise Reject("size")
    j=json.loads(raw);rows=j["data"];m=j["meta"]
    if not isinstance(rows,list) or not 1<=len(rows)<LIMIT or int(m["total-count"])!=len(rows) or int(m["total-pages"])!=1:raise Reject("pagination")
    out={}
    for r in rows:
        d=r["auction_date"];c=r["cusip"]
        if not day(a)<=day(d)<=day(b) or not re.fullmatch(r"[A-Z0-9]{9}",c) or (d,c) in out:raise Reject("identity")
        if any(k not in r for k in FIELDS):raise Reject("fields")
        if r["security_type"] not in ("Bill","Note","Bond") or not isinstance(r["security_term"],str):raise Reject("security")
        p={k:r[k] for k in KEYS}
        p.update({k:number(r[k],True) for k in AMOUNTS})
        p.update({k:number(r[k],k=="bid_to_cover_ratio") for k in RATES})
        flags=[];parts=[p[k] for k in AMOUNTS[-3:]]
        if p["comp_accepted"] is None or any(x is None for x in parts):flags.append("bidder_breakdown_missing")
        elif sum(map(decimal.Decimal,parts))!=decimal.Decimal(p["comp_accepted"]):flags.append("competitive_allotment_mismatch")
        if p["total_accepted"] is None:flags.append("result_not_available")
        p["quality_flags"]=flags
        out[d,c]=p
    return out
def collect(store,quota,a,b,*,transport=fetch,clock=now):
    at=clock();url(a,b,at)
    if shutil.disk_usage(store.path.parent).free<12*1024**3 or (store.path.exists() and store.path.stat().st_size>=128*1024**2):raise Reject("storage")
    ident=hashlib.sha256(json.dumps([a,b,stamp(at)[:10]]).encode()).hexdigest()
    store.init()
    with store.connect() as c:
        c.executescript(SCHEMA)
        if c.execute("SELECT 1 FROM auction_captures WHERE id=?",(ident,)).fetchone():return {"status":"already_captured"}
    decision=quota.reserve("treasury","auctions-v1:"+ident,now=at)
    if decision!="granted":return {"status":decision}
    raw=transport(a,b,at);rows=normalize(raw,a,b);received=stamp(clock())
    if received<stamp(at):raise Reject("clock")
    with store.connect() as c:
        c.execute("BEGIN IMMEDIATE")
        c.execute("INSERT INTO auction_captures VALUES (?,?,?,?,?,?,?,?)",(ident,received,a,b,hashlib.sha256(raw).hexdigest(),len(raw),zlib.compress(raw),len(rows)))
        c.executemany("INSERT INTO auction_rows VALUES (?,?,?,?)",[(ident,d,k,json.dumps(p,sort_keys=True)) for (d,k),p in rows.items()])
    return {"status":"ok","rows":len(rows),"complete_breakdowns":sum(not p["quality_flags"] for p in rows.values()),"flagged":sum(bool(p["quality_flags"]) for p in rows.values()),"first":min(d for d,k in rows),"last":max(d for d,k in rows)}
def main():
    p=argparse.ArgumentParser();p.add_argument("--root",type=Path,required=True);p.add_argument("--start",required=True);p.add_argument("--end",required=True);a=p.parse_args()
    os.umask(0o077)
    try:
        private=a.root/"private";db=private/"treasury-auctions.sqlite";main_db=a.root/"data/remura.sqlite"
        if not private.is_dir() or not main_db.is_file():raise Reject("setup")
        r=collect(Store(db),QuotaManager(Store(main_db),a.root/"config/quotas.json"),a.start,a.end)
        print(json.dumps(r));return 0 if r["status"] in ("ok","already_captured") else 1
    except Exception as e:print(json.dumps({"status":"error","type":type(e).__name__,"detail":str(e)[:160]}));return 1
if __name__=="__main__":raise SystemExit(main())