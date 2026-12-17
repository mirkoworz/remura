"""R2-NEW.053: FRED/ALFRED bounded snapshots. Standard library, no trading calls."""
import argparse,decimal,getpass,hashlib,json,os,re,shutil,stat,tempfile,zlib
from datetime import date,datetime,timedelta,timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request,build_opener,HTTPRedirectHandler,ProxyHandler
from urllib.error import HTTPError
from zoneinfo import ZoneInfo
from engine.storage import Store,stamp
from engine.quota import QuotaManager

VERSION="R2-NEW.053"
BASE="https://api.stlouisfed.org/fred/"
SERIES={
 "CPIAUCSL":("inflation","M"),"CPILFESL":("inflation","M"),"PCEPI":("inflation","M"),"PCEPILFE":("inflation","M"),
 "PCE":("consumption","M"),"PCEC96":("consumption","M"),"UNRATE":("labor","M"),"PAYEMS":("labor","M"),"ICSA":("labor","W"),
 "DFF":("rates","D"),"DGS2":("rates","D"),"DGS10":("rates","D"),"T10Y2Y":("rates","D"),
 "M2SL":("liquidity","M"),"WALCL":("liquidity","W"),"WTREGEN":("liquidity","W"),"WRESBAL":("liquidity","W"),"RRPONTSYD":("liquidity","D"),
 "STLFSI4":("financial_stress","W"),"NFCI":("financial_stress","W"),"ANFCI":("financial_stress","W")
}
LIMIT=10000;MAX_BYTES=4*1024**2;CAP=256*1024**2;FLOOR=12*1024**3
SCHEMA="""CREATE TABLE IF NOT EXISTS fred_captures(
 id TEXT PRIMARY KEY, series_id TEXT NOT NULL, kind TEXT NOT NULL,
 observation_start TEXT NOT NULL, observation_end TEXT NOT NULL,
 vintage_date TEXT NOT NULL, received_at TEXT NOT NULL, sha256 TEXT NOT NULL,
 raw_bytes INTEGER NOT NULL, compressed BLOB NOT NULL, rows INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS fred_captures_series ON fred_captures(series_id,kind,vintage_date,received_at);
CREATE TABLE IF NOT EXISTS fred_values(
 capture_id TEXT NOT NULL REFERENCES fred_captures(id), observation_date TEXT NOT NULL,
 realtime_start TEXT NOT NULL, realtime_end TEXT NOT NULL, value_text TEXT,
 PRIMARY KEY(capture_id,observation_date));
"""
class Reject(ValueError):pass
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*a,**kw):return None
def day(s):
    if not isinstance(s,str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}",s):raise Reject("date")
    return date.fromisoformat(s)
def now():return datetime.now(timezone.utc).isoformat(timespec="microseconds")
def provider_day(at):
    return datetime.fromisoformat(stamp(at)).astimezone(ZoneInfo("America/Chicago")).date()
def check_query(series,kind,start,end,vintage,at):
    if series not in SERIES or kind not in ("metadata","snapshot"):raise Reject("scope")
    a,b,v=map(day,(start,end,vintage))
    if not date(2000,1,1)<=a<=b<=v<=provider_day(at) or (b-a).days>366*21:raise Reject("query range")
def params(series,kind,start,end,vintage,at):
    check_query(series,kind,start,end,vintage,at)
    p={"series_id":series,"file_type":"json","realtime_start":vintage,"realtime_end":vintage}
    if kind=="snapshot":p.update(observation_start=start,observation_end=end,units="lin",output_type=1,sort_order="asc",limit=LIMIT,offset=0)
    return p
def transport(kind,p,key,opener=None):
    if not re.fullmatch(r"[a-z0-9]{32}",key):raise Reject("key format")
    endpoint="series" if kind=="metadata" else "series/observations"
    req=Request(BASE+endpoint+"?"+urlencode({**p,"api_key":key}),headers={"Accept":"application/json","User-Agent":"REMURA-Macro/2.0 private research"})
    op=opener or build_opener(ProxyHandler({}),NoRedirect()).open
    try:
        with op(req,timeout=25) as r:
            if r.status!=200 or r.headers.get_content_type()!="application/json":raise Reject("response")
            raw=r.read(MAX_BYTES+1)
    except HTTPError as e:raise Reject("http_429" if e.code==429 else "http_error") from None
    except Exception:raise Reject("transport_error") from None
    return raw
def decode(raw):
    if not isinstance(raw,bytes) or not 1<=len(raw)<=MAX_BYTES:raise Reject("response size")
    def unique(pairs):
        d={}
        for k,v in pairs:
            if k in d:raise Reject("duplicate key")
            d[k]=v
        return d
    obj=json.loads(raw,object_pairs_hook=unique)
    if not isinstance(obj,dict) or "error_code" in obj:raise Reject("provider error")
    return obj
def value(s):
    if s==".":return None
    if not isinstance(s,str) or not re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?",s) or len(s)>64:raise Reject("numeric")
    try:n=decimal.Decimal(s)
    except decimal.InvalidOperation:raise Reject("numeric") from None
    if not n.is_finite() or abs(n)>decimal.Decimal("1e18") or not -24<=n.as_tuple().exponent<=18:raise Reject("numeric range")
    return s
