"""R2-NEW.066: bounded SEC holdings queue and filing-index resolver."""
import argparse,fcntl,hashlib,json,os,re,shutil,sqlite3,stat,time,zlib
from datetime import date
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request,build_opener,ProxyHandler
from collectors import sec13f as sec
from collectors.sec13f_discovery import MANAGERS
from engine.storage import Store,stamp
from engine.quota import QuotaManager
VERSION="R2-NEW.066"
START="2026-01-01"
MAX_INDEX=2*1024**2
FORMS=("13F-HR","13F-HR/A")
SCHEMA="""CREATE TABLE IF NOT EXISTS resolved_indexes(accession TEXT PRIMARY KEY,received_at TEXT NOT NULL,source_url TEXT NOT NULL,sha256 TEXT NOT NULL,raw_bytes INTEGER NOT NULL,compressed BLOB NOT NULL,table_document TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS queue_attempts(accession TEXT NOT NULL,utc_day TEXT NOT NULL,started_at TEXT NOT NULL,status TEXT NOT NULL,detail TEXT,PRIMARY KEY(accession,utc_day));"""
def ro(path):
    return sqlite3.connect(Path(path).resolve().as_uri()+"?mode=ro",uri=True)
def candidate(row):
    cik,acc,form,period,filed,primary=row
    if cik not in MANAGERS or not re.fullmatch(r"\d{10}-\d{2}-\d{6}",acc):raise ValueError("identity")
    if form not in FORMS or not re.fullmatch(r"(?:xslForm13F_X\d+/)?primary_doc\.xml",primary):raise ValueError("document scope")
    if not date.fromisoformat(START)<=date.fromisoformat(period)<=date.fromisoformat(filed):raise ValueError("period")
    return row
def index_url(row):
    cik,acc,*_=candidate(row)
    return sec.BASE+cik+"/"+acc.replace("-","")+"/"+acc+"-index.htm"
def queue(discovery,holdings,at):
    with ro(discovery) as c:
        data=c.execute("""SELECT c.cik,f.accession,f.form,f.report_period,f.filing_date,f.primary_document
          FROM sec_discovery_filings f JOIN sec_discovery_captures c ON f.capture_id=c.id
          WHERE f.report_period>=? AND f.filing_date<=?""",(START,stamp(at)[:10])).fetchall()
    with ro(holdings) as c:
        captured={r[0] for r in c.execute("SELECT accession FROM sec13f_filings")}
    unique={}
    for row in data:
        if row[1] in unique and unique[row[1]]!=row:raise ValueError("conflicting discovery")
        unique[row[1]]=row
    notices=[r for r in unique.values() if r[2] in ("13F-NT","13F-NT/A")]
    pending=[candidate(r) for r in unique.values() if r[2] in FORMS and r[1] not in captured]
    return sorted(pending,key=lambda r:(r[4],r[1]),reverse=True),len(notices)
class IndexParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True);self.rows=[];self.row=None;self.cell=None;self.text=[];self.links=[]
    def handle_starttag(self,tag,attrs):
        if tag=="tr":self.row=[]
        elif tag=="td" and self.row is not None:self.cell=True;self.text=[];self.links=[]
        elif tag=="a" and self.cell:
            href=dict(attrs).get("href")
            if href:self.links.append(href)
    def handle_data(self,data):
        if self.cell:self.text.append(data)
    def handle_endtag(self,tag):
        if tag=="td" and self.cell:
            self.row.append((" ".join("".join(self.text).split()),tuple(self.links)));self.cell=None
        elif tag=="tr" and self.row is not None:
            self.rows.append(self.row);self.row=None;self.cell=None
def docname(href,row):
    base=urlsplit(index_url(row));u=urlsplit(href)
    if u.scheme or u.netloc:
        if u.scheme!="https" or u.netloc!="www.sec.gov":raise ValueError("document host")
    if u.query or u.fragment:raise ValueError("document URL")
    parent=base.path.rsplit("/",1)[0]+"/"
    path=u.path
    if path.startswith("/"):
        if not path.startswith(parent):raise ValueError("document directory")
        path=path[len(parent):]
    if not re.fullmatch(r"(?:xslForm13F_X\d+/)?[A-Za-z0-9_-][A-Za-z0-9_.-]*\.xml",path):raise ValueError("document name")
    return path.rsplit("/",1)[-1]
def resolve(row,raw):
    candidate(row)
    if not isinstance(raw,bytes) or not 1<=len(raw)<=MAX_INDEX:raise ValueError("index size")
    p=IndexParser();p.feed(raw.decode("utf-8-sig"));p.close()
    cover=set();tables=set()
    for cells in p.rows:
        if len(cells)<4:continue
        typ=cells[3][0].upper()
        if typ not in (row[2],"INFORMATION TABLE"):continue
        for href in cells[2][1]:
            # HTML display alternatives are not raw XML documents.
            if not urlsplit(href).path.lower().endswith(".xml"):continue
            name=docname(href,row)
            (cover if typ==row[2] else tables).add(name)
    if cover!={"primary_doc.xml"} or len(tables)!=1 or "primary_doc.xml" in tables:raise ValueError("ambiguous/missing XML")
    return next(iter(tables))
