"""R2-NEW.182 Henry Hub isolated offline legacy reader. Derived from the
reviewed .179 table grammar; distinct source identity, decimal price contract
and immutable receipt. No network, quota reservation, or persistence.
"""
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from html.parser import HTMLParser
import hashlib, json, re
from decimal import Decimal

VERSION="R2-NEW.182"
PROFILE="EIA_PUBLIC_WEEKLY_DNAV_HENRY_HUB_PRICE_V1"
SERIES="NG.RNGWHHD.W"
KEY="RNGWHHD"
TITLE="Henry Hub Natural Gas Spot Price (Dollars per Million Btu)"
URL="https://www.eia.gov/dnav/ng/hist/rngwhhdw.htm"
XLS="../hist_xls/RNGWHHDw.xls"
UNIT="$/MMBTU"
REAL_SHA="de7368351a6a3a1cc0976f40c3fa775d1503e3d3d5cdf1cbd0cd7295d297d231"
REAL_TIME="2027-01-02T11:51:10.991938+00:00"
REAL_BYTES=162503
MAX_BYTES=4*1024*1024
MONTHS={x:i for i,x in enumerate(("Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"),1)}
HEADER=["Year-Month"]+[f"Week {i}" for i in range(1,6)]
PAIR=["End Date","Value"]*5
NULLS={"NA","--","W","-"}
FOOT="- = No Data Reported; -- = Not Applicable; NA = Not Available; W = Withheld to avoid disclosure of individual company data."
WRAPPER={"summary":TITLE,"width":"600","border":"0","cellspacing":"0","cellpadding":"2"}
CHILDREN=(
 {"width":"675","border":"0","cellspacing":"1","cellpadding":"0"},
 {"width":"680","border":"0","cellspacing":"0","cellpadding":"0"},
 {"width":"675","border":"0","cellspacing":"0","cellpadding":"0"},
)
class Reject(ValueError): pass
def need(test,reason):
    if not test: raise Reject(reason)
def clean(s): return " ".join(s.split())
def sha(b): return hashlib.sha256(b).hexdigest()
def day(s):
    need(type(s) is str and re.fullmatch(r"\d{4}-\d{2}-\d{2}",s) is not None,"date")
    try: return date.fromisoformat(s)
    except ValueError: raise Reject("date") from None
def mdy(s):
    need(re.fullmatch(r"\d{1,2}/\d{1,2}/\d{4}",s) is not None,"release date")
    m,d,y=map(int,s.split("/"))
    try:return date(y,m,d)
    except ValueError:raise Reject("release date") from None
def number(s):
    if s in NULLS:return None
    # Public capture prints USD/MMBtu at exactly two decimal places. Preserve
    # the original decimal text (including trailing zero); never float/round.
    need(re.fullmatch(r"(?:0|[1-9][0-9]{0,5})\.[0-9]{2}",s) is not None,"Henry Hub price syntax")
    need(Decimal(s).is_finite(),"price finite")
    return s

