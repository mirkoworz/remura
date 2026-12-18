"""R2-NEW.063: bounded SEC EDGAR 13F pilot, as-filed XML documents."""
import argparse,getpass,hashlib,json,os,re,shutil,stat,tempfile,time,zlib
from datetime import datetime,timezone,date
from pathlib import Path
from urllib.request import Request,build_opener,ProxyHandler,HTTPRedirectHandler
from urllib.error import HTTPError
from xml.etree import ElementTree as ET
from engine.storage import Store,stamp
from engine.quota import QuotaManager
VERSION="R2-NEW.063"
BASE="https://www.sec.gov/Archives/edgar/data/"
# Verified on official filing index, no automatic inference of amendments.
FILINGS={
 "berkshire":("1067983","0001193125-26-463399","2026-09-30","2026-11-16","60471.xml"),
 "bridgewater":("1350694","0001350694-26-000004","2026-09-30","2026-11-16","infotable.xml"),
 "blackrock":("2012383","0002012383-26-003985","2026-09-30","2026-11-13","form13fInfoTable.xml")}
MAX_BYTES=32*1024**2
MAX_ROWS=80000
SCHEMA="""CREATE TABLE IF NOT EXISTS sec13f_filings(accession TEXT PRIMARY KEY,cik TEXT NOT NULL,report_period TEXT NOT NULL,filing_date TEXT NOT NULL,received_at TEXT NOT NULL,form TEXT NOT NULL,amendment_type TEXT,amendment_no TEXT,declared_rows INTEGER NOT NULL,declared_value_usd TEXT NOT NULL,quality_flags TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sec13f_documents(accession TEXT NOT NULL REFERENCES sec13f_filings(accession),kind TEXT NOT NULL,source_url TEXT NOT NULL,sha256 TEXT NOT NULL,raw_bytes INTEGER NOT NULL,compressed BLOB NOT NULL,PRIMARY KEY(accession,kind));
CREATE TABLE IF NOT EXISTS sec13f_holdings(accession TEXT NOT NULL REFERENCES sec13f_filings(accession),row_no INTEGER NOT NULL,cusip TEXT NOT NULL,payload TEXT NOT NULL,PRIMARY KEY(accession,row_no));"""
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*a,**kw):return None
def now():return datetime.now(timezone.utc).isoformat()
def validate_contact(s):
    if not isinstance(s,str) or len(s)>150 or not re.fullmatch(r"[A-Za-z0-9.!#$%&'*+/=?^_\x60{|}~-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}",s):raise ValueError("contact format")
    if s.rsplit("@",1)[1].lower() in ("example.com","example.org","example.net","localhost"):raise ValueError("real contact required")
    return s
def enroll(p):
    if not os.isatty(0):raise ValueError("interactive terminal required")
    email=validate_contact(getpass.getpass("SEC EDGAR contact email (reachable): ").strip())
    fd,tmp=tempfile.mkstemp(prefix=".sec13f-",dir=p)
    try:
        with os.fdopen(fd,"w") as f:f.write(email+"\n");f.flush();os.fsync(f.fileno())
        os.replace(tmp,p/"sec13f-contact")
    finally:
        if os.path.exists(tmp):os.unlink(tmp)
def load(p):
    fd=os.open(p/"sec13f-contact",os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd) as f:
        s=os.fstat(f.fileno())
        if not stat.S_ISREG(s.st_mode) or s.st_uid!=os.geteuid() or stat.S_IMODE(s.st_mode)!=0o600 or s.st_size>160:raise ValueError("contact file")
        return validate_contact(f.read().strip())
def urls(filing):
    cik,acc,period,filing_date,name=filing
    if not re.fullmatch(r"\d{1,10}",cik) or not re.fullmatch(r"\d{10}-\d{2}-\d{6}",acc) or not re.fullmatch(r"[A-Za-z0-9_.-]+\.xml",name) or name=="primary_doc.xml":raise ValueError("identity")
    if not date(2023,1,3)<=date.fromisoformat(filing_date) or not date.fromisoformat(period)<=date.fromisoformat(filing_date):raise ValueError("period")
    base=BASE+str(int(cik))+"/"+acc.replace("-","")+"/"
    return base+"primary_doc.xml",base+name
