"""R2-NEW.052: versioned CFTC category archive, separate from existing COT series."""
import argparse,hashlib,json,re,shutil
from datetime import date,datetime,timedelta,timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request,build_opener
from engine.storage import Store,stamp
from engine.quota import QuotaManager
from collectors.cot import count
from collectors.cot_live import CODES,HOST,NoRedirect,now_utc
VERSION="R2-NEW.052"
IDS={"tff":"gpe5-46if","disagg":"72hh-3qpy","legacy":"6dca-aqww"}
SCOPE={**CODES,"legacy":tuple(dict.fromkeys(CODES["tff"]+CODES["disagg"]))}
MAX_ROWS=3000
MAX_BYTES=12000000
# API names vary between datasets; preserve the official original names.
GROUPS={
 "tff":{
 "dealer":("dealer_positions_long_all","dealer_positions_short_all","dealer_positions_spread_all"),
 "asset_manager":("asset_mgr_positions_long","asset_mgr_positions_short","asset_mgr_positions_spread"),
 "leveraged_money":("lev_money_positions_long","lev_money_positions_short","lev_money_positions_spread"),
 "other_reportables":("other_rept_positions_long","other_rept_positions_short","other_rept_positions_spread"),
 "nonreportables":("nonrept_positions_long_all","nonrept_positions_short_all")},
 "disagg":{
 "producer_merchant":("prod_merc_positions_long","prod_merc_positions_short"),
 "swap_dealer":("swap_positions_long_all","swap__positions_short_all","swap__positions_spread_all"),
 "managed_money":("m_money_positions_long_all","m_money_positions_short_all","m_money_positions_spread"),
 "other_reportables":("other_rept_positions_long","other_rept_positions_short","other_rept_positions_spread"),
 "nonreportables":("nonrept_positions_long_all","nonrept_positions_short_all")},
 "legacy":{
 "noncommercial":("noncomm_positions_long_all","noncomm_positions_short_all","noncomm_postions_spread_all"),
 "commercial":("comm_positions_long_all","comm_positions_short_all"),
 "nonreportables":("nonrept_positions_long_all","nonrept_positions_short_all")}}
def bounds(start,end,at):
    a,b=date.fromisoformat(start),date.fromisoformat(end)
    if not date(2006,6,13)<=a<b<=datetime.fromisoformat(stamp(at)).date()+timedelta(days=1) or (b-a).days>1827:raise ValueError("range")
    return a,b
def url(dataset,start,end,at):
    bounds(start,end,at)
    codes=",".join("'"+c+"'" for c in SCOPE[dataset])
    select=("report_date_as_yyyy_mm_dd","cftc_contract_market_code","market_and_exchange_names","open_interest_all")+tuple(f for fs in GROUPS[dataset].values() for f in fs)
    q={"$select":",".join(select),"$where":f"report_date_as_yyyy_mm_dd >= '{start}T00:00:00' AND report_date_as_yyyy_mm_dd < '{end}T00:00:00' AND cftc_contract_market_code IN ({codes})","$order":"report_date_as_yyyy_mm_dd ASC,cftc_contract_market_code ASC","$limit":str(MAX_ROWS)}
    return HOST+"/resource/"+IDS[dataset]+".json?"+urlencode(q)
def fetch(dataset,start,end,at):
    req=Request(url(dataset,start,end,at),headers={"Accept":"application/json","User-Agent":"REMURA-COT-Categories/2.0 public research"})
    with build_opener(NoRedirect()).open(req,timeout=30) as res:
        if res.status!=200 or res.headers.get_content_type()!="application/json":raise ValueError("response")
        raw=res.read(MAX_BYTES+1)
    if len(raw)>MAX_BYTES:raise ValueError("response too large")
    return json.loads(raw),hashlib.sha256(raw).hexdigest()
