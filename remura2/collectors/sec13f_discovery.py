"""R2-NEW.064: SEC submissions monitoring, separate from holdings import."""
import argparse,hashlib,json,os,re,shutil,zlib
from datetime import date,datetime,timezone
from pathlib import Path
from urllib.request import Request,build_opener,ProxyHandler
from collectors.sec13f import load,validate_contact,NoRedirect,now
from engine.storage import Store,stamp
from engine.quota import QuotaManager
VERSION="R2-NEW.064"
MANAGERS=("1067983","1350694","2012383","102909")
FORMS=("13F-HR","13F-HR/A","13F-NT","13F-NT/A")
MAX_BYTES=8_000_000
SCHEMA="""CREATE TABLE IF NOT EXISTS sec_discovery_captures(id TEXT PRIMARY KEY,cik TEXT NOT NULL,received_at TEXT NOT NULL,sha256 TEXT NOT NULL,raw_bytes INTEGER NOT NULL,compressed BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS sec_discovery_receipts(cik TEXT NOT NULL,utc_day TEXT NOT NULL,received_at TEXT NOT NULL,capture_id TEXT NOT NULL REFERENCES sec_discovery_captures(id),PRIMARY KEY(cik,utc_day));
CREATE TABLE IF NOT EXISTS sec_discovery_filings(capture_id TEXT NOT NULL REFERENCES sec_discovery_captures(id),accession TEXT NOT NULL,form TEXT NOT NULL,report_period TEXT NOT NULL,filing_date TEXT NOT NULL,primary_document TEXT NOT NULL,PRIMARY KEY(capture_id,accession));"""
def url(cik):
    if cik not in MANAGERS:raise ValueError("CIK scope")
    return "https://data.sec.gov/submissions/CIK"+cik.zfill(10)+".json"
def fetch(cik,contact):
    validate_contact(contact)
    req=Request(url(cik),headers={"User-Agent":"REMURA 2.0 research "+contact,"Accept":"application/json"})
    with build_opener(ProxyHandler({}),NoRedirect()).open(req,timeout=30) as r:
        if r.status!=200 or r.headers.get_content_type()!="application/json":raise ValueError("response")
        return r.read(MAX_BYTES+1)
def parse(cik,raw,at):
    url(cik)
    if not isinstance(raw,bytes) or not 1<=len(raw)<=MAX_BYTES:raise ValueError("size")
    j=json.loads(raw)
    if str(j["cik"]).lstrip("0")!=cik:raise ValueError("CIK mismatch")
    r=j["filings"]["recent"]; keys=("accessionNumber","form","reportDate","filingDate","primaryDocument")
    n=len(r["form"])
    if n>10000 or any(not isinstance(r[k],list) or len(r[k])!=n for k in keys):raise ValueError("columns")
    out={}
    for acc,form,period,filed,doc in zip(*(r[k] for k in keys)):
        if form not in FORMS:continue
        if not re.fullmatch(r"\d{10}-\d{2}-\d{6}",acc) or acc in out or not re.fullmatch(r"(?:[A-Za-z0-9_-]+/)?[A-Za-z0-9_.-]+",doc):raise ValueError("identity")
        if not date.fromisoformat(period)<=date.fromisoformat(filed)<=date.fromisoformat(stamp(at)[:10]):raise ValueError("dates")
        out[acc]=(form,period,filed,doc)
    return out
def store_capture(archive,cik,raw,received):
    rows=parse(cik,raw,received);digest=hashlib.sha256(raw).hexdigest();ident=cik+":"+digest
    archive.init()
    with archive.connect() as c:
        c.executescript(SCHEMA)
        c.execute("BEGIN IMMEDIATE")
        exists=c.execute("SELECT 1 FROM sec_discovery_captures WHERE id=?",(ident,)).fetchone()
        if not exists:
            c.execute("INSERT INTO sec_discovery_captures VALUES (?,?,?,?,?,?)",(ident,cik,received,digest,len(raw),zlib.compress(raw)))
            c.executemany("INSERT INTO sec_discovery_filings VALUES (?,?,?,?,?,?)",[(ident,a,*v) for a,v in rows.items()])
        c.execute("INSERT INTO sec_discovery_receipts VALUES (?,?,?,?)",(cik,received[:10],received,ident))
    return {"status":"ok","cik":cik,"filings":len(rows),"new_snapshot":not bool(exists)}
def collect(archive,quota,cik,contact,*,transport=fetch,clock=now):
    at=stamp(clock());url(cik)
    if shutil.disk_usage(archive.path.parent).free<12*1024**3 or (archive.path.exists() and archive.path.stat().st_size>=64*1024**2):raise ValueError("storage")
    archive.init()
    with archive.connect() as c:
        c.executescript(SCHEMA)
        if c.execute("SELECT 1 FROM sec_discovery_receipts WHERE cik=? AND utc_day=?",(cik,at[:10])).fetchone():return {"status":"already_captured","cik":cik}
    if quota.reserve("sec13f","sec-discovery:"+cik+":"+at[:10],now=at)!="granted":return {"status":"quota_not_granted","cik":cik}
    raw=transport(cik,contact);received=stamp(clock())
    if received<at or received[:10]!=at[:10]:raise ValueError("clock")
    return store_capture(archive,cik,raw,received)
def plan(at):
    d=date.fromisoformat(stamp(at)[:10])
    return MANAGERS[d.weekday()%len(MANAGERS)]
def main():
    p=argparse.ArgumentParser();p.add_argument("--root",type=Path,required=True);p.add_argument("--manager",choices=MANAGERS);p.add_argument("--plan-only",action="store_true");a=p.parse_args()
    cik=a.manager or plan(now())
    if a.plan_only:print(json.dumps({"version":VERSION,"cik":cik,"url":url(cik)}));return 0
    os.umask(0o077)
    try:
        private=a.root/"private"
        result=collect(Store(private/"sec13f-discovery.sqlite"),QuotaManager(Store(a.root/"data/remura.sqlite"),a.root/"config/quotas.json"),cik,load(private))
        print(json.dumps(result));return 0 if result["status"] in ("ok","already_captured") else 1
    except Exception as e:print(json.dumps({"status":"error","type":type(e).__name__}));return 1
if __name__=="__main__":raise SystemExit(main())