def fetch(u,contact):
    validate_contact(contact)
    if not u.startswith(BASE):raise ValueError("source")
    req=Request(u,headers={"User-Agent":"REMURA 2.0 research "+contact,"Accept":"application/xml,text/xml"})
    try:
        with build_opener(ProxyHandler({}),NoRedirect()).open(req,timeout=45) as r:
            if r.status!=200:raise ValueError("HTTP status")
            return r.read(MAX_BYTES+1)
    except HTTPError as e:raise ValueError("HTTP "+str(e.code)) from None
def xml(raw,rootname):
    if not isinstance(raw,bytes) or not 1<=len(raw)<=MAX_BYTES or re.search(br"<!\s*(DOCTYPE|ENTITY)",raw,re.I):raise ValueError("XML size or declaration")
    root=ET.fromstring(raw)
    if root.tag.split("}")[-1]!=rootname:raise ValueError("XML root")
    for e in root.iter():e.tag=e.tag.split("}")[-1]
    return root
def field(node,path,required=True):
    val=node.findtext(path)
    if val is None or not val.strip():
        if required:raise ValueError("missing "+path)
        return None
    if len(val)>4096:raise ValueError("field length")
    return val.strip()
def integer(s):
    if not isinstance(s,str) or not re.fullmatch(r"\d{1,20}",s):raise ValueError("integer")
    return int(s)
def parse(filing,cover,table):
    cik,acc,period,filed,name=filing
    root=xml(cover,"edgarSubmission")
    form=field(root,"headerData/submissionType")
    if form not in ("13F-HR","13F-HR/A"):raise ValueError("form")
    if int(field(root,"headerData/filerInfo/filer/credentials/cik"))!=int(cik):raise ValueError("CIK")
    coverpage=root.find("formData/coverPage");summary=root.find("formData/summaryPage")
    if coverpage is None or summary is None:raise ValueError("cover/summary")
    def report_date(d):
        try:return datetime.strptime(d,"%m-%d-%Y").date().isoformat()
        except ValueError:return date.fromisoformat(d).isoformat()
    if report_date(field(root,"headerData/filerInfo/periodOfReport"))!=period or report_date(field(coverpage,"reportCalendarOrQuarter"))!=period:raise ValueError("report period")
    amendment=field(coverpage,"amendmentInfo/amendmentType",False)
    amendno=field(coverpage,"amendmentInfo/amendmentNo",False) or field(coverpage,"amendmentNo",False)
    if form.endswith("/A") and (amendment not in ("RESTATEMENT","NEW HOLDINGS") or amendno is None or integer(amendno)<1):raise ValueError("amendment missing")
    declared=integer(field(summary,"tableEntryTotal"));total=integer(field(summary,"tableValueTotal"))
    root=xml(table,"informationTable");rows=[]
    for e in root.findall("infoTable"):
        p={k:field(e,k,k not in ("putCall","otherManager","figi")) for k in ("nameOfIssuer","titleOfClass","cusip","value","putCall","otherManager","figi","investmentDiscretion")}
        if not re.fullmatch(r"[A-Z0-9*@#]{9}",p["cusip"]):raise ValueError("CUSIP")
        integer(p["value"])
        p["shares_or_principal"]=field(e,"shrsOrPrnAmt/sshPrnamt");integer(p["shares_or_principal"])
        p["amount_type"]=field(e,"shrsOrPrnAmt/sshPrnamtType")
        if p["amount_type"] not in ("SH","PRN") or p["putCall"] not in (None,"Put","Call"):raise ValueError("holding type")
        for k in ("Sole","Shared","None"):
            p["voting_"+k.lower()]=field(e,"votingAuthority/"+k);integer(p["voting_"+k.lower()])
        rows.append(p)
        if len(rows)>MAX_ROWS:raise ValueError("row cap")
    if not rows or len(rows)!=declared:raise ValueError("entry count")
    flags=[]
    if sum(integer(p["value"]) for p in rows)!=total:flags.append("value_total_mismatch")
    return form,amendment,amendno,declared,str(total),flags,rows
