"""R2-NEW.181: pure read parser for the consented four-series public DNav batch.
No transport, credentials, quota writes, persistent writer, CLI or scheduling.
Real receipt allowed only for the four consented product-supplied series.
"""
from dataclasses import dataclass
from datetime import date, timedelta
from html.parser import HTMLParser
import hashlib, json, re, sqlite3, zlib
from collectors import eia_energy as e
from engine.storage import stamp

VERSION="R2-NEW.181"
AUTHORIZED_BATCH=("PET.WRPUPUS2.W","PET.WGFUPUS2.W","PET.WDIUPUS2.W","PET.WKJUPUS2.W")
PROFILE="EIA_PUBLIC_WEEKLY_DNAV_V1"
PET="https://www.eia.gov/dnav/pet/hist/LeafHandler.ashx?f=W&n=PET&s="
NG="https://www.eia.gov/dnav/ng/hist/"
@dataclass(frozen=True)
class Source:
    url: str
    title: str
    unit: str

SOURCES={
 "PET.WCESTUS1.W":Source(PET+"WCESTUS1","Weekly U.S. Ending Stocks excluding SPR of Crude Oil (Thousand Barrels)","MBBL"),
 "PET.WCSSTUS1.W":Source(PET+"WCSSTUS1","Weekly U.S. Ending Stocks of Crude Oil in SPR (Thousand Barrels)","MBBL"),
 "PET.WGTSTUS1.W":Source(PET+"WGTSTUS1","Weekly U.S. Ending Stocks of Total Gasoline (Thousand Barrels)","MBBL"),
 "PET.WDISTUS1.W":Source(PET+"WDISTUS1","Weekly U.S. Ending Stocks of Distillate Fuel Oil (Thousand Barrels)","MBBL"),
 "PET.WCRFPUS2.W":Source("https://www.eia.gov/dnav/pet/hist/LeafHandler.ashx?f=w&n=pet&s=wcrfpus2","Weekly U.S. Field Production of Crude Oil (Thousand Barrels per Day)","MBBL/D"),
 "PET.WCRIMUS2.W":Source(PET+"WCRIMUS2","Weekly U.S. Imports of Crude Oil (Thousand Barrels per Day)","MBBL/D"),
 "PET.WCREXUS2.W":Source(PET+"WCREXUS2","Weekly U.S. Exports of Crude Oil (Thousand Barrels per Day)","MBBL/D"),
 "PET.WCRRIUS2.W":Source(PET+"WCRRIUS2","Weekly U.S. Refiner Net Input of Crude Oil (Thousand Barrels per Day)","MBBL/D"),
 "PET.WRPUPUS2.W":Source(PET+"WRPUPUS2","Weekly U.S. Product Supplied of Petroleum Products (Thousand Barrels per Day)","MBBL/D"),
 "PET.WGFUPUS2.W":Source(PET+"wgfupus2","Weekly U.S. Product Supplied of Finished Motor Gasoline (Thousand Barrels per Day)","MBBL/D"),
 "PET.WDIUPUS2.W":Source(PET+"WDIUPUS2","Weekly U.S. Product Supplied of Distillate Fuel Oil (Thousand Barrels per Day)","MBBL/D"),
 "PET.WKJUPUS2.W":Source(PET+"WKJUPUS2","Weekly U.S. Product Supplied of Kerosene-Type Jet Fuel (Thousand Barrels per Day)","MBBL/D"),
 "NG.NW2_EPG0_SWO_R48_BCF.W":Source(NG+"nw2_epg0_swo_r48_bcfw.htm","Lower 48 States Natural Gas Working Underground Storage (Billion Cubic Feet)","BCF"),
 "NG.RNGWHHD.W":Source(NG+"rngwhhdw.htm","Henry Hub Natural Gas Spot Price (Dollars per Million Btu)","$/MMBTU"),
}
if tuple(SOURCES)!=tuple(e.SERIES):
    raise RuntimeError("weekly source registry mismatch")
MONTHS={s:i for i,s in enumerate(("Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"),1)}
HEADER=["Year-Month"]+[f"Week {i}" for i in range(1,6)]
PAIR_HEADER=["End Date","Value"]*5
NULLS={"NA","--","W","-"}
MAX_TABLES=128
MAX_ROWS=12000
MAX_CELLS=32
MAX_CELL_CHARS=2048
class Reject(ValueError):pass

