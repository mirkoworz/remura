"""R2-NEW.061: NY Fed Primary Dealer Statistics, current regime only."""
import argparse,hashlib,json,os,re,shutil,stat,zlib
from datetime import date,datetime,timezone
from decimal import Decimal
from pathlib import Path
from urllib.request import Request,build_opener,ProxyHandler,HTTPRedirectHandler
from engine.storage import Store,stamp
from engine.quota import QuotaManager
VERSION="R2-NEW.061"
BASE="https://markets.newyorkfed.org/api/pd"
REGIME="SBN2024"
START="2024-07-03"
ATTRIBUTION="© 2026 Federal Reserve Bank of New York. Content from the New York Fed subject to the Terms of Use at newyorkfed.org."
TERMS="https://www.newyorkfed.org/privacy/termsofuse"
SERIES=("PDPOSGST-TOT","PDPOSMBS-TOT","PDPOSCS-TOT","PDPOSFGS-TOT","PDPOSABS-TOT","PDPOSSMGO-TOT","PDGSWOEXTTOT","PDTIPSTOT","PDTRMBS-TOT","PDTRCS-TOT","PDSORA-UTSETTOT","PDSIRRA-UTSETTOT","PDSORA-UTSTTOT","PDSIRRA-UTSTTOT","PDSIOSB-UTSETTOT","PDSOOS-UTSETTOT","PDPOSGS-B","PDPOSGSC-L2","PDPOSGSC-G11L21","PDPOSGSC-G21")
MAX_BYTES=4*1024**2
MAX_ROWS=20000
SCHEMA="""CREATE TABLE IF NOT EXISTS pd_captures(id TEXT PRIMARY KEY,received_at TEXT NOT NULL,regime TEXT NOT NULL,source_url TEXT NOT NULL,sha256 TEXT NOT NULL,raw_bytes INTEGER NOT NULL,compressed BLOB NOT NULL,attribution TEXT NOT NULL,terms TEXT NOT NULL,catalog_sha256 TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS pd_values(capture_id TEXT NOT NULL REFERENCES pd_captures(id),regime TEXT NOT NULL,keyid TEXT NOT NULL,asof_date TEXT NOT NULL,value_original TEXT,value_numeric TEXT,description TEXT NOT NULL,PRIMARY KEY(capture_id,regime,keyid,asof_date));"""
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*a,**k):return None
def now():return datetime.now(timezone.utc).isoformat()
def url():return BASE+"/get/"+REGIME+"/timeseries/"+"_".join(SERIES)+".json"
def decode(raw):
    if not isinstance(raw,bytes) or not 1<=len(raw)<=MAX_BYTES:raise ValueError("size")
    j=json.loads(raw);rows=j["pd"]["timeseries"]
    if not isinstance(rows,list) or not 1<=len(rows)<MAX_ROWS:raise ValueError("rows")
    return rows
def catalog(raw):
    out={}
    for r in decode(raw):
        if r["seriesbreak"]!=REGIME:continue
        k=r["keyid"];d=r["description"]
        if k in out or not isinstance(d,str) or not d.strip():raise ValueError("catalog")
        out[k]=d
    if not set(SERIES)<=out.keys():raise ValueError("catalog coverage")
    return out
def fetch():
    req=Request(url(),headers={"Accept":"application/json","User-Agent":"REMURA-NYFed-PD/2.0 public research"})
    with build_opener(ProxyHandler({}),NoRedirect()).open(req,timeout=30) as r:
        if r.status!=200 or r.headers.get_content_type()!="application/json":raise ValueError("response")
        return r.read(MAX_BYTES+1)
def normalize(raw,definitions,at):
    end=datetime.fromisoformat(stamp(at)).date()
    out={}
    for r in decode(raw):
        k,d,v=r["keyid"],r["asofdate"],r["value"]
        if k not in SERIES or k not in definitions or not isinstance(d,str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}",d) or not date.fromisoformat(START)<=date.fromisoformat(d)<=end or (k,d) in out:raise ValueError("identity")
        if v is not None and (not isinstance(v,str) or len(v)>64):raise ValueError("value")
        if v in (None,"","*","N/A","NA"):n=None
        elif re.fullmatch(r"[+-]?\d+(?:\.\d+)?",v) and abs(Decimal(v))<=Decimal("1e16"):n=v
        else:raise ValueError("unknown value encoding")
        out[k,d]=(v,n,definitions[k])
    if {k for k,d in out}!=set(SERIES):raise ValueError("series coverage")
    return out
def collect(archive,quota,raw_catalog,*,transport=fetch,clock=now):
    at=stamp(clock());defs=catalog(raw_catalog)
    if shutil.disk_usage(archive.path.parent).free<12*1024**3 or (archive.path.exists() and archive.path.stat().st_size>=128*1024**2):raise ValueError("storage")
    ident=hashlib.sha256((url()+at[:10]).encode()).hexdigest()
    archive.init()
    with archive.connect() as c:
        c.executescript(SCHEMA)
        if c.execute("SELECT 1 FROM pd_captures WHERE id=?",(ident,)).fetchone():return {"status":"already_captured"}
    decision=quota.reserve("nyfed_pd","pd-v1:"+ident,now=at)
    if decision!="granted":return {"status":decision}
    raw=transport();received=stamp(clock())
    if received<at:raise ValueError("clock")
    rows=normalize(raw,defs,received)
    with archive.connect() as c:
        c.execute("BEGIN IMMEDIATE")
        c.execute("INSERT INTO pd_captures VALUES (?,?,?,?,?,?,?,?,?,?)",(ident,received,REGIME,url(),hashlib.sha256(raw).hexdigest(),len(raw),zlib.compress(raw),ATTRIBUTION,TERMS,hashlib.sha256(raw_catalog).hexdigest()))
        c.executemany("INSERT INTO pd_values VALUES (?,?,?,?,?,?,?)",[(ident,REGIME,k,d,*v) for (k,d),v in rows.items()])
    return {"status":"ok","series":len(SERIES),"rows":len(rows),"missing":sum(v[1] is None for v in rows.values()),"first":min(d for k,d in rows),"last":max(d for k,d in rows),"dates":len({d for k,d in rows})}
def main():
    p=argparse.ArgumentParser();p.add_argument("--root",type=Path,required=True);p.add_argument("--plan-only",action="store_true");a=p.parse_args()
    if a.plan_only:print(json.dumps({"version":VERSION,"regime":REGIME,"series":SERIES,"url":url()}));return 0
    os.umask(0o077)
    try:
        private=a.root/"private";db=private/"nyfed-primary-dealers.sqlite";main_db=a.root/"data/remura.sqlite"
        if not private.is_dir() or not main_db.is_file():raise ValueError("setup")
        if db.exists():
            st=db.lstat()
            if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.geteuid() or stat.S_IMODE(st.st_mode)!=0o600:raise ValueError("archive permissions")
        meta=private/"nyfed-pd-discovery-timeseries-061.json"
        with meta.open("rb") as f:raw=f.read(MAX_BYTES+1)
        result=collect(Store(db),QuotaManager(Store(main_db),a.root/"config/quotas.json"),raw)
        print(json.dumps(result,sort_keys=True));return 0 if result["status"] in ("ok","already_captured") else 1
    except Exception as e:print(json.dumps({"status":"error","type":type(e).__name__,"detail":str(e)[:160]}));return 1
if __name__=="__main__":raise SystemExit(main())
