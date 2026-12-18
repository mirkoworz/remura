"""R2-NEW.062: bounded Treasury TIC SLT text snapshots, native monthly data."""
import argparse,hashlib,json,os,re,shutil,stat,zlib
from datetime import datetime,timezone
from pathlib import Path
from urllib.request import Request,build_opener,ProxyHandler,HTTPRedirectHandler
from engine.storage import Store,stamp
from engine.quota import QuotaManager
VERSION="R2-NEW.062"
BASE="https://ticdata.treasury.gov/resource-center/data-chart-center/tic/Documents/"
TABLES={
1:("for_lt_total_pos","for_lt_total_net","for_lt_total_valchg","for_lt_treas_pos","for_lt_treas_net","for_lt_treas_valchg","for_lt_agcy_pos","for_lt_agcy_net","for_lt_agcy_valchg","for_lt_corp_pos","for_lt_corp_net","for_lt_corp_valchg","for_lt_eqty_pos","for_lt_eqty_net","for_lt_eqty_valchg"),
2:("us_lt_total_pos","us_lt_total_net","us_lt_total_valchg","us_lt_govt_bond_pos","us_lt_govt_bond_net","us_lt_govt_bond_valchg","us_lt_corp_bond_pos","us_lt_corp_bond_net","us_lt_corp_bond_valchg","us_lt_eqty_pos","us_lt_eqty_net","us_lt_eqty_valchg"),
3:("for_treas_pos","for_treas_net","for_lt_treas_pos","for_lt_treas_net","for_lt_treas_valchg","for_st_treas_pos","for_st_treas_net")}
TITLES={1:"Table 1: U.S. Long-Term Securities Held by Foreign Residents",2:"Table 2: Foreign Long-Term Securities Held by U.S. Residents",3:"Table 3: U.S. Treasury Securities Held by Foreign Residents 1/"}
MAX_BYTES=8_000_000
MAX_ROWS=30000
SCHEMA="""CREATE TABLE IF NOT EXISTS tic_snapshots(id TEXT PRIMARY KEY,table_no INTEGER NOT NULL,source_url TEXT NOT NULL,first_received_at TEXT NOT NULL,sha256 TEXT NOT NULL,raw_bytes INTEGER NOT NULL,compressed BLOB NOT NULL,row_count INTEGER NOT NULL,unit TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS tic_rows(snapshot_id TEXT NOT NULL REFERENCES tic_snapshots(id),country_code TEXT NOT NULL,period TEXT NOT NULL,country TEXT NOT NULL,values_json TEXT NOT NULL,PRIMARY KEY(snapshot_id,country_code,period));
CREATE TABLE IF NOT EXISTS tic_receipts(table_no INTEGER NOT NULL,utc_day TEXT NOT NULL,received_at TEXT NOT NULL,snapshot_id TEXT NOT NULL REFERENCES tic_snapshots(id),PRIMARY KEY(table_no,utc_day));"""
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*a,**k):return None
def now():return datetime.now(timezone.utc).isoformat()
def url(n):
    if n not in TABLES:raise ValueError("table")
    return BASE+"slt_table"+str(n)+".txt"
def fetch(n):
    req=Request(url(n),headers={"Accept":"text/plain","User-Agent":"REMURA-TIC/2.0 public research"})
    with build_opener(ProxyHandler({}),NoRedirect()).open(req,timeout=30) as r:
        if r.status!=200 or r.headers.get_content_type() not in ("text/plain","application/octet-stream"):raise ValueError("response")
        return r.read(MAX_BYTES+1)
def month_index(s):
    if not isinstance(s,str) or not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])",s):raise ValueError("period")
    return int(s[:4])*12+int(s[5:])-1
