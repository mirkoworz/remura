"""R2-NEW.065: historical NY Fed bulk CSV import, regimes kept separate."""
import argparse,csv,hashlib,json,os,re,shutil,stat,sqlite3
from datetime import date,datetime,timezone
from decimal import Decimal
from pathlib import Path
from collectors.nyfed_primary_dealers import BASE,ATTRIBUTION,TERMS
from engine.storage import stamp
VERSION="R2-NEW.065"
SOURCE=BASE+"/get/all/timeseries.csv"
MAX_BYTES=64*1024**2
MAX_ROWS=2_000_000
REGIMES=(("SBP2001","1998-01-28","2001-06-30"),("SBP2013","2001-07-01","2013-03-31"),("SBN2013","2013-04-01","2014-12-31"),("SBN2015","2015-01-01","2022-01-04"),("SBN2022","2022-01-05","2024-07-02"),("SBN2024","2024-07-03","9999-12-31"))
SCHEMA="""CREATE TABLE captures(id TEXT PRIMARY KEY,source_url TEXT NOT NULL,received_at TEXT NOT NULL,imported_at TEXT NOT NULL,raw_bytes INTEGER NOT NULL,raw_filename TEXT NOT NULL,attribution TEXT NOT NULL,terms TEXT NOT NULL);
CREATE TABLE observations(capture_id TEXT NOT NULL REFERENCES captures(id),regime TEXT NOT NULL,asof_date TEXT NOT NULL,keyid TEXT NOT NULL,value_original TEXT NOT NULL,value_numeric TEXT,PRIMARY KEY(capture_id,regime,asof_date,keyid)) WITHOUT ROWID;"""
def regime(d,at):
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}",d) or date.fromisoformat(d)>date.fromisoformat(stamp(at)[:10]):raise ValueError("date")
    for k,a,b in REGIMES:
        if a<=d<=b:return k
    raise ValueError("regime")
def rows(stream,at):
    r=csv.reader(stream,strict=True)
    if next(r,None)!=["As Of Date","Time Series","Value (millions)"]:raise ValueError("header")
    for i,rec in enumerate(r,1):
        if i>MAX_ROWS or len(rec)!=3:raise ValueError("row")
        d,k,v=rec
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,100}",k) or len(v)>64:raise ValueError("series/value")
        if v in ("*","N/A"):n=None
        elif re.fullmatch(r"[+-]?\d+(?:\.\d+)?",v) and abs(Decimal(v))<=Decimal("1e16"):n=v
        else:raise ValueError("number")
        yield regime(d,at),d,k,v,n
def sha_file(p):
    h=hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda:f.read(65536),b""):h.update(b)
    return h.hexdigest()
def import_csv(raw,db,received,*,require_all=True):
    size=raw.stat().st_size
    if not 1<=size<=MAX_BYTES or shutil.disk_usage(db.parent).free<12*1024**3:raise ValueError("storage")
    ident=sha_file(raw);at=stamp(received);now=stamp(datetime.now(timezone.utc).isoformat())
    if at>now:raise ValueError("receipt")
    if db.exists():raise FileExistsError(db)
    temp=db.with_suffix(".building")
    if temp.exists():raise FileExistsError(temp)
    fd=os.open(temp,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600);os.close(fd)
    try:
        with sqlite3.connect(temp) as c:
            c.execute("PRAGMA foreign_keys=ON")
            c.executescript(SCHEMA)
            c.execute("INSERT INTO captures VALUES (?,?,?,?,?,?,?,?)",(ident,SOURCE,at,now,size,raw.name,ATTRIBUTION,TERMS))
            total=0;batch=[];seen=set()
            with raw.open(encoding="utf-8-sig",newline="") as f:
                for rec in rows(f,at):
                    seen.add(rec[0]);batch.append((ident,*rec));total+=1
                    if len(batch)>=5000:
                        c.executemany("INSERT INTO observations VALUES (?,?,?,?,?,?)",batch);batch.clear()
                if batch:c.executemany("INSERT INTO observations VALUES (?,?,?,?,?,?)",batch)
            if not total or (require_all and seen!={k for k,a,b in REGIMES}):raise ValueError("coverage")
            if sha_file(raw)!=ident:raise ValueError("source changed")
            if c.execute("PRAGMA quick_check").fetchall()!=[("ok",)] or c.execute("PRAGMA foreign_key_check").fetchone():raise ValueError("integrity")
            result=c.execute("SELECT regime,count(*),count(value_numeric),count(DISTINCT keyid),count(DISTINCT asof_date),min(asof_date),max(asof_date) FROM observations GROUP BY regime").fetchall()
        c.close()
        if temp.stat().st_size>256*1024**2:raise ValueError("archive size")
        os.link(temp,db);temp.unlink()
        return {"status":"ok","rows":total,"sha256":ident,"regimes":result}
    except Exception:
        if temp.exists():temp.unlink()
        raise
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--root",type=Path,required=True);a=p.parse_args()
    os.umask(0o077)
    private=a.root/"private"
    try:
        raw=private/"nyfed-pd-history-065.csv"
        st=raw.lstat()
        if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.geteuid() or stat.S_IMODE(st.st_mode)!=0o600:raise ValueError("raw file")
        received=datetime.fromtimestamp(st.st_mtime,timezone.utc).isoformat()
        result=import_csv(raw,private/"nyfed-pd-history.sqlite",received)
        print(json.dumps(result));return 0
    except Exception as e:print(json.dumps({"status":"error","type":type(e).__name__,"detail":str(e)[:120]}));return 1
if __name__=="__main__":raise SystemExit(main())
