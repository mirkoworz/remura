"""R2-NEW.003: bounded public CFTC acquisition, real observations only."""
from datetime import datetime, timezone, timedelta
import hashlib
import json
from urllib.parse import urlencode
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.error import HTTPError
from pathlib import Path
from engine.storage import stamp, Store
from engine.quota import QuotaManager
from .cot import DATASETS, normalize

HOST="https://publicreporting.cftc.gov"
CODES={
 "tff":("099741","096742","097741","232741","090741","092741","112741","13874A","209742","124603","098662"),
 "disagg":("088691","084691","067651"),
}
MAX_BYTES=2_000_000
MAX_ROWS=3000
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): return None

def now_utc():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")

def build_url(dataset,at):
    dataset_id,fields=DATASETS[dataset]
    cutoff=(datetime.fromisoformat(stamp(at))-timedelta(days=60)).date().isoformat()
    codes=",".join("'"+c+"'" for c in CODES[dataset])
    select=("report_date_as_yyyy_mm_dd","cftc_contract_market_code","open_interest_all","market_and_exchange_names")+fields
    params={"$select":",".join(select),
            "$where":"report_date_as_yyyy_mm_dd >= '"+cutoff+"T00:00:00' AND cftc_contract_market_code IN ("+codes+")",
            "$order":"report_date_as_yyyy_mm_dd DESC,cftc_contract_market_code ASC","$limit":str(MAX_ROWS)}
    return HOST+"/resource/"+dataset_id+".json?"+urlencode(params)

def download(dataset,at,opener=None):
    req=Request(build_url(dataset,at),headers={"Accept":"application/json","User-Agent":"REMURA-COT/2.0 public research"})
    opener=opener or build_opener(NoRedirect()).open
    with opener(req,timeout=20) as res:
        if res.status!=200: raise ValueError("unexpected HTTP status")
        if res.headers.get_content_type()!="application/json": raise ValueError("unexpected content type")
        raw=res.read(MAX_BYTES+1)
    if len(raw)>MAX_BYTES: raise ValueError("oversized response")
    rows=json.loads(raw)
    if not isinstance(rows,list) or not 1<=len(rows)<MAX_ROWS: raise ValueError("empty, invalid or potentially truncated response")
    return rows,hashlib.sha256(raw).hexdigest()

def persist(store,dataset,rows,received,digest):
    received,normalized=normalize(dataset,rows,received)
    names={}
    for raw in rows:
        code=raw["cftc_contract_market_code"]
        if code not in CODES[dataset]: raise ValueError("unexpected contract code")
        name=raw.get("market_and_exchange_names")
        if not isinstance(name,str) or not name.strip(): raise ValueError("missing contract name")
        key=(code,stamp(raw["report_date_as_yyyy_mm_dd"][:10]+"T00:00:00Z"))
        if key in names and names[key]!=name: raise ValueError("conflicting contract name")
        names[key]=name
    inserted=unchanged=0
    with store.connect() as c:
        c.execute("BEGIN IMMEDIATE")
        for (code,event),p in sorted(normalized.items()):
            p.update({"availability_basis":"first_observed_public_api","market_name":names[(code,event)],
                      "source_url":HOST+"/resource/"+DATASETS[dataset][0]+".json"})
            body=json.dumps(p,sort_keys=True,separators=(",",":"),allow_nan=False)
            old=c.execute("""SELECT revision,payload,received_at FROM observations WHERE
              source='cftc' AND instrument=? AND series=? AND event_at=? AND synthetic=0
              ORDER BY revision DESC LIMIT 1""",(code,"cot_"+dataset,event)).fetchone()
            if old and received<old[2]: raise ValueError("out-of-order capture")
            if old:
                previous=json.loads(old[1]);previous.pop("response_sha256",None)
                if previous==p: unchanged+=1;continue
                if received==old[2]: raise ValueError("simultaneous conflicting capture")
            p["response_sha256"]=digest
            body=json.dumps(p,sort_keys=True,separators=(",",":"),allow_nan=False)
            c.execute("INSERT INTO observations VALUES (?,?,?,?,?,?,?,?,?)",
                     ("cftc",code,"cot_"+dataset,event,received,received,old[0]+1 if old else 0,body,0))
            inserted+=1
    return {"inserted":inserted,"unchanged":unchanged,"contracts":len({k[0] for k in normalized}),
            "markets":sorted({(k[0],names[k]) for k in normalized}),"latest_report":max(k[1][:10] for k in normalized)}

def collect(store,quota,dataset,request_id,*,fetch=download,clock=now_utc):
    if dataset not in DATASETS: raise ValueError("unknown dataset")
    start=clock()
    decision=quota.reserve("cftc",request_id,now=start)
    if decision!="granted": return {"status":decision}
    try:
        rows,digest=fetch(dataset,start)
    except HTTPError as exc:
        return {"status":"http_error","http_status":exc.code,"retry_after":exc.headers.get("Retry-After")}
    received=clock()
    return {"status":"ok",**persist(store,dataset,rows,received,digest)}

def main():
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument("--root",type=Path,required=True)
    parser.add_argument("--run-id",required=True)
    args=parser.parse_args()
    store=Store(args.root/"data/remura.sqlite")
    store.init()
    quota=QuotaManager(store,args.root/"config/quotas.json")
    results={}
    for dataset in DATASETS:
        try:
            result=collect(store,quota,dataset,args.run_id+":"+dataset)
        except (OSError,ValueError,TypeError,KeyError) as exc:
            result={"status":"error","error_type":type(exc).__name__,"detail":str(exc)[:200]}
        results[dataset]=result
        if result.get("http_status")==429: break
    print(json.dumps(results,sort_keys=True))
    return 0 if len(results)==len(DATASETS) and all(v["status"]=="ok" for v in results.values()) else 1
if __name__=="__main__": raise SystemExit(main())
