"""R2-NEW.095: EIA published monthly historical tables (no API key)."""
import argparse,calendar,hashlib,json,os,re,stat,zlib
from html.parser import HTMLParser
from pathlib import Path
from datetime import datetime
from urllib.request import Request,build_opener,ProxyHandler
from urllib.error import HTTPError
from collectors import eia_energy as e
from collectors.eia_monthly import SERIES,month,prior
from engine.storage import Store,stamp
from engine.quota import QuotaManager
VERSION="R2-NEW.095"
BASE="https://www.eia.gov/dnav/"
def pet(key):return BASE+"pet/hist/LeafHandler.ashx?f=M&n=PET&s="+key
def gas(key):return BASE+"ng/hist/"+key.lower()+"m.htm"
SOURCES={
 "NG.N9070US2.M":(gas("N9070US2"),"U.S. Dry Natural Gas Production","Million Cubic Feet"),
 "NG.N9140US2.M":(gas("N9140US2"),"U.S. Natural Gas Total Consumption","Million Cubic Feet"),
 "NG.N9100US2.M":(gas("N9100US2"),"U.S. Natural Gas Imports","Million Cubic Feet"),
 "NG.N9130US2.M":(gas("N9130US2"),"U.S. Natural Gas Exports","Million Cubic Feet"),
 "NG.N9133US2.M":(gas("N9133US2"),"Liquefied U.S. Natural Gas Exports","Million Cubic Feet"),
 "NG.N5020US2.M":(gas("N5020US2"),"U.S. Total Natural Gas in Underground Storage (Working Gas)","Million Cubic Feet"),
 "NG.RNGWHHD.M":(gas("RNGWHHD"),"Henry Hub Natural Gas Spot Price","Dollars per Million Btu"),
 "PET.MCRFPUS2.M":(pet("MCRFPUS2"),"U.S. Field Production of Crude Oil","Thousand Barrels per Day"),
 "PET.MCRIMUS1.M":(pet("MCRIMUS1"),"U.S. Imports of Crude Oil","Thousand Barrels"),
 "PET.MCREXUS1.M":(pet("MCREXUS1"),"U.S. Exports of Crude Oil","Thousand Barrels"),
 "PET.MCESTUS1.M":(pet("MCESTUS1"),"U.S. Ending Stocks excluding SPR of Crude Oil","Thousand Barrels"),
 "PET.MCSSTUS1.M":(pet("MCSSTUS1"),"U.S. Ending Stocks of Crude Oil in SPR","Thousand Barrels"),
 "PET.MCRST_YCUOK_1.M":(pet("MCRST_YCUOK_1"),"Cushing, OK Ending Stocks of Crude Oil","Thousand Barrels"),
 "PET.MCRRIUS1.M":(pet("MCRRIUS1"),"U.S. Refinery and Blender Net Input of Crude Oil","Thousand Barrels"),
 "PET.RWTC.M":(pet("RWTC"),"Cushing, OK WTI Spot Price FOB","Dollars per Barrel"),
 "PET.RBRTE.M":(pet("RBRTE"),"Europe Brent Spot Price FOB","Dollars per Barrel"),
}
HEADER=["Year"]+list(calendar.month_abbr)[1:]
def clean(s):return " ".join(s.split())
class TableParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True);self.stack=[];self.rows=[];self.title=[];self.in_title=False;self.text=[]
    def handle_starttag(self,tag,attrs):
        if tag=="title":self.in_title=True
        if tag=="tr":self.stack.append([[],None])
        if tag in ("td","th") and self.stack:
            self.stack[-1][1]=[]
    def handle_endtag(self,tag):
        if tag=="title":self.in_title=False
        if tag in ("td","th") and self.stack and self.stack[-1][1] is not None:
            cells,cur=self.stack[-1];cells.append(clean("".join(cur)));self.stack[-1][1]=None
        if tag=="tr" and self.stack:
            cells,cur=self.stack.pop();self.rows.append(cells)
    def handle_data(self,data):
        if self.in_title:self.title.append(data)
        if self.stack and self.stack[-1][1] is not None:self.stack[-1][1].append(data)
        self.text.append(data)