def fetch_index(row,contact):
    sec.validate_contact(contact)
    req=Request(index_url(row),headers={"User-Agent":"REMURA 2.0 research "+contact,"Accept":"text/html"})
    with build_opener(ProxyHandler({}),sec.NoRedirect()).open(req,timeout=30) as r:
        if r.status!=200 or r.headers.get_content_type()!="text/html":raise ValueError("response")
        return r.read(MAX_INDEX+1)
def remaining(quota,at):
    cfg=json.loads(quota.config.read_text())
    cap=cfg["live_providers"]["sec13f"]["daily_units"]
    with quota.store.connect() as c:
        old=c.execute("SELECT cap,used FROM budgets WHERE provider=? AND day=?",("sec13f",stamp(at)[:10])).fetchone()
    if old and old[0]!=cap:raise ValueError("quota config")
    return cap-(old[1] if old else 0)
def process(archive,state,quota,row,contact,*,get_index=fetch_index,get_doc=sec.fetch,clock=sec.now,sleep=time.sleep):
    sec.validate_contact(contact);candidate(row);at=stamp(clock());cik,acc,form,period,filed,_=row
    if filed>at[:10]:raise ValueError("future filing")
    with archive.connect() as c:
        if c.execute("SELECT 1 FROM sec13f_filings WHERE accession=?",(acc,)).fetchone():return {"status":"already_captured"}
    if shutil.disk_usage(archive.path.parent).free<12*1024**3 or archive.path.stat().st_size>=256*1024**2 or (state.path.exists() and state.path.stat().st_size>=64*1024**2):raise ValueError("storage")
    state.init()
    with state.connect() as c:
        c.executescript(SCHEMA)
        if c.execute("SELECT 1 FROM queue_attempts WHERE accession=? AND utc_day=?",(acc,at[:10])).fetchone():return {"status":"already_attempted"}
        saved=c.execute("SELECT table_document,sha256,raw_bytes,compressed FROM resolved_indexes WHERE accession=?",(acc,)).fetchone()
        if remaining(quota,at)<(2 if saved else 3):return {"status":"quota_deferred"}
        c.execute("INSERT INTO queue_attempts VALUES (?,?,?,?,?)",(acc,at[:10],at,"started",None))
    result={"status":"error"}
    try:
        if saved:
            name,digest,size,compressed=saved
            raw=zlib.decompress(compressed)
            if len(raw)!=size or hashlib.sha256(raw).hexdigest()!=digest or resolve(row,raw)!=name:raise ValueError("cached index integrity")
        else:
            if quota.reserve("sec13f","sec-index:"+acc+":"+at[:10],now=at)!="granted":
                result={"status":"quota_deferred"};return result
            raw=get_index(row,contact);received=stamp(clock())
            if received<at:raise ValueError("clock")
            name=resolve(row,raw)
            with state.connect() as c:
                c.execute("INSERT INTO resolved_indexes VALUES (?,?,?,?,?,?,?)",(acc,received,index_url(row),hashlib.sha256(raw).hexdigest(),len(raw),zlib.compress(raw),name))
            sleep(1)
        def checked(url,contact):
            raw=get_doc(url,contact)
            if url.endswith("/primary_doc.xml") and sec.field(sec.xml(raw,"edgarSubmission"),"headerData/submissionType")!=form:raise ValueError("form mismatch")
            return raw
        result=sec.collect(archive,quota,(cik,acc,period,filed,name),contact,transport=checked,clock=clock,sleep=sleep)
        return result
    except Exception as e:
        result={"status":"error","type":type(e).__name__};return result
    finally:
        with state.connect() as c:
            c.execute("UPDATE queue_attempts SET status=?,detail=? WHERE accession=? AND utc_day=?",(result["status"],json.dumps(result,sort_keys=True),acc,at[:10]))
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--root",type=Path,required=True);p.add_argument("--apply",action="store_true");p.add_argument("--accession");a=p.parse_args()
    os.umask(0o077);private=a.root/"private"
    try:
        db=private/"sec13f.sqlite";disc=private/"sec13f-discovery.sqlite";main_db=a.root/"data/remura.sqlite";state=private/"sec13f-resolver.sqlite"
        for path in (db,disc,main_db):
            if not path.is_file():raise ValueError("archive missing")
        at=sec.now();pending,notices=queue(disc,db,at);quota=QuotaManager(Store(main_db),a.root/"config/quotas.json")
        if not a.apply:
            print(json.dumps({"version":VERSION,"pending":[{"cik":r[0],"accession":r[1],"form":r[2],"period":r[3],"filed":r[4]} for r in pending],"notices_excluded":notices,"quota_remaining":remaining(quota,at),"network_requests":0}));return 0
        if a.accession:pending=[r for r in pending if r[1]==a.accession]
        if not pending:print(json.dumps({"status":"no_pending"}));return 0
        with (private/".sec13f-resolver.lock").open("a") as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            if state.exists():
                with ro(state) as c:
                    attempted={r[0] for r in c.execute("SELECT accession FROM queue_attempts WHERE utc_day=?",(stamp(at)[:10],))}
                pending=[r for r in pending if r[1] not in attempted]
            if not pending:print(json.dumps({"status":"already_attempted"}));return 0
            result=process(Store(db),Store(state),quota,pending[0],sec.load(private))
        print(json.dumps(result));return 0 if result["status"] in ("ok","already_captured","quota_deferred","already_attempted") else 1
    except Exception as e:print(json.dumps({"status":"error","type":type(e).__name__}));return 1
if __name__=="__main__":raise SystemExit(main())