def collect(archive,quota,filing,contact,*,transport=fetch,clock=now,sleep=time.sleep):
    validate_contact(contact);u1,u2=urls(filing);at=stamp(clock());cik,acc,period,filed,_=filing
    if filed>at[:10]:raise ValueError("future filing")
    if shutil.disk_usage(archive.path.parent).free<12*1024**3 or (archive.path.exists() and archive.path.stat().st_size>=256*1024**2):raise ValueError("storage")
    archive.init()
    with archive.connect() as c:
        c.executescript(SCHEMA)
        if c.execute("SELECT 1 FROM sec13f_filings WHERE accession=?",(acc,)).fetchone():return {"status":"already_captured"}
    docs=[]
    for i,u in enumerate((u1,u2)):
        if quota.reserve("sec13f","sec13f:"+acc+":"+str(i)+":"+at[:10],now=at)!="granted":return {"status":"quota_not_granted"}
        if i:sleep(1)
        docs.append(transport(u,contact))
    received=stamp(clock())
    if received<at:raise ValueError("clock")
    form,amendment,amendno,declared,total,flags,rows=parse(filing,*docs)
    with archive.connect() as c:
        c.execute("BEGIN IMMEDIATE")
        c.execute("INSERT INTO sec13f_filings VALUES (?,?,?,?,?,?,?,?,?,?,?)",(acc,cik,period,filed,received,form,amendment,amendno,declared,total,json.dumps(flags)))
        c.executemany("INSERT INTO sec13f_documents VALUES (?,?,?,?,?,?)",[(acc,k,u,hashlib.sha256(raw).hexdigest(),len(raw),zlib.compress(raw)) for k,u,raw in zip(("cover","holdings"),(u1,u2),docs)])
        c.executemany("INSERT INTO sec13f_holdings VALUES (?,?,?,?)",[(acc,i,p["cusip"],json.dumps(p,sort_keys=True)) for i,p in enumerate(rows,1)])
    return {"status":"ok","accession":acc,"rows":len(rows),"quality_flags":flags}
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--root",type=Path,required=True)
    s=p.add_subparsers(dest="action",required=True);s.add_parser("plan");s.add_parser("enroll");c=s.add_parser("collect");c.add_argument("--manager",choices=FILINGS,required=True)
    a=p.parse_args()
    if a.action=="plan":
        print(json.dumps({k:{"filing":v,"urls":urls(v)} for k,v in FILINGS.items()}));return 0
    os.umask(0o077)
    try:
        private=a.root/"private"
        st=private.lstat()
        if not stat.S_ISDIR(st.st_mode) or st.st_uid!=os.geteuid() or stat.S_IMODE(st.st_mode)!=0o700:raise ValueError("private directory")
        if a.action=="enroll":enroll(private);print("SEC contact configured locally");return 0
        if not (private/"sec13f-contact").exists():print(json.dumps({"status":"contact_required","network_requests":0}));return 2
        contact=load(private);db=private/"sec13f.sqlite";main_db=a.root/"data/remura.sqlite"
        if not main_db.is_file():raise ValueError("main archive")
        if db.exists():
            st=db.lstat()
            if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.geteuid() or stat.S_IMODE(st.st_mode)!=0o600:raise ValueError("archive permissions")
        result=collect(Store(db),QuotaManager(Store(main_db),a.root/"config/quotas.json"),FILINGS[a.manager],contact)
        print(json.dumps(result));return 0 if result["status"] in ("ok","already_captured") else 1
    except Exception as e:print(json.dumps({"status":"error","type":type(e).__name__}));return 1
if __name__=="__main__":raise SystemExit(main())