def normalize(raw,series,received):
    if not isinstance(raw,bytes) or not 1<=len(raw)<=e.MAX_BYTES:raise e.Reject("size")
    url,name,unit=SOURCES[series];expected=clean(name+" ("+unit+")")
    parser=TableParser();parser.feed(raw.decode("utf-8-sig"));parser.close()
    if clean("".join(parser.title)).casefold()!=expected.casefold():raise e.Reject("title/units")
    starts=[i for i,r in enumerate(parser.rows) if r==HEADER]
    if len(starts)!=1:raise e.Reject("month header")
    got=[];last_year=0;closed=prior(stamp(received)[:7])
    for row in parser.rows[starts[0]+1:]:
        if not row or not any(row):continue  # EIA inserts empty separator rows every five years
        if not re.fullmatch(r"[0-9]{4}",row[0]):break
        if len(row)!=13:raise e.Reject("row width")
        y=int(row[0])
        if not 1900<=y<=int(closed[:4])+1 or (last_year and y!=last_year+1):raise e.Reject("year")
        last_year=y
        for m,v in enumerate(row[1:],1):
            p=f"{y:04}-{m:02}"
            if p>closed:
                if v and v not in ("NA","--","W","-"): # current partial month only; future data reject
                    if p>stamp(received)[:7]:raise e.Reject("future")
                continue
            if v in ("","NA","--","W","-"):value=None
            else:
                if not re.fullmatch(r"[+-]?(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]+)?",v):raise e.Reject("value format")
                value=e.text_value(v.replace(",",""))
            got.append((p,series.split(".")[1],value,SERIES[series][1],expected,v))
    if not got or len(got)>=e.LIMIT or last_year<int(closed[:4])-1:raise e.Reject("empty/truncated")
    # Blank cells at end of last year are not yet published, not observations.
    while got and got[-1][-1]=="":got.pop()
    if not got or not any(r[2] is not None for r in got):raise e.Reject("empty values")
    txt=clean(" ".join(parser.text))
    releases=re.findall(r"Release Date:\s*([0-9]{1,2}/[0-9]{1,2}/[0-9]{4})",txt)
    if not releases:raise e.Reject("release metadata")
    release=datetime.strptime(releases[0],"%m/%d/%Y").date().isoformat()
    if release>stamp(received)[:10]:raise e.Reject("future release")
    return [r[:5] for r in got],release
def fetch(url):
    try:
        req=Request(url,headers={"Accept":"text/html","User-Agent":"REMURA-Energy/2.0 public historical research"})
        with build_opener(ProxyHandler({}),e.NoRedirect()).open(req,timeout=25) as r:
            if r.status!=200 or r.headers.get_content_type()!="text/html":raise e.Reject("response")
            return r.read(e.MAX_BYTES+1)
    except HTTPError as ex:raise e.Reject("public http "+str(ex.code)) from None
    except Exception:raise e.Reject("public transport") from None
def persist(store,series,raw,received):
    rows,release=normalize(raw,series,received);url=SOURCES[series][0]
    sha=hashlib.sha256(raw).hexdigest();ident=hashlib.sha256(json.dumps([VERSION,"public",series,sha]).encode()).hexdigest()
    e.guard(store.path);store.init()
    with store.connect() as c:
        c.executescript(e.SCHEMA)
        c.execute("BEGIN IMMEDIATE")
        if c.execute("select 1 from eia_captures where id=?",(ident,)).fetchone():return {"series":series,"status":"already_captured"}
        c.execute("insert into eia_captures values (?,?,?,?,?,?,?,?,?,?)",(ident,series,stamp(received),rows[0][0],rows[-1][0],url,sha,len(raw),zlib.compress(raw),len(rows)))
        c.executemany("insert into eia_values values (?,?,?,?,?,?)",[(ident,*row) for row in rows])
    return {"series":series,"status":"ok","rows":len(rows),"missing":sum(v[2] is None for v in rows),"first":rows[0][0],"last":rows[-1][0],"units":rows[0][3],"release_date":release,"sha256":sha}
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--root",type=Path,required=True);p.add_argument("--series",choices=SOURCES,required=True);p.add_argument("--pilot",action="store_true");a=p.parse_args()
    os.umask(0o077)
    try:
        private=e.private_dir(a.root);db=private/"eia-monthly.sqlite";main_db=a.root/"data/remura.sqlite"
        if db.exists():
            st=db.lstat()
            if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.geteuid() or stat.S_IMODE(st.st_mode)!=0o600:raise e.Reject("archive permissions")
        if a.pilot:
            if a.series!="NG.N9070US2.M":raise e.Reject("pilot identity")
            d=private/"eia-monthly-095-public";raw=(d/"dry-production.html").read_bytes();meta=json.loads((d/"dry-production-receipt.json").read_text())
            if meta["url"]!=SOURCES[a.series][0] or meta["bytes"]!=len(raw) or meta["sha256"]!=hashlib.sha256(raw).hexdigest():raise e.Reject("pilot provenance")
            received=meta["received_at"]
        else:
            at=e.now();q=QuotaManager(Store(main_db),a.root/"config/quotas.json")
            decision=q.reserve("eia","eia-monthly-public:"+a.series+":"+at[:10],now=at)
            if decision!="granted":print(json.dumps({"series":a.series,"status":decision}));return 1
            raw=fetch(SOURCES[a.series][0]);received=e.now()
        result=persist(Store(db),a.series,raw,received);print(json.dumps(result,sort_keys=True));return 0
    except e.Reject as exc:
        print(json.dumps({"series":a.series,"status":"error","reason":str(exc)}));return 1
    except Exception:
        print(json.dumps({"series":a.series,"status":"error","reason":"local validation/setup"}));return 1
if __name__=="__main__":raise SystemExit(main())
