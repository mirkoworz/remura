"""R2-NEW.046: bounded historical CFTC Futures Only acquisition."""
import argparse
import hashlib
import json
import shutil
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, build_opener
from engine.storage import Store
from engine.quota import QuotaManager
from collectors.cot import DATASETS
from collectors.cot_live import CODES, HOST, MAX_ROWS, MAX_BYTES, NoRedirect, persist, now_utc

VERSION="R2-NEW.046"

def window(start,end,at):
    a,b=date.fromisoformat(start),date.fromisoformat(end)
    if not date(2006,6,13)<=a<b<=datetime.fromisoformat(at).date() or (b-a).days>1827:
        raise ValueError("invalid bounded historical range")
    return a,b

def url(dataset,start,end,at):
    window(start,end,at)
    ident,fields=DATASETS[dataset]
    select=("report_date_as_yyyy_mm_dd","cftc_contract_market_code","open_interest_all","market_and_exchange_names")+fields
    codes=",".join("'"+c+"'" for c in CODES[dataset])
    q={"$select":",".join(select),"$where":f"report_date_as_yyyy_mm_dd >= '{start}T00:00:00' AND report_date_as_yyyy_mm_dd < '{end}T00:00:00' AND cftc_contract_market_code IN ({codes})","$order":"report_date_as_yyyy_mm_dd ASC,cftc_contract_market_code ASC","$limit":str(MAX_ROWS)}
    return HOST+"/resource/"+ident+".json?"+urlencode(q)

def fetch(dataset,start,end,at,opener=None):
    req=Request(url(dataset,start,end,at),headers={"Accept":"application/json","User-Agent":"REMURA-COT-History/2.0 public research"})
    op=opener or build_opener(NoRedirect()).open
    with op(req,timeout=30) as res:
        if res.status!=200 or res.headers.get_content_type()!="application/json":raise ValueError("unexpected response")
        raw=res.read(MAX_BYTES+1)
    if len(raw)>MAX_BYTES:raise ValueError("oversized response")
    rows=json.loads(raw)
    if not isinstance(rows,list) or not 1<=len(rows)<MAX_ROWS:raise ValueError("empty or possibly truncated response")
    return rows,hashlib.sha256(raw).hexdigest()

def validate_rows(dataset,rows,start,end):
    if not isinstance(rows,list) or not 1<=len(rows)<MAX_ROWS:raise ValueError("invalid count")
    for row in rows:
        d=row["report_date_as_yyyy_mm_dd"][:10]
        if not start<=d<end or row["cftc_contract_market_code"] not in CODES[dataset]:raise ValueError("unexpected row scope")

def collect(store,quota,dataset,start,end,*,transport=fetch,clock=now_utc):
    at=clock()
    window(start,end,at)
    if dataset not in DATASETS:raise ValueError("dataset")
    req=f"cot-history-v1:{dataset}:{start}:{end}"
    decision=quota.reserve("cftc",req,now=at)
    if decision!="granted":return {"status":decision}
    rows,digest=transport(dataset,start,end,at)
    validate_rows(dataset,rows,start,end)
    received=clock()
    result=persist(store,dataset,rows,received,digest)
    return {"status":"ok","start":start,"end_exclusive":end,"received_at":received,"rows":len(rows),"response_sha256":digest,**result}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True);p.add_argument("--start",required=True);p.add_argument("--end",required=True)
    p.add_argument("--dataset",choices=tuple(DATASETS),required=True)
    a=p.parse_args();db=a.root/"data/remura.sqlite"
    if not db.is_file() or shutil.disk_usage(db.parent).free<12*1024**3:raise SystemExit("storage review")
    store=Store(db)
    # This one-shot import uses the existing shared ledger and leaves scheduled live collector unchanged.
    result=collect(store,QuotaManager(store,a.root/"config/quotas.json"),a.dataset,a.start,a.end)
    print(json.dumps(result,sort_keys=True))
    return 0 if result["status"]=="ok" else 1
if __name__=="__main__":raise SystemExit(main())