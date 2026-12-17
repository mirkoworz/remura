"""R2-NEW.055: official EIA v2 energy series snapshots, bounded one-shot acquisition."""
import argparse,decimal,getpass,hashlib,json,os,re,stat,shutil,tempfile,zlib
from datetime import date,datetime,timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request,build_opener,HTTPRedirectHandler,ProxyHandler
from urllib.error import HTTPError
from engine.storage import Store,stamp
from engine.quota import QuotaManager

VERSION="R2-NEW.056"
BASE="https://api.eia.gov/v2/seriesid/"
# Source keys checked against EIA weekly balance sheet and natural gas data.
# API translator response identity/units still require a real pilot.
SERIES={
 "PET.WCESTUS1.W":"commercial_crude_stocks",
 "PET.WCSSTUS1.W":"strategic_crude_stocks",
 "PET.WGTSTUS1.W":"gasoline_stocks",
 "PET.WDISTUS1.W":"distillate_stocks",
 "PET.WCRFPUS2.W":"crude_production",
 "PET.WCRIMUS2.W":"crude_imports",
 "PET.WCREXUS2.W":"crude_exports",
 "PET.WCRRIUS2.W":"refinery_crude_inputs",
 "PET.WRPUPUS2.W":"petroleum_product_supplied",
 "PET.WGFUPUS2.W":"gasoline_product_supplied",
 "PET.WDIUPUS2.W":"distillate_product_supplied",
 "PET.WKJUPUS2.W":"jet_fuel_product_supplied",
 "NG.NW2_EPG0_SWO_R48_BCF.W":"lower48_working_gas_storage",
 "NG.RNGWHHD.W":"henry_hub_weekly_spot_price",
}
LIMIT=5000;MAX_BYTES=4*1024**2;CAP=256*1024**2;FLOOR=12*1024**3
SCHEMA="""CREATE TABLE IF NOT EXISTS eia_captures(
 id TEXT PRIMARY KEY, series_id TEXT NOT NULL, received_at TEXT NOT NULL,
 period_start TEXT NOT NULL, period_end TEXT NOT NULL, source_url TEXT NOT NULL,
 sha256 TEXT NOT NULL, raw_bytes INTEGER NOT NULL, compressed BLOB NOT NULL, rows INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS eia_values(
 capture_id TEXT NOT NULL REFERENCES eia_captures(id), period TEXT NOT NULL,
 source_key TEXT NOT NULL, value_text TEXT, units TEXT NOT NULL, description TEXT NOT NULL,
 PRIMARY KEY(capture_id,period));
CREATE INDEX IF NOT EXISTS eia_captures_series ON eia_captures(series_id,received_at);"""
class Reject(ValueError):pass
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*a,**kw):return None
def now():return datetime.now(timezone.utc).isoformat(timespec="microseconds")
def day(s):
    if not isinstance(s,str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}",s):raise Reject("date")
    return date.fromisoformat(s)
def query(series,start,end,at):
    if series not in SERIES:raise Reject("series")
    a,b=day(start),day(end)
    if not date(2000,1,1)<=a<=b<=datetime.fromisoformat(stamp(at)).date() or (b-a).days>366*21:raise Reject("window")
    return {"start":start,"end":end,"length":LIMIT,"offset":0,"sort[0][column]":"period","sort[0][direction]":"asc"}
def key_ok(key):
    return isinstance(key,str) and re.fullmatch(r"[A-Za-z0-9_-]{20,128}",key) is not None
def fetch(series,p,key,opener=None):
    if not key_ok(key):raise Reject("key format")
    req=Request(BASE+series+"?"+urlencode({**p,"api_key":key}),headers={"Accept":"application/json","User-Agent":"REMURA-Energy/2.0"})
    op=opener or build_opener(ProxyHandler({}),NoRedirect()).open
    try:
        with op(req,timeout=25) as r:
            if r.status!=200 or r.headers.get_content_type()!="application/json":raise Reject("response")
            raw=r.read(MAX_BYTES+1)
    except HTTPError as e:raise Reject("http_429" if e.code==429 else "http_error") from None
    except Exception:raise Reject("transport_error") from None
    return raw
def unique(pairs):
    d={}
    for k,v in pairs:
        if k in d:raise Reject("duplicate key")
        d[k]=v
    return d
def bad_constant(s):raise Reject("numeric constant")
def text_value(v):
    if v is None or v in ("","NA","--","W","-"):return None
    if type(v) not in (str,int,decimal.Decimal):raise Reject("value type")
    s=str(v)
    if len(s)>64 or not re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?",s):raise Reject("value format")
    d=decimal.Decimal(s)
    if not d.is_finite() or abs(d)>decimal.Decimal("1e18") or not -24<=d.as_tuple().exponent<=18:raise Reject("value range")
    return s
