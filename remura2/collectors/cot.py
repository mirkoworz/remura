"""R2-NEW.002: offline COT fixture collector, no network or order execution."""
from datetime import date
import json
import re
from engine.storage import stamp

DATASETS = {
 "tff": ("gpe5-46if", ("asset_mgr_positions_long","asset_mgr_positions_short",
                       "lev_money_positions_long","lev_money_positions_short")),
 "disagg": ("72hh-3qpy", ("m_money_positions_long_all","m_money_positions_short_all",
                         "prod_merc_positions_long","prod_merc_positions_short")),
}
MAX_ROWS=3000

def count(value):
    if type(value) is int:
        n=value
    elif isinstance(value,str) and re.fullmatch(r"[0-9]{1,12}",value):
        n=int(value)
    else:
        raise ValueError("invalid position count")
    if not 0<=n<=100_000_000_000:
        raise ValueError("position count out of range")
    return n

def normalize(dataset,rows,received_at):
    if dataset not in DATASETS or not isinstance(rows,list) or not 1<=len(rows)<=MAX_ROWS:
        raise ValueError("invalid dataset or size")
    received=stamp(received_at)
    dataset_id,fields=DATASETS[dataset]
    result={}
    for raw in rows:
        if not isinstance(raw,dict): raise ValueError("invalid row")
        code=raw.get("cftc_contract_market_code")
        if not isinstance(code,str) or not re.fullmatch(r"[0-9A-Z]{6}",code):
            raise ValueError("invalid market code")
        raw_date=raw.get("report_date_as_yyyy_mm_dd","")
        if not isinstance(raw_date,str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}(?:T00:00:00(?:\.0{1,6})?)?",raw_date):
            raise ValueError("invalid report date")
        report=date.fromisoformat(raw_date[:10]).isoformat()
        event=stamp(report+"T00:00:00Z")
        if event>received: raise ValueError("future report")
        try:
            oi=count(raw["open_interest_all"])
            positions={f:count(raw[f]) for f in fields}
        except KeyError as exc:
            raise ValueError("missing field") from exc
        if not oi or any(n>oi for n in positions.values()):
            raise ValueError("inconsistent open interest")
        payload={"dataset_id":dataset_id,"report_date":report,"event_precision":"day",
                 "availability_basis":"fixture_first_observed","open_interest":oi,
                 "positions":positions}
        key=(code,event)
        if key in result and result[key]!=payload: raise ValueError("conflicting duplicate")
        result[key]=payload
    return received,result

def collect_fixture(store,quota,dataset,request_id,fetch,received_at):
    """Use a supplied local test fixture; never pass a live transport."""
    if dataset not in DATASETS: raise ValueError("unknown dataset")
    decision=quota.reserve("synthetic",request_id,now=received_at)
    if decision!="granted": return {"status":decision,"inserted":0,"unchanged":0}
    received,rows=normalize(dataset,fetch(dataset),received_at)
    inserted=unchanged=0
    source="cftc_fixture"
    series="cot_"+dataset
    with store.connect() as c:
        c.execute("BEGIN IMMEDIATE")
        for (code,event),payload in sorted(rows.items()):
            body=json.dumps(payload,sort_keys=True,separators=(",",":"),allow_nan=False)
            old=c.execute("""SELECT revision,payload,received_at FROM observations
              WHERE source=? AND instrument=? AND series=? AND event_at=? AND synthetic=1
              ORDER BY revision DESC LIMIT 1""",(source,code,series,event)).fetchone()
            if old and received<old[2]: raise ValueError("out-of-order capture")
            if old and old[1]==body:
                unchanged+=1
                continue
            if old and received==old[2]: raise ValueError("conflicting simultaneous capture")
            revision=old[0]+1 if old else 0
            c.execute("INSERT INTO observations VALUES (?,?,?,?,?,?,?,?,?)",
                      (source,code,series,event,received,received,revision,body,1))
            inserted+=1
    return {"status":"ok","inserted":inserted,"unchanged":unchanged}

def latest_as_of(store,dataset,cutoff):
    """One latest eligible revision per contract/report date, fixture data only."""
    if dataset not in DATASETS: raise ValueError("unknown dataset")
    rows=store.as_of("cftc_fixture","cot_"+dataset,cutoff,synthetic=True)
    latest={}
    for row in rows:
        key=(row[0],row[1])
        if key not in latest or row[3]>latest[key][3]: latest[key]=row
    return [latest[k] for k in sorted(latest)]