class LegacyPage(HTMLParser):
    """Table stack, not positional guessing. Only direct children of the unique
    exact summary table are interpreted. The observed legacy summary wrapper
    lacks its final closing tag; permit sole wrapper at explicit body end,
    only after all three complete children. Everything inside a data cell is
    plain text; footer spans are allowed only for the separate legend.
    """
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack=[];self.tables=[];self.count=0;self.total=0;self.rows=0
        self.title_count=0;self.in_title=False;self.title=[]
        self.visible_count=0;self.visible=None;self.visible_text=[]
        self.xls_count=0;self.weekly_count=0;self.weekly=None;self.weekly_text=[]
        self.body_count=0;self.end_body=0;self.implicit=False
        self.ignored=None;self.after_wrapper=False
    def handle_starttag(self,t,attrs):
        if self.ignored:return
        a=dict(attrs)
        need(len(a)==len(attrs),"duplicate attributes")
        if t in ("script","style"):
            need(not self.stack or self.stack[-1] not in ("data","legend","release"),"active content in candidate")
            self.ignored=t;return
        if t=="body":
            self.body_count+=1
            need(self.body_count==1 and not self.end_body,"body")
        if t=="title":
            self.title_count+=1;need(self.title_count==1 and not self.in_title,"title count");self.in_title=True
        if t=="a" and a.get("href")==XLS:self.xls_count+=1
        if t=="td" and a.get("class")=="Title1":
            self.visible_count+=1;need(self.visible is None,"visible title nesting");self.visible=t
        if t=="td" and a.get("class")=="F" and self.stack and self.stack[-1]=="outer":
            # Other F cells exist; collect exact text Weekly only.
            need(self.weekly is None,"frequency nesting");self.weekly=t;self.weekly_text=[]
        if t=="table":
            self.total+=1;need(self.total<=128 and len(self.stack)<8 and not self.end_body,"table bounds")
            if "summary" in a:
                need(a==WRAPPER and not self.stack and not self.after_wrapper and self.count==0,"summary identity")
                self.count+=1;self.stack.append("wrapper");return
            if self.stack and self.stack[-1]=="wrapper":
                i=len(self.tables);need(i<3 and a==CHILDREN[i],"child table identity/order")
                kind=("data","legend","release")[i]
                self.tables.append({"kind":kind,"rows":[],"row":None,"cell":None,"span":False})
                self.stack.append(kind);return
            need(not self.stack or self.stack[-1]=="outer","nested candidate")
            self.stack.append("outer");return
        if not self.stack or self.stack[-1] not in ("data","legend","release"):return
        obj=self.tables[-1]
        if t=="tr":
            need(obj["row"] is None and obj["cell"] is None,"row nesting")
            need(a==({"bgcolor":"#339999"} if obj["kind"]=="data" and len(obj["rows"])<2 else {}),"row attributes")
            obj["row"]=[]
        elif t in ("td","th"):
            need(obj["row"] is not None and obj["cell"] is None and len(obj["row"])<16,"cell nesting")
            obj["cell"]=[t,a,""]
        elif t=="span" and obj["kind"]=="legend":
            need(obj["cell"] is not None and not obj["span"] and a=={"class":"FNlabel"},"legend span")
            obj["span"]=True
        else:raise Reject("unexpected candidate element")
    def handle_endtag(self,t):
        if self.ignored:
            if t==self.ignored:self.ignored=None
            return
        if t=="title":
            need(self.in_title,"title end");self.in_title=False
        if t=="td" and self.visible:self.visible=None
        if t=="td" and self.weekly:
            self.weekly_count+=clean("".join(self.weekly_text))=="Weekly"
            self.weekly=None
        if t=="body":
            self.end_body+=1
            need(self.body_count==1 and self.end_body==1,"body end")
            if self.stack==["wrapper"]:
                need(len(self.tables)==3,"incomplete wrapper")
                self.stack.pop();self.after_wrapper=True;self.implicit=True
            need(not self.stack,"unclosed body table")
            return
        if t=="table":
            need(bool(self.stack),"table end")
            k=self.stack.pop()
            if k in ("data","legend","release"):
                obj=self.tables[-1]
                need(obj["row"] is None and obj["cell"] is None and not obj["span"],"unclosed child")
            elif k=="wrapper":
                need(len(self.tables)==3,"incomplete wrapper");self.after_wrapper=True
            return
        if not self.stack or self.stack[-1] not in ("data","legend","release"):return
        obj=self.tables[-1]
        if t=="span":
            need(obj["span"],"span end");obj["span"]=False
        elif t in ("td","th"):
            c=obj["cell"]
            need(c is not None and c[0]==t and not obj["span"],"cell end")
            c[2]=clean(c[2]);obj["row"].append(c);obj["cell"]=None
        elif t=="tr":
            need(obj["row"] is not None and obj["cell"] is None,"row end")
            self.rows+=1;need(self.rows<=12000,"row bound")
            obj["rows"].append(obj["row"]);obj["row"]=None
        else:raise Reject("unexpected candidate end")
    def handle_data(self,d):
        if self.ignored:return
        if self.in_title:self.title.append(d)
        if self.visible:self.visible_text.append(d)
        if self.weekly:self.weekly_text.append(d)
        if not self.stack or self.stack[-1] not in ("data","legend","release"):return
        c=self.tables[-1]["cell"]
        if c is None:need(not d.strip(),"text outside cell")
        else:
            c[2]+=d;need(len(c[2])<=2048,"cell length")
    def finish(self):
        self.close()
        need(not self.stack and not self.ignored and not self.in_title and not self.visible and not self.weekly,"page closure")
        need(self.body_count==self.end_body==self.count==self.title_count==self.visible_count==self.xls_count==self.weekly_count==1 and self.after_wrapper and len(self.tables)==3,"page identity")
        need(clean("".join(self.title))==TITLE and clean("".join(self.visible_text))==TITLE,"title/units")

@dataclass(frozen=True)
class Receipt:
    url:str
    received_at:str
    raw_bytes:int
    sha256:str
    content_type:str
    http_status:int
    synthetic:bool

@dataclass(frozen=True)
class Capture:
    capture_id:str
    rows:tuple
    selected:tuple
    release_date:str
    next_release_date:str
    receipt:Receipt
    implicit_wrapper:bool
    gap_count:int
    leading_days:int
    trailing_days:int
    annual_separators:int
    historical_absent_periods:tuple