def normalize(raw,series,kind,start,end,vintage):
    obj=decode(raw)
    if obj.get("realtime_start")!=vintage or obj.get("realtime_end")!=vintage:raise Reject("vintage mismatch")
    if kind=="metadata":
        rows=obj.get("seriess")
        if not isinstance(rows,list) or len(rows)!=1:raise Reject("metadata count")
        m=rows[0]
        if m.get("id")!=series or m.get("frequency_short")!=SERIES[series][1]:raise Reject("metadata identity")
        if any(not isinstance(m.get(k),str) or not m[k] for k in ("title","units","seasonal_adjustment","last_updated")):raise Reject("metadata fields")
        return []
    rows=obj.get("observations")
    if not isinstance(rows,list) or type(obj.get("count")) is not int or obj["count"]!=len(rows) or not 1<=len(rows)<LIMIT or obj.get("offset")!=0 or obj.get("units")!="lin" or obj.get("output_type")!=1:raise Reject("empty/truncated/transform")
    result=[];prev=None
    for r in rows:
        d=day(r["date"]);a=day(r["realtime_start"]);b=day(r["realtime_end"])
        if not day(start)<=d<=day(end) or not a<=day(vintage)<=b or (prev is not None and d<=prev):raise Reject("observation scope/order")
        prev=d;result.append((d.isoformat(),a.isoformat(),b.isoformat(),value(r["value"])))
    return result
def guard(db):
    size=sum(p.stat().st_size for p in (db,Path(str(db)+"-wal"),Path(str(db)+"-shm")) if p.exists())
    if size>=CAP or shutil.disk_usage(db.parent).free<FLOOR:raise Reject("storage review")
def collect(store,quota,key,series,kind,start,end,vintage,*,fetch=transport,clock=now):
    at=clock();p=params(series,kind,start,end,vintage,at)
    ident=hashlib.sha256(json.dumps([series,kind,start,end,vintage],separators=(",",":")).encode()).hexdigest()
    guard(store.path);store.init()
    with store.connect() as c:
        c.executescript(SCHEMA)
        if c.execute("SELECT 1 FROM fred_captures WHERE id=?",(ident,)).fetchone():return {"status":"already_captured"}
        if kind=="snapshot" and not c.execute("SELECT 1 FROM fred_captures WHERE series_id=? AND kind='metadata'",(series,)).fetchone():return {"status":"metadata_required"}
    decision=quota.reserve("fred","fred-v1:"+ident,now=at)
    if decision!="granted":return {"status":decision}
    raw=fetch(kind,p,key);rows=normalize(raw,series,kind,start,end,vintage);received=stamp(clock())
    if received<stamp(at):raise Reject("clock")
    digest=hashlib.sha256(raw).hexdigest();guard(store.path)
    with store.connect() as c:
        c.execute("BEGIN IMMEDIATE")
        c.execute("INSERT INTO fred_captures VALUES (?,?,?,?,?,?,?,?,?,?,?)",(ident,series,kind,start,end,vintage,received,digest,len(raw),zlib.compress(raw),len(rows)))
        c.executemany("INSERT INTO fred_values VALUES (?,?,?,?,?)",[(ident,*r) for r in rows])
    return {"status":"ok","series":series,"kind":kind,"rows":len(rows),"missing":sum(r[-1] is None for r in rows),"vintage_date":vintage,"received_at":received,"sha256":digest}
def private_dir(root):
    p=root/"private";s=p.lstat()
    if not stat.S_ISDIR(s.st_mode) or s.st_uid!=os.geteuid() or stat.S_IMODE(s.st_mode)!=0o700:raise Reject("private directory")
    return p
def enroll(p):
    if not os.isatty(0):raise Reject("local interactive terminal")
    key=getpass.getpass("FRED API key: ").strip()
    if not re.fullmatch(r"[a-z0-9]{32}",key):raise Reject("key format")
    fd,tmp=tempfile.mkstemp(prefix=".fred-",dir=p)
    try:
        with os.fdopen(fd,"w") as f:f.write(key+"\n");f.flush();os.fsync(f.fileno())
        os.replace(tmp,p/"fred-api-key")
    finally:
        if os.path.exists(tmp):os.unlink(tmp)
def load(p):
    fd=os.open(p/"fred-api-key",os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd) as f:
        s=os.fstat(f.fileno())
        if not stat.S_ISREG(s.st_mode) or s.st_uid!=os.geteuid() or stat.S_IMODE(s.st_mode)!=0o600 or s.st_size>64:raise Reject("key file")
        key=f.read().strip()
    if not re.fullmatch(r"[a-z0-9]{32}",key):raise Reject("key format")
    return key
def main():
    a=argparse.ArgumentParser(description=__doc__);a.add_argument("--root",type=Path,required=True)
    s=a.add_subparsers(dest="action",required=True);s.add_parser("enroll")
    c=s.add_parser("collect");c.add_argument("--series",choices=SERIES,required=True);c.add_argument("--kind",choices=("metadata","snapshot"),required=True);c.add_argument("--start",required=True);c.add_argument("--end",required=True);c.add_argument("--vintage",required=True)
    x=a.parse_args();os.umask(0o077)
    try:
        p=private_dir(x.root)
        if x.action=="enroll":enroll(p);print("FRED API key saved locally");return 0
        key=load(p);db=p/"fred-macro.sqlite"
        if db.exists():
            st=db.lstat()
            if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.geteuid() or stat.S_IMODE(st.st_mode)!=0o600:raise Reject("archive permissions")
        main_db=x.root/"data/remura.sqlite"
        if not main_db.is_file():raise Reject("shared quota DB missing")
        r=collect(Store(db),QuotaManager(Store(main_db),x.root/"config/quotas.json"),key,x.series,x.kind,x.start,x.end,x.vintage)
        print(json.dumps(r,sort_keys=True));return 0 if r["status"] in ("ok","already_captured") else 1
    except Exception as e:
        print("FRED:",str(e) if isinstance(e,Reject) and str(e) in ("http_429","http_error","transport_error","key format","metadata identity","vintage mismatch","storage review") else "local setup or validation error")
        return 1
if __name__=="__main__":raise SystemExit(main())