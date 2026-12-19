"""R2-NEW.095: bounded monthly EIA history, separate from weekly captures."""
import argparse,decimal,hashlib,json,os,re,stat,zlib
from datetime import datetime,timezone
from pathlib import Path
from collectors import eia_energy as e
from engine.storage import Store,stamp
from engine.quota import QuotaManager
VERSION="R2-NEW.095"
SERIES={
 "NG.N9070US2.M":("dry_gas_production","MMCF"),
 "NG.N9140US2.M":("gas_total_consumption","MMCF"),
 "NG.N9100US2.M":("gas_imports","MMCF"),
 "NG.N9130US2.M":("gas_exports","MMCF"),
 "NG.N9133US2.M":("lng_exports","MMCF"),
 "NG.N5020US2.M":("gas_working_storage","MMCF"),
 "NG.RNGWHHD.M":("henry_hub_spot","$/MMBTU"),
 "PET.MCRFPUS2.M":("crude_field_production_daily_average","MBBL/D"),
 "PET.MCRIMUS1.M":("crude_imports_monthly_volume","MBBL"),
 "PET.MCREXUS1.M":("crude_exports_monthly_volume","MBBL"),
 "PET.MCESTUS1.M":("crude_commercial_ending_stocks","MBBL"),
 "PET.MCSSTUS1.M":("crude_spr_ending_stocks","MBBL"),
 "PET.MCRST_YCUOK_1.M":("cushing_crude_ending_stocks","MBBL"),
 "PET.MCRRIUS1.M":("crude_refinery_net_input_monthly_volume","MBBL"),
 "PET.RWTC.M":("wti_spot","$/BBL"),
 "PET.RBRTE.M":("brent_spot","$/BBL"),
}
def month(p):
    if not isinstance(p,str) or not re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])",p):raise e.Reject("period")
    y,m=map(int,p.split("-"))
    if not 1900<=y<=9999:raise e.Reject("period")
    return y*12+m-1
def prior(p):
    n=month(p)-1;return f"{n//12:04}-{n%12+1:02}"
def normalize(raw,series,received):
    if series not in SERIES:raise e.Reject("series")
    latest=stamp(received)[:7];month(latest)
    if not isinstance(raw,bytes) or not 1<=len(raw)<=e.MAX_BYTES:raise e.Reject("size")
    j=json.loads(raw,parse_float=decimal.Decimal,parse_constant=e.bad_constant,object_pairs_hook=e.unique)
    r=j.get("response") if isinstance(j,dict) else None
    if not isinstance(r,dict) or j.get("error") or j.get("warnings") or r.get("warnings"):raise e.Reject("response warning or error")
    if r.get("frequency")!="monthly" or r.get("dateFormat")!="YYYY-MM":raise e.Reject("frequency metadata")
    rows=r.get("data");total=r.get("total")
    if type(total) not in (str,int) or not str(total).isdigit() or not isinstance(rows,list) or not 1<=len(rows)<e.LIMIT or int(total)!=len(rows):raise e.Reject("empty/truncated")
    result=[];seen=set();descs=set();key=series.split(".")[1];expected=SERIES[series][1]
    for x in rows:
        p=x["period"];month(p)
        if p>latest or p in seen or x.get("series")!=key:raise e.Reject("identity/period")
        units=x.get("units",x.get("value-units"));desc=x.get("series-description")
        if units!=expected:raise e.Reject("unit mismatch")
        if not isinstance(desc,str) or not desc.strip() or len(desc)>300 or "value" not in x:raise e.Reject("metadata")
        seen.add(p);descs.add(desc);v=e.text_value(x["value"])
        # Current partial month is retained only in original raw response.
        if p<latest:result.append((p,key,v,units,desc))
    if len(descs)!=1 or not result:raise e.Reject("description/empty")
    return sorted(result)
def collect(store,quota,key,series,*,transport=e.fetch,clock=e.now):
    at=stamp(clock())
    if series not in SERIES:raise e.Reject("series")
    end=prior(at[:7]);start="1900-01"
    ident=hashlib.sha256(json.dumps([VERSION,series,start,end,at[:10]]).encode()).hexdigest()
    e.guard(store.path);store.init()
    with store.connect() as c:
        c.executescript(e.SCHEMA)
        if c.execute("select 1 from eia_captures where id=?",(ident,)).fetchone():return {"series":series,"status":"already_captured"}
    decision=quota.reserve("eia","eia-monthly-v2:"+ident,now=at)
    if decision!="granted":return {"series":series,"status":decision}
    p={}  # documented legacy translator returns full series; enforce local bounds
    raw=transport(series,p,key)
    if not isinstance(raw,bytes) or key.encode() in raw:raise e.Reject("response contains credential or invalid type")
    received=stamp(clock())
    if received<at or received[:7]!=at[:7]:raise e.Reject("clock")
    rows=normalize(raw,series,received);sha=hashlib.sha256(raw).hexdigest();e.guard(store.path)
    with store.connect() as c:
        c.execute("BEGIN IMMEDIATE")
        c.execute("insert into eia_captures values (?,?,?,?,?,?,?,?,?,?)",(ident,series,received,start,end,e.BASE+series,sha,len(raw),zlib.compress(raw),len(rows)))
        c.executemany("insert into eia_values values (?,?,?,?,?,?)",[(ident,*row) for row in rows])
    return {"series":series,"status":"ok","rows":len(rows),"missing":sum(v[2] is None for v in rows),"missing_months_between_bounds":month(rows[-1][0])-month(rows[0][0])+1-len(rows),"units":rows[0][3],"description":rows[0][4],"first":rows[0][0],"last":rows[-1][0],"sha256":sha}
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--root",type=Path,required=True);p.add_argument("--series",choices=SERIES,required=True);a=p.parse_args()
    os.umask(0o077)
    try:
        private=e.private_dir(a.root);db=private/"eia-monthly.sqlite";main_db=a.root/"data/remura.sqlite"
        if db.exists():
            st=db.lstat()
            if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.geteuid() or stat.S_IMODE(st.st_mode)!=0o600:raise e.Reject("archive permissions")
        if not main_db.is_file():raise e.Reject("quota database")
        result=collect(Store(db),QuotaManager(Store(main_db),a.root/"config/quotas.json"),e.load(private),a.series)
        print(json.dumps(result,sort_keys=True));return 0 if result["status"] in ("ok","already_captured") else 1
    except e.Reject as exc:
        # Fixed allowlist of error strings only; never output URL/key or server body.
        known={"http_429","http_error","transport_error","unit mismatch","frequency metadata","identity/period","metadata","description/empty","empty/truncated","response warning or error","size","response contains credential or invalid type","storage review","clock"}
        print(json.dumps({"series":a.series,"status":"error","reason":str(exc) if str(exc) in known else "validation/setup"}));return 1
    except Exception:
        print(json.dumps({"series":a.series,"status":"error","reason":"local setup/validation"}));return 1
if __name__=="__main__":raise SystemExit(main())