def parse_candidate(series,raw,receipt,start,end):
    need(series==SERIES,"series identity")
    need(type(receipt) is Receipt and type(receipt.synthetic) is bool,"receipt class")
    need(receipt.url==URL and receipt.content_type=="text/html" and type(receipt.http_status) is int and receipt.http_status==200,"source response")
    need(type(raw) is bytes and 0<len(raw)<=MAX_BYTES and type(receipt.raw_bytes) is int and receipt.raw_bytes==len(raw) and receipt.sha256==sha(raw),"receipt digest")
    if not receipt.synthetic:need((receipt.sha256,receipt.received_at,receipt.raw_bytes)==(REAL_SHA,REAL_TIME,REAL_BYTES),"real receipt pin")
    try:
        dt=datetime.fromisoformat(receipt.received_at)
        canon=dt.astimezone(timezone.utc).isoformat(timespec="microseconds")
    except (ValueError,TypeError,AttributeError):raise Reject("receipt time") from None
    need(dt.tzinfo is not None and canon==receipt.received_at,"receipt canonical UTC")
    rd=dt.date();a,b=day(start),day(end)
    need(date(1900,1,1)<=a<=b<=rd and (b-a).days<=399,"window")
    p=LegacyPage()
    try:p.feed(raw.decode("utf-8-sig"));p.finish()
    except UnicodeError:raise Reject("encoding") from None
    rows,legend,release=[x["rows"] for x in p.tables]
    need(legend==[[["td",{"class":"F2"},FOOT]],[["td",{"height":"10"},""]]],"legend identity")
    need(len(release)==2 and all(len(r)==1 and r[0][:2]==["td",{"class":"F2"}] for r in release),"release structure")
    m=re.fullmatch(r"Release Date: (\d{1,2}/\d{1,2}/\d{4})",release[0][0][2])
    n=re.fullmatch(r"Next Release Date: (\d{1,2}/\d{1,2}/\d{4})",release[1][0][2])
    need(m is not None and n is not None,"release labels")
    released,next_release=mdy(m[1]),mdy(n[1])
    need(released<=rd and next_release>released,"release chronology")
    h1=[["th",{"width":"80","rowspan":"2","class":"G2"},HEADER[0]]]+[["th",{"colspan":"2","class":"G2"},v] for v in HEADER[1:]]
    h2=[["th",{"width":"60","class":"G2"},"End Date"],["th",{"class":"G2"},"Value"]]*5
    need(len(rows)>2 and rows[:2]==[h1,h2],"weekly headers")
    got=[];last=None;last_month=None;spaced=False;seps=0;historical_absent=[]
    separator=[["td",{"height":"5","colspan":"13"},""]]
    classes=["B6"]+["B5","B3"]*5
    for row in rows[2:]:
        if row==separator:
            need(last_month is not None and last_month[1]==12 and not spaced,"annual separator")
            spaced=True;seps+=1;continue
        need(len(row)==11 and all(c[:2]==["td",{"class":cl}] for c,cl in zip(row,classes)),"weekly row schema")
        vals=[c[2] for c in row];m=re.fullmatch(r"(\d{4})-([A-Z][a-z]{2})",vals[0])
        need(m is not None and m[2] in MONTHS,"month label")
        year,month=int(m[1]),MONTHS[m[2]];ym=(year,month)
        need(1900<=year<=rd.year,"year")
        if last_month:
            y,mo=last_month
            need(ym==((y+1,1) if mo==12 else (y,mo+1)) and spaced==(mo==12),"month order/separator")
        last_month=ym;spaced=False;blank=False;num=0
        for j in range(1,11,2):
            ds,v=vals[j:j+2]
            if not ds:
                need(not v,"value without date")
                # Observed first historical month: Jan 1997, first Friday
                # slot empty, first published price Jan 10. Do not invent Jan 3.
                # This exception never applies to subsequent/interior slots.
                if len(got)==0 and num==0 and ym==(1997,1) and j==1:
                    need(vals[3]=="01/10" and bool(vals[4]),"first historical slot")
                    continue
                blank=True;continue
            need(not blank and re.fullmatch(r"\d{2}/\d{2}",ds) is not None and v!="","week pairing")
            mm,dd=map(int,ds.split("/"))
            need(mm==month,"week month")
            try:d=date(year,mm,dd)
            except ValueError:raise Reject("week date") from None
            need(d.weekday()==4 and d<=released and d<=rd,"week cadence")
            if last is not None and d-last!=timedelta(days=7):
                # Exact missing Friday in this pinned source; outside the
                # requested comparison window only. Retain the gap as evidence.
                missing=date(2005,9,30)
                need(last==date(2005,9,23) and d==date(2005,10,7) and not a<=missing<=b and not historical_absent,"week cadence")
                historical_absent.append(missing.isoformat())
            last=d;num+=1;got.append((d.isoformat(),KEY,number(v),UNIT,TITLE))
        need(num>0 and len(got)<=12000,"empty month/row bound")
    need(last_month is not None and spaced==(last_month[1]==12),"final separator")
    selected=tuple(r for r in got if start<=r[0]<=end)
    need(bool(selected) and any(x[2] is not None for x in selected),"empty selected window")
    dates=[day(x[0]) for x in selected]
    gaps=sum((y-x).days!=7 for x,y in zip(dates,dates[1:]))
    ident=sha(json.dumps((PROFILE,SERIES,URL,receipt.sha256),separators=(",",":")).encode())
    return Capture(ident,tuple(got),selected,released.isoformat(),next_release.isoformat(),receipt,p.implicit,gaps,(dates[0]-a).days,(b-dates[-1]).days,seps,tuple(historical_absent))