def need(ok,reason):
    if not ok:raise Reject(reason)

def clean(value):return " ".join(value.split())
def sha(raw):return hashlib.sha256(raw).hexdigest()
def digest_parts(*parts):return sha(json.dumps(parts,ensure_ascii=True,separators=(",",":")).encode())
def iso_day(s):
    need(isinstance(s,str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}",s) is not None,"date")
    try:return date.fromisoformat(s)
    except ValueError:raise Reject("date") from None
def mdy(s):
    need(re.fullmatch(r"\d{1,2}/\d{1,2}/\d{4}",s) is not None,"release date")
    m,d,y=map(int,s.split("/"))
    try:return date(y,m,d)
    except ValueError:raise Reject("release date") from None

class StrictTableParser(HTMLParser):
    """Table-local row collection; outer layout tables cannot supply inner cells."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack=[];self.tables=[];self.title=[];self.title_count=0;self.in_title=False
        self.text=[];self.ignored=0;self.table_count=0;self.row_count=0
    def handle_starttag(self,tag,attrs):
        if tag in ("script","style"):
            self.ignored+=1
        if self.ignored:return
        if tag=="title":
            self.title_count+=1;self.in_title=True
        if tag=="table":
            self.table_count+=1;need(self.table_count<=MAX_TABLES and len(self.stack)<8,"table cap")
            self.stack.append({"rows":[],"row":None,"cell":None,"chars":0})
        if not self.stack:return
        t=self.stack[-1]
        if tag=="tr":
            need(t["row"] is None,"nested row")
            t["row"]=[];t["cell"]=None
        if tag in ("td","th") and t["row"] is not None:
            need(t["cell"] is None and len(t["row"])<MAX_CELLS,"cell structure")
            t["cell"]=[];t["chars"]=0
    def handle_endtag(self,tag):
        if tag in ("script","style"):
            self.ignored=max(0,self.ignored-1);return
        if self.ignored:return
        if tag=="title":self.in_title=False
        if not self.stack:return
        t=self.stack[-1]
        if tag in ("td","th") and t["cell"] is not None:
            t["row"].append(clean("".join(t["cell"])));t["cell"]=None
        if tag=="tr":
            need(t["row"] is not None and t["cell"] is None,"row structure")
            self.row_count+=1;need(self.row_count<=MAX_ROWS,"row cap")
            t["rows"].append(t["row"]);t["row"]=None
        if tag=="table":
            need(t["row"] is None and t["cell"] is None,"unclosed row")
            self.tables.append(self.stack.pop()["rows"])
    def handle_data(self,data):
        if self.ignored:return
        if self.in_title:self.title.append(data)
        self.text.append(data)
        if self.stack and self.stack[-1]["cell"] is not None:
            t=self.stack[-1];t["chars"]+=len(data);need(t["chars"]<=MAX_CELL_CHARS,"cell cap")
            t["cell"].append(data)
    def finish(self):
        self.close();need(not self.stack and not self.in_title and self.title_count==1,"page structure")

class PageParser(HTMLParser):
    """Match the one documented FloatTitle data table; do not parse legacy layout.
    StrictTableParser still validates internal row/cell structure. No candidate
    may use a header from any unrelated layout or nested table.
    """
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.inner=None;self.active=False;self.count=0;self.ignored=0
        self.title=[];self.title_count=0;self.in_title=False;self.text=[];self.tables=[]
    def handle_starttag(self,tag,attrs):
        if tag in ("script","style"):
            self.ignored+=1
        if self.ignored:return
        if tag=="title":
            self.title_count+=1;self.in_title=True
        if tag=="table":
            if self.active:raise Reject("nested candidate table")
            classes=dict(attrs).get("class","") or ""
            if "FloatTitle" in classes.split():
                self.count+=1
                need(self.count==1,"ambiguous candidate table")
                self.inner=StrictTableParser();self.active=True
        if self.active:self.inner.handle_starttag(tag,attrs)
    def handle_endtag(self,tag):
        if tag in ("script","style"):
            self.ignored=max(0,self.ignored-1);return
        if self.ignored:return
        if tag=="title":self.in_title=False
        if self.active:
            self.inner.handle_endtag(tag)
            if tag=="table":
                need(not self.inner.stack,"candidate table unclosed")
                self.inner.close();self.active=False
                self.tables=self.inner.tables
    def handle_data(self,data):
        if self.ignored:return
        if self.in_title:self.title.append(data)
        self.text.append(data)
        if self.active:self.inner.handle_data(data)
    def finish(self):
        self.close()
        need(self.count==1 and not self.active and len(self.tables)==1 and self.title_count==1 and not self.in_title,"candidate page structure")

@dataclass(frozen=True)
class Receipt:
    url: str
    received_at: str
    raw_bytes: int
    sha256: str
    content_type: str
    http_status: int
    synthetic: bool

@dataclass(frozen=True)
class Capture:
    id: str
    series: str
    receipt: Receipt
    release_date: str
    rows: tuple
    raw: bytes
    requested_start: str
    requested_end: str
    selected: tuple
    gap_count: int
    leading_days: int
    trailing_days: int

def normalize_number(value):
    if value in NULLS:return None
    need(re.fullmatch(r"[+-]?(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]+)?",value) is not None,"value syntax")
    try:return e.text_value(value.replace(",",""))
    except (ValueError,ArithmeticError):raise Reject("value range") from None

def parse_candidate(series, raw, receipt, start, end):
    """Parse caller-supplied HTML; real receipts are limited to the four authorized product-supplied series."""
    need(series in SOURCES,"source id")
    source=SOURCES[series]
    need(type(receipt) is Receipt and type(receipt.synthetic) is bool,"receipt class")
    need(receipt.synthetic or series in AUTHORIZED_BATCH,"real batch series only")
    need(receipt.url==source.url and receipt.content_type=="text/html" and type(receipt.http_status) is int and receipt.http_status==200,"source response")
    need(type(raw) is bytes and 0<len(raw)<=e.MAX_BYTES,"size")
    need(type(receipt.raw_bytes) is int and receipt.raw_bytes==len(raw) and receipt.sha256==sha(raw),"receipt digest")
    try:received=stamp(receipt.received_at)
    except (ValueError,TypeError,AttributeError):raise Reject("receipt time") from None
    need(received==receipt.received_at,"receipt canonical UTC")
    rd=iso_day(received[:10]);a,b=iso_day(start),iso_day(end)
    need(date(1900,1,1)<=a<=b<=rd and (b-a).days<=399,"window")
    p=PageParser()
    try:p.feed(raw.decode("utf-8-sig"));p.finish()
    except UnicodeError:raise Reject("encoding") from None
    need(clean("".join(p.title))==source.title,"title/units")
    starts=[(rows,i) for rows in p.tables for i,row in enumerate(rows) if row==HEADER]
    need(len(starts)==1,"weekly header")
    rows,i=starts[0];need(i+1<len(rows),"pair header")
    head=rows[i+1]
    need(head in (PAIR_HEADER,[""]+PAIR_HEADER),"pair header")
    # Release date is date metadata only, not a publication timestamp or availability.
    body=clean(" ".join(p.text))
    releases=re.findall(r"(?<!Next )\bRelease Date:\s*([0-9]{1,2}/[0-9]{1,2}/[0-9]{4})\b",body)
    need(len(releases)==1,"release metadata")
    released=mdy(releases[0]);need(released<=rd,"future release")
    got=[];last=None;last_month=None;ended=False
    for row in rows[i+2:]:
        if not row or not any(row):continue
        if len(row)==1 and row[0].startswith("- = No Data Reported;"):
            ended=True;continue
        need(not ended,"data after footer")
        m=re.fullmatch(r"(\d{4})-([A-Z][a-z]{2})",row[0])
        need(m is not None and len(row)==11,"weekly row")
        year=int(m[1]);month=MONTHS.get(m[2]);need(month is not None and 1900<=year<=rd.year,"month")
        ym=(year,month);need(last_month is None or ym>last_month,"month order")
        last_month=ym
        for j in range(1,11,2):
            ds,v=row[j:j+2]
            if not ds:
                need(not v,"value without date");continue
            need(re.fullmatch(r"\d{1,2}/\d{1,2}",ds) is not None,"week date")
            mm,dd=map(int,ds.split("/"))
            need(mm==month and v!="","week pairing")
            try:day=date(year,mm,dd)
            except ValueError:raise Reject("week date") from None
            need(day<=released and day<=rd and (last is None or day>last),"week chronology")
            value=normalize_number(v)
            last=day
            got.append((day.isoformat(),series.split(".")[1],value,source.unit,source.title))
            need(len(got)<e.LIMIT,"row limit")
    need(bool(got) and any(r[2] is not None for r in got),"empty history")
    selected=tuple(r for r in got if start<=r[0]<=end)
    need(bool(selected) and any(r[2] is not None for r in selected),"empty selected window")
    dates=[iso_day(r[0]) for r in selected]
    # Do NOT fill or relabel gaps; report them for a later admission gate.
    gaps=sum((y-x).days!=7 for x,y in zip(dates,dates[1:]))
    ident=digest_parts(PROFILE,series,source.url,receipt.sha256)
    return Capture(ident,series,receipt,released.isoformat(),tuple(got),raw,start,end,selected,
                   gaps,(dates[0]-a).days,(b-dates[-1]).days)

# Synthetic-only memory test adapter; proposed receipt side metadata, NOT DDL for MAIN.
MEMORY_RECEIPTS="""CREATE TABLE lab176_public_receipts(
 capture_id TEXT NOT NULL REFERENCES eia_captures(id),
 received_at TEXT NOT NULL, release_date TEXT NOT NULL, profile TEXT NOT NULL,
 PRIMARY KEY(capture_id,received_at));"""
def memory_only(db):
    need(isinstance(db,sqlite3.Connection) and db.execute("PRAGMA database_list").fetchall()==[(0,"main","")],"memory only")
    need(not db.in_transaction,"caller transaction active")

def setup_memory(db):
    memory_only(db);db.execute("PRAGMA foreign_keys=ON")
    db.executescript(e.SCHEMA+MEMORY_RECEIPTS)

def stage_memory(db, cap):
    """Revalidate and atomically exercise existing capture/value schema in RAM.
    Identical raw SHA for same source dedups regardless of moving requested window.
    Re-receipt stored separately, never rewrites first received date.
    """
    memory_only(db)
    need(type(cap) is Capture and cap.receipt.synthetic is True,"synthetic memory capture only")
    checked=parse_candidate(cap.series,cap.raw,cap.receipt,cap.requested_start,cap.requested_end)
    need(checked==cap,"capture integrity")
    source=SOURCES[cap.series];r=cap.receipt
    db.execute("BEGIN IMMEDIATE")
    try:
        old=db.execute("SELECT series_id,received_at,source_url,sha256,raw_bytes,compressed,rows,period_start,period_end FROM eia_captures WHERE id=?",(cap.id,)).fetchone()
        if old is None:
            db.execute("INSERT INTO eia_captures VALUES (?,?,?,?,?,?,?,?,?,?)",
                       (cap.id,cap.series,r.received_at,cap.rows[0][0],cap.rows[-1][0],source.url,r.sha256,len(cap.raw),zlib.compress(cap.raw),len(cap.rows)))
            db.executemany("INSERT INTO eia_values VALUES (?,?,?,?,?,?)",[(cap.id,*x) for x in cap.rows])
            status="new_raw"
        else:
            need(old[0]==cap.series and old[2:5]==(source.url,r.sha256,len(cap.raw)) and
                 old[5]==zlib.compress(cap.raw) and old[6:]==(len(cap.rows),cap.rows[0][0],cap.rows[-1][0]),"raw conflict")
            got=tuple(db.execute("SELECT period,source_key,value_text,units,description FROM eia_values WHERE capture_id=? ORDER BY period",(cap.id,)))
            need(got==cap.rows,"normalized conflict")
            need(r.received_at>=old[1],"receipt precedes first capture")
            status="same_raw"
        dupe=db.execute("SELECT release_date,profile FROM lab176_public_receipts WHERE capture_id=? AND received_at=?",(cap.id,r.received_at)).fetchone()
        if dupe is not None:need(dupe==(cap.release_date,PROFILE),"receipt conflict")
        else:db.execute("INSERT INTO lab176_public_receipts VALUES (?,?,?,?)",(cap.id,r.received_at,cap.release_date,PROFILE))
        db.commit()
        return {"status":status,"receipt_new":dupe is None,"capture_id":cap.id,"rows":len(cap.rows),"selected":len(cap.selected),
                "release_date":cap.release_date,"verified_publication_time":None,"availability_not_attested":True,
                "gap_count":cap.gap_count,"leading_days":cap.leading_days,"trailing_days":cap.trailing_days}
    except BaseException:
        db.rollback();raise