def normalize(raw,series,start,end,*,received_day=None):
    # The legacy translator can return the entire weekly series despite date parameters.
    # Validate the full bounded response, then explicitly select the requested window.
    a,b=day(start),day(end);latest=day(received_day or end)
    if not isinstance(raw,bytes) or not 1<=len(raw)<=MAX_BYTES:raise Reject("size")
    obj=json.loads(raw,parse_float=decimal.Decimal,parse_constant=bad_constant,object_pairs_hook=unique)
    r=obj.get("response") if isinstance(obj,dict) else None
    if not isinstance(r,dict) or obj.get("error") or r.get("warnings") or obj.get("warnings"):raise Reject("response warning or error")
    if r.get("frequency")!="weekly" or r.get("dateFormat")!="YYYY-MM-DD":raise Reject("frequency metadata")
    rows=r.get("data");total=r.get("total")
    if type(total) not in (str,int) or not str(total).isdigit() or not isinstance(rows,list) or not 1<=len(rows)<LIMIT or int(total)!=len(rows):raise Reject("empty/truncated")
    result=[];seen=set();units_seen=set();expected=series.split(".")[1]
    for x in rows:
        period=x["period"];d=day(period)
        if d>latest or period in seen:raise Reject("period scope")
        if x.get("series")!=expected:raise Reject("source identity")
        units=x.get("units",x.get("value-units"))
        desc=x.get("series-description")
        if not isinstance(units,str) or not units.strip() or len(units)>100 or not isinstance(desc,str) or not desc.strip() or len(desc)>300:raise Reject("metadata")
        if "value" not in x:raise Reject("missing value field")
        seen.add(period);units_seen.add(units);v=text_value(x["value"])
        if a<=d<=b:result.append((period,expected,v,units,desc))
    if len(units_seen)!=1:raise Reject("mixed units")
    if not result:raise Reject("empty selected window")
    return sorted(result)
def guard(db):
    size=sum(p.stat().st_size for p in (db,Path(str(db)+"-wal"),Path(str(db)+"-shm")) if p.exists())
    if size>=CAP or shutil.disk_usage(db.parent).free<FLOOR:raise Reject("storage review")
def collect(store,quota,key,series,start,end,*,transport=fetch,clock=now):
    at=clock();p=query(series,start,end,at);ident=hashlib.sha256(json.dumps([series,start,end,stamp(at)[:10]]).encode()).hexdigest()
    guard(store.path);store.init()
    with store.connect() as c:
        c.executescript(SCHEMA)
        if c.execute("SELECT 1 FROM eia_captures WHERE id=?",(ident,)).fetchone():return {"status":"already_captured"}
    decision=quota.reserve("eia","eia-v2:"+ident,now=at)
    if decision!="granted":return {"status":decision}
    raw=transport(series,p,key)
    if not isinstance(raw,bytes) or key.encode() in raw:raise Reject("response contains credential or invalid type")
    received=stamp(clock());rows=normalize(raw,series,start,end,received_day=received[:10])
    if received<stamp(at):raise Reject("clock")
    digest=hashlib.sha256(raw).hexdigest();guard(store.path)
    with store.connect() as c:
        c.execute("BEGIN IMMEDIATE")
        c.execute("INSERT INTO eia_captures VALUES (?,?,?,?,?,?,?,?,?,?)",(ident,series,received,start,end,BASE+series,digest,len(raw),zlib.compress(raw),len(rows)))
        c.executemany("INSERT INTO eia_values VALUES (?,?,?,?,?,?)",[(ident,*r) for r in rows])
    return {"status":"ok","series":series,"rows":len(rows),"missing":sum(r[2] is None for r in rows),"units":rows[0][3],"first_period":rows[0][0],"last_period":rows[-1][0],"received_at":received,"sha256":digest}
def private_dir(root):
    p=root/"private";s=p.lstat()
    if not stat.S_ISDIR(s.st_mode) or s.st_uid!=os.geteuid() or stat.S_IMODE(s.st_mode)!=0o700:raise Reject("private directory")
    return p
def enroll(p):
    if not os.isatty(0):raise Reject("interactive terminal")
    key=getpass.getpass("EIA API key: ").strip()
    if not key_ok(key):raise Reject("key format")
    fd,tmp=tempfile.mkstemp(prefix=".eia-",dir=p)
    try:
        with os.fdopen(fd,"w") as f:f.write(key+"\n");f.flush();os.fsync(f.fileno())
        os.replace(tmp,p/"eia-api-key")
    finally:
        if os.path.exists(tmp):os.unlink(tmp)
def load(p):
    fd=os.open(p/"eia-api-key",os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd) as f:
        s=os.fstat(f.fileno())
        if not stat.S_ISREG(s.st_mode) or s.st_uid!=os.geteuid() or stat.S_IMODE(s.st_mode)!=0o600 or s.st_size>129:raise Reject("key file")
        key=f.read().strip()
    if not key_ok(key):raise Reject("key format")
    return key
def main():
    a=argparse.ArgumentParser(description=__doc__);a.add_argument("--root",type=Path,required=True)
    s=a.add_subparsers(dest="action",required=True);s.add_parser("enroll")
    c=s.add_parser("collect");c.add_argument("--series",choices=SERIES,required=True);c.add_argument("--start",required=True);c.add_argument("--end",required=True)
    x=a.parse_args();os.umask(0o077)
    try:
        p=private_dir(x.root)
        if x.action=="enroll":enroll(p);print("EIA API key saved locally");return 0
        key=load(p);db=p/"eia-energy.sqlite";main_db=x.root/"data/remura.sqlite"
        if db.exists():
            st=db.lstat()
            if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.geteuid() or stat.S_IMODE(st.st_mode)!=0o600:raise Reject("archive permissions")
        if not main_db.is_file():raise Reject("quota database")
        r=collect(Store(db),QuotaManager(Store(main_db),x.root/"config/quotas.json"),key,x.series,x.start,x.end)
        print(json.dumps(r,sort_keys=True));return 0 if r["status"] in ("ok","already_captured") else 1
    except Exception as e:
        print("EIA:",str(e) if isinstance(e,Reject) and str(e) in ("http_429","http_error","transport_error","key format","source identity","metadata","empty/truncated","storage review","response contains credential or invalid type","frequency metadata","period scope","empty selected window","mixed units","value format","response warning or error") else "local setup or validation error")
        return 1
if __name__=="__main__":raise SystemExit(main())