def normalize(dataset,rows,start,end,received):
    received=stamp(received);bounds(start,end,received)
    if not isinstance(rows,list) or not 1<=len(rows)<MAX_ROWS:raise ValueError("empty or truncated")
    result={}
    for raw in rows:
        code=raw["cftc_contract_market_code"];d=raw["report_date_as_yyyy_mm_dd"]
        if code not in SCOPE[dataset] or not re.fullmatch(r"\d{4}-\d{2}-\d{2}T00:00:00(?:\.0{1,6})?",d) or not start<=d[:10]<end:raise ValueError("identity")
        event=stamp(d[:10]+"T00:00:00Z")
        if event>received:raise ValueError("future report")
        name=raw["market_and_exchange_names"];oi=count(raw["open_interest_all"])
        if not oi or not isinstance(name,str) or not name.strip():raise ValueError("metadata")
        positions={f:count(raw[f]) for fs in GROUPS[dataset].values() for f in fs}
        if any(v>oi for v in positions.values()):raise ValueError("position exceeds OI")
        groups={k:dict(zip(("long","short","spreading"),(positions[f] for f in fs))) for k,fs in GROUPS[dataset].items()}
        reportable=[v for k,v in groups.items() if k!="nonreportables"]
        long=sum(v["long"]+v.get("spreading",0) for v in reportable);short=sum(v["short"]+v.get("spreading",0) for v in reportable)
        flags=[]
        if long+groups["nonreportables"]["long"]!=oi or short+groups["nonreportables"]["short"]!=oi:flags.append("open_interest_mismatch")
        key=(code,event)
        if key in result:raise ValueError("duplicate market/date")
        result[key]={"schema":"remura-cot-categories-v1","dataset_id":IDS[dataset],"report_type":"futures_only","report_date":d[:10],"market_name":name,"open_interest":oi,"positions":positions,"computed_reportable_totals":{"long":long,"short":short},"categories":groups,"quality_flags":flags,"availability_basis":"first_observed_public_api","source_url":HOST+"/resource/"+IDS[dataset]+".json"}
    return received,result
def persist(store,dataset,rows,start,end,received,digest):
    received,data=normalize(dataset,rows,start,end,received)
    inserted=unchanged=0;flags=0
    with store.connect() as c:
        c.execute("BEGIN IMMEDIATE")
        for (code,event),p in sorted(data.items()):
            series="cot_categories_"+dataset+"_v1"
            old=c.execute("SELECT revision,payload,received_at FROM observations WHERE source='cftc' AND instrument=? AND series=? AND event_at=? AND synthetic=0 ORDER BY revision DESC LIMIT 1",(code,series,event)).fetchone()
            flags+=bool(p["quality_flags"])
            if old:
                prev=json.loads(old[1]);prev.pop("response_sha256",None)
                if old[2]>received:raise ValueError("out of order")
                if prev==p:unchanged+=1;continue
                if old[2]==received:raise ValueError("conflict")
            p["response_sha256"]=digest
            c.execute("INSERT INTO observations VALUES (?,?,?,?,?,?,?,?,0)",("cftc",code,series,event,received,received,old[0]+1 if old else 0,json.dumps(p,sort_keys=True,separators=(",",":"),allow_nan=False)))
            inserted+=1
    return {"status":"ok","inserted":inserted,"unchanged":unchanged,"flagged_rows":flags,"contracts":len({k[0] for k in data}),"first_report":min(k[1][:10] for k in data),"last_report":max(k[1][:10] for k in data),"position_fields":sum(map(len,GROUPS[dataset].values()))}
def collect(store,quota,dataset,start,end,*,transport=fetch,clock=now_utc):
    at=clock();url(dataset,start,end,at)
    decision=quota.reserve("cftc",f"cot-categories-v1:{dataset}:{start}:{end}",now=at)
    if decision!="granted":return {"status":decision}
    rows,digest=transport(dataset,start,end,at)
    return persist(store,dataset,rows,start,end,clock(),digest)
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--root",type=Path,required=True);p.add_argument("--dataset",choices=IDS,required=True);p.add_argument("--start",required=True);p.add_argument("--end",required=True)
    a=p.parse_args();db=a.root/"data/remura.sqlite"
    if not db.is_file() or shutil.disk_usage(db.parent).free<12*1024**3:raise SystemExit("storage review")
    store=Store(db)
    try:r=collect(store,QuotaManager(store,a.root/"config/quotas.json"),a.dataset,a.start,a.end)
    except Exception as e:print(json.dumps({"status":"error","type":type(e).__name__,"detail":str(e)[:160]}));return 1
    print(json.dumps(r,sort_keys=True));return 0 if r["status"]=="ok" else 1
if __name__=="__main__":raise SystemExit(main())