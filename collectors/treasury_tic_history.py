"""R2-NEW.093: offline importer for four frozen Treasury SLT historical CSVs."""
import argparse,csv,hashlib,json,os,re,sqlite3,tempfile,shutil
from pathlib import Path
from datetime import datetime
from collectors.treasury_tic import BASE
VERSION="R2-NEW.093"
SPECS={
 "slt1d_globl.csv":(14,8,"c97e7679ec8ee9eae82ba61ecc244725795743db922135ec3e512a144bfd9ce3",("for_lt_total_pos","for_lt_treas_pos","for_lt_agcy_pos","for_lt_corp_pos","for_lt_eqty_pos")),
 "slt3d_globl.csv":(14,6,"ed80dae766e8523c6387fc8f2488a3c449c89899f94a5ad43dca85a83d013678",("for_treas_pos","for_lt_treas_pos","for_st_treas_pos")),
 "slt2d_history.csv":(17,36,"18beb6a7f7b15050b7de552fed4b48d2375d905e7a6149bb26335ad0e27fb17c",None),
 "slt2f_history.csv":(16,18,"1f985ba40c93b26496de8928f573b9ffdc41a898e4dd489328a97e7248d0c73d",None),
}
MONTHS={v:f"{i:02}" for i,v in enumerate("Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(),1)}
PERIODS={f"{y}-{m:02}" for y in range(2011,2024) for m in range(1,13) if "2011-09"<=f"{y}-{m:02}"<="2023-01"}
def sha(b):return hashlib.sha256(b).hexdigest()
def value(s):
    if s=="n.a.":return None
    if not re.fullmatch(r"[+-]?(?:[0-9]{1,15}|[0-9]{1,3}(?:,[0-9]{3}){1,4})",s):raise ValueError("number")
    return s.replace(",","")
def parse_line(line,width,fields):
    r=next(csv.reader([line],strict=True))
    if len(r)!=width:raise ValueError("width")
    if fields:
        name,code,period=r[:3];vs=r[3:]
        if not name.strip() or not re.fullmatch(r"[0-9]{5}",code):raise ValueError("code")
    else:
        name,code="Grand Total","99996";y,m=r[0].split("-");period=y+"-"+MONTHS[m];vs=r[1:]
    if period not in PERIODS:raise ValueError("period")
    return code,period,name,tuple(value(v) for v in vs)
def normalize(name,raw):
    if not 0<len(raw)<=8*1024**2:raise ValueError("size")
    n,width,h,fields=SPECS[name]
    lines=raw.decode("utf-8-sig").splitlines()
    if sha(("\n".join(lines[:n])+"\n").encode())!=h:raise ValueError("header")
    out={};footer=False
    for line in lines[n:]:
        if line=='""':footer=True;continue
        if footer:
            # Official prose footer may contain malformed quotes; reject data-shaped lines.
            if re.search(r',\s*\d{5},\s*"?\d{4}-\d{2}',line) or re.match(r'^"?\d{4}-[A-Z][a-z]{2}',line):raise ValueError("data after footer")
            continue
        code,period,country,vs=parse_line(line,width,fields)
        if (code,period) in out:raise ValueError("duplicate")
        out[code,period]=(country,vs)
        if len(out)>30000:raise ValueError("row cap")
    expected=PERIODS-({"2011-10","2011-11"} if fields else set())
    if not footer or {p for c,p in out if c=="99996"}!=expected or {p for c,p in out}!=expected:raise ValueError("coverage")
    if not fields and any(any(v is not None for v in out["99996",p][1]) for p in ("2011-10","2011-11")):raise ValueError("2011 unavailable")
    headers={"native_header_lines":lines[:n],"columns":list(fields) if fields else ["native_col_"+str(i) for i in range(1,width)],"unit":"USD millions","kind":"holdings","availability_basis":"first_observed_public_archive","overlap":"2020-01..2023-01 separate frozen vintage"}
    return headers,out
def build(src,dst):
    if dst.exists():raise FileExistsError(dst)
    if shutil.disk_usage(dst.parent).free<12*1024**3:raise ValueError("storage")
    fd,tmp=tempfile.mkstemp(prefix=".tic-history-",dir=dst.parent);os.close(fd)
    try:
        c=sqlite3.connect(tmp)
        try:
            c.execute("PRAGMA foreign_keys=ON")
            c.executescript("CREATE TABLE snapshots(name TEXT PRIMARY KEY,source_url TEXT NOT NULL,received_at TEXT NOT NULL,sha256 TEXT NOT NULL,raw_bytes INTEGER NOT NULL,headers_json TEXT NOT NULL,row_count INTEGER NOT NULL); CREATE TABLE holdings(name TEXT REFERENCES snapshots(name),code TEXT NOT NULL,period TEXT NOT NULL,country TEXT NOT NULL,values_json TEXT NOT NULL,PRIMARY KEY(name,code,period));")
            summary={}
            with c:
                for name in SPECS:
                    raw=(src/name).read_bytes();meta=json.loads((src/(name+".json")).read_text())
                    if meta["name"]!=name or meta["url"]!=BASE+name or meta["bytes"]!=len(raw) or meta["sha256"]!=sha(raw):raise ValueError("source identity")
                    at=datetime.fromisoformat(meta["received_at"])
                    if at.utcoffset() is None:raise ValueError("receipt")
                    hdr,rows=normalize(name,raw)
                    c.execute("INSERT INTO snapshots VALUES(?,?,?,?,?,?,?)",(name,meta["url"],meta["received_at"],sha(raw),len(raw),json.dumps(hdr),len(rows)))
                    c.executemany("INSERT INTO holdings VALUES(?,?,?,?,?)",((name,k,p,cn,json.dumps(v,separators=(",",":"))) for (k,p),(cn,v) in rows.items()))
                    summary[name]={"rows":len(rows),"codes":len({k for k,p in rows}),"months":len({p for k,p in rows}),"pre2020":sum(p<"2020-01" for k,p in rows),"numeric":sum(x is not None for cn,v in rows.values() for x in v),"null":sum(x is None for cn,v in rows.values() for x in v)}
            if c.execute("pragma integrity_check").fetchall()!=[("ok",)] or c.execute("pragma foreign_key_check").fetchall():raise ValueError("db integrity")
            # Verify common grand-total long-term Treasury holdings across pre-2020 and overlap.
            a=dict(c.execute("select period,values_json from holdings where name='slt1d_globl.csv' and code='99996'"))
            b=dict(c.execute("select period,values_json from holdings where name='slt3d_globl.csv' and code='99996'"))
            summary["grand_treasury_comparison"]={"dates":len(a),"different":sum(json.loads(a[p])[1]!=json.loads(b[p])[1] for p in a)}
        finally:c.close()
        os.link(tmp,dst)
        return summary
    finally:os.unlink(tmp)
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--root",type=Path,required=True);a=p.parse_args()
    os.umask(0o077);priv=a.root/"private"
    print(json.dumps(build(priv/"tic-history-093",priv/"treasury-tic-history.sqlite"),sort_keys=True))
    return 0
if __name__=="__main__":raise SystemExit(main())