def normalize(n,raw,at):
    if not isinstance(raw,bytes) or not 1<=len(raw)<=MAX_BYTES:raise ValueError("size")
    cols=TABLES[n];lines=[s.split("\t") for s in raw.decode("utf-8-sig").splitlines()]
    if len(lines)<11 or lines[0][0]!=TITLES[n] or lines[3][0]!="Millions of dollars" or tuple(lines[8])!=("country","country_code","date")+cols:raise ValueError("schema")
    out={};footer=False;limit=month_index(stamp(at)[:7])
    for r in lines[9:]:
        if not any(r):
            footer=True;continue
        is_data=len(r)>=3 and re.fullmatch(r"\d{5}",r[1]) and re.fullmatch(r"\d{4}-\d{2}",r[2])
        if footer:
            if is_data:raise ValueError("data after footer")
            continue
        if not is_data or len(r)!=len(cols)+3:raise ValueError("row")
        country,code,period=r[:3]
        if not country.strip() or not month_index("2020-01")<=month_index(period)<=limit or (code,period) in out:raise ValueError("identity")
        values={}
        for k,v in zip(cols,r[3:]):
            if v=="n.a.":values[k]=None
            elif re.fullmatch(r"[+-]?\d{1,15}",v):values[k]=v
            else:raise ValueError("unknown value")
        out[code,period]=(country,values)
    if not footer or not 1<=len(out)<MAX_ROWS:raise ValueError("rows/footer")
    periods={p for c,p in out}
    grand={p for c,p in out if c=="99996"}
    if periods!=grand or min(periods)!="2020-01" or len(periods)!=month_index(max(periods))-month_index(min(periods))+1:raise ValueError("coverage")
    return out
def collect(archive,quota,n,*,transport=fetch,clock=now):
    at=stamp(clock());url(n)
    if shutil.disk_usage(archive.path.parent).free<12*1024**3 or (archive.path.exists() and archive.path.stat().st_size>=256*1024**2):raise ValueError("storage")
    archive.init()
    with archive.connect() as c:
        c.executescript(SCHEMA)
        if c.execute("SELECT 1 FROM tic_receipts WHERE table_no=? AND utc_day=?",(n,at[:10])).fetchone():return {"status":"already_captured","table":n}
    decision=quota.reserve("treasury_tic","tic-slt-v1:"+str(n)+":"+at[:10],now=at)
    if decision!="granted":return {"status":decision,"table":n}
    raw=transport(n);received=stamp(clock())
    if received<at:raise ValueError("clock")
    rows=normalize(n,raw,received);digest=hashlib.sha256(raw).hexdigest();ident=str(n)+":"+digest
    with archive.connect() as c:
        c.execute("BEGIN IMMEDIATE")
        exists=c.execute("SELECT 1 FROM tic_snapshots WHERE id=?",(ident,)).fetchone()
        if not exists:
            c.execute("INSERT INTO tic_snapshots VALUES (?,?,?,?,?,?,?,?,?)",(ident,n,url(n),received,digest,len(raw),zlib.compress(raw),len(rows),"USD millions"))
            c.executemany("INSERT INTO tic_rows VALUES (?,?,?,?,?)",[(ident,k,p,name,json.dumps(v,sort_keys=True,separators=(",",":"))) for (k,p),(name,v) in rows.items()])
        c.execute("INSERT INTO tic_receipts VALUES (?,?,?,?)",(n,at[:10],received,ident))
    return {"status":"ok","table":n,"new_snapshot":not bool(exists),"rows":len(rows),"codes":len({k for k,p in rows}),"months":len({p for k,p in rows}),"first":min(p for k,p in rows),"last":max(p for k,p in rows),"numeric":sum(x is not None for name,v in rows.values() for x in v.values()),"missing":sum(x is None for name,v in rows.values() for x in v.values())}
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--root",type=Path,required=True);p.add_argument("--plan-only",action="store_true");a=p.parse_args()
    if a.plan_only:print(json.dumps({"version":VERSION,"tables":list(TABLES),"urls":[url(n) for n in TABLES]}));return 0
    os.umask(0o077);private=a.root/"private";db=private/"treasury-tic.sqlite";main_db=a.root/"data/remura.sqlite"
    results=[]
    try:
        if not private.is_dir() or not main_db.is_file():raise ValueError("setup")
        if db.exists():
            st=db.lstat()
            if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.geteuid() or stat.S_IMODE(st.st_mode)!=0o600:raise ValueError("archive permissions")
        for n in TABLES:
            result=collect(Store(db),QuotaManager(Store(main_db),a.root/"config/quotas.json"),n)
            results.append(result)
            if result["status"] not in ("ok","already_captured"):break
        print(json.dumps({"version":VERSION,"results":results},sort_keys=True))
        return 0 if len(results)==len(TABLES) and all(r["status"] in ("ok","already_captured") for r in results) else 1
    except Exception as e:
        print(json.dumps({"status":"error","type":type(e).__name__,"detail":str(e)[:160],"results":results}));return 1
if __name__=="__main__":raise SystemExit(main())
