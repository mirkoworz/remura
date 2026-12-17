"""R2-NEW.058: updated Treasury auction endpoint, native fields kept separate."""
import argparse,hashlib,json,os,re,shutil,zlib
from datetime import datetime
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request,build_opener
from collectors.treasury_auctions import Reject,NoRedirect,now,day,number,LIMIT,MAX_BYTES,SCHEMA
from engine.storage import Store,stamp
from engine.quota import QuotaManager
BASE="https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v1/accounting/od/treasury_securities_auctions_v2"
KEYS=("record_date","cusip","comp_auction_close_date","security_type","security_desc","security_term","issue_date","maturity_date","inflation_protected","floating_rate")
AMOUNTS=("offering_amt","grand_total_par_awarded","grand_total_par_recog","prim_deal_comp_par_awarded","dir_bid_comp_par_awarded","indir_bid_comp_par_awarded")
RATES=("bid_to_cover_ratio","high_yield","investment_rate")
FIELDS=KEYS+AMOUNTS+RATES
def query(a,b,at):
    if not day(a)<=day(b)<=datetime.fromisoformat(stamp(at)).date() or (day(b)-day(a)).days>400:raise Reject("window")
    return BASE+"?"+urlencode({"fields":",".join(FIELDS),"filter":f"comp_auction_close_date:gte:{a},comp_auction_close_date:lte:{b}","sort":"comp_auction_close_date,cusip","page[size]":LIMIT,"page[number]":1})
def fetch(a,b,at):
    req=Request(query(a,b,at),headers={"Accept":"application/json","User-Agent":"REMURA-Treasury/2.0 public research"})
    with build_opener(NoRedirect()).open(req,timeout=30) as r:
        if r.status!=200 or r.headers.get_content_type()!="application/json":raise Reject("response")
        return r.read(MAX_BYTES+1)
def normalize(raw,a,b):
    if not isinstance(raw,bytes) or not 1<=len(raw)<=MAX_BYTES:raise Reject("size")
    j=json.loads(raw);rows=j["data"];m=j["meta"]
    if not isinstance(rows,list) or not 1<=len(rows)<LIMIT or int(m["total-count"])!=len(rows) or int(m["total-pages"])!=1:raise Reject("pagination")
    out={}
    for r in rows:
        d=r["comp_auction_close_date"];c=r["cusip"]
        if not day(a)<=day(d)<=day(b) or not re.fullmatch(r"[A-Z0-9]{9}",c) or (d,c) in out:raise Reject("identity")
        if any(k not in r for k in FIELDS):raise Reject("fields")
        p={k:r[k] for k in KEYS}
        p.update({k:number(r[k],True) for k in AMOUNTS})
        p.update({k:number(r[k],k=="bid_to_cover_ratio") for k in RATES})
        p["quality_flags"]=[]
        if any(p[k] is None for k in AMOUNTS[-3:]):p["quality_flags"].append("bidder_breakdown_missing")
        if p["grand_total_par_awarded"] is None:p["quality_flags"].append("result_not_available")
        out[d,c]=p
    return out
def collect(store,quota,a,b,*,transport=fetch,clock=now):
    at=clock();query(a,b,at)
    if shutil.disk_usage(store.path.parent).free<12*1024**3 or (store.path.exists() and store.path.stat().st_size>=128*1024**2):raise Reject("storage")
    ident=hashlib.sha256(json.dumps(["updated",a,b,stamp(at)[:10]]).encode()).hexdigest()
    store.init()
    with store.connect() as c:
        c.executescript(SCHEMA)
        if c.execute("SELECT 1 FROM auction_captures WHERE id=?",(ident,)).fetchone():return {"status":"already_captured"}
    decision=quota.reserve("treasury","auctions-v2:"+ident,now=at)
    if decision!="granted":return {"status":decision}
    raw=transport(a,b,at);rows=normalize(raw,a,b);received=stamp(clock())
    if received<stamp(at):raise Reject("clock")
    with store.connect() as c:
        c.execute("BEGIN IMMEDIATE")
        c.execute("INSERT INTO auction_captures VALUES (?,?,?,?,?,?,?,?)",(ident,received,a,b,hashlib.sha256(raw).hexdigest(),len(raw),zlib.compress(raw),len(rows)))
        c.executemany("INSERT INTO auction_rows VALUES (?,?,?,?)",[(ident,d,k,json.dumps(p,sort_keys=True)) for (d,k),p in rows.items()])
    return {"status":"ok","rows":len(rows),"fields_present":sum(not p["quality_flags"] for p in rows.values()),"flagged":sum(bool(p["quality_flags"]) for p in rows.values()),"first":min(d for d,k in rows),"last":max(d for d,k in rows)}
def main():
    p=argparse.ArgumentParser();p.add_argument("--root",type=Path,required=True);p.add_argument("--start",required=True);p.add_argument("--end",required=True);a=p.parse_args()
    os.umask(0o077)
    try:
        private=a.root/"private";db=private/"treasury-auctions-updated.sqlite";main_db=a.root/"data/remura.sqlite"
        if not private.is_dir() or not main_db.is_file():raise Reject("setup")
        r=collect(Store(db),QuotaManager(Store(main_db),a.root/"config/quotas.json"),a.start,a.end)
        print(json.dumps(r));return 0 if r["status"] in ("ok","already_captured") else 1
    except Exception as e:print(json.dumps({"status":"error","type":type(e).__name__,"detail":str(e)[:160]}));return 1
if __name__=="__main__":raise SystemExit(main())