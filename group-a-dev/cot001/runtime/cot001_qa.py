"""Conservative official-calendar observation and January eligibility kernel."""
import hashlib
from datetime import date, datetime, timedelta
from html.parser import HTMLParser
import re
from cot001_calendar import ROME, utc

MONTHS="January February March April May June July August September October November December".split()
URL="https://www.cftc.gov/MarketReports/CommitmentsofTraders/ReleaseSchedule/index.htm"

class CalendarHTML(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.heading=False;self.h=[];self.want=False;self.table=False;self.done=False
        self.row=None;self.cell=None;self.rows=[];self.text=[]
    def handle_starttag(self,tag,attrs):
        if tag=="h3":
            self.heading=True;self.h=[]
        elif tag=="table" and self.want and not self.done:
            self.table=True;self.want=False
        elif self.table and tag=="tr":
            self.row=[]
        elif self.table and tag in ("td","th") and self.row is not None:
            self.cell=[]
    def handle_data(self,data):
        self.text.append(data)
        if self.heading:self.h.append(data)
        if self.cell is not None:self.cell.append(data)
    def handle_endtag(self,tag):
        if tag=="h3":
            self.heading=False
            self.want=" ".join("".join(self.h).split())=="2027 Release Schedule"
        elif self.table and tag in ("td","th") and self.cell is not None:
            self.row.append(" ".join("".join(self.cell).split()));self.cell=None
        elif self.table and tag=="tr" and self.row is not None:
            self.rows.append(self.row);self.row=None
        elif self.table and tag=="table":
            self.table=False;self.done=True

def parse_schedule(raw):
    if not isinstance(raw,bytes) or not 1<=len(raw)<=300000:raise ValueError("calendar_body")
    p=CalendarHTML();p.feed(raw.decode("utf-8",errors="strict"));p.close()
    if not p.done:raise ValueError("missing_2027_table")
    text=" ".join(" ".join(p.text).lower().split())
    if not re.search(r"3:30\s*p\.?\s*m\.?\s*(?:\(?eastern time|\(?et\b)",text):
        raise ValueError("unverified_release_clock")
    out=[];seen=[]
    for row in p.rows:
        if not row or row[0] not in MONTHS:
            if row and row[0].lower() not in ("month",""):raise ValueError("unexpected_calendar_row")
            continue
        month=MONTHS.index(row[0])+1;seen.append(month)
        for cell in row[1:]:
            if not cell:continue
            if not re.fullmatch(r"\d{1,2}\s*\*?",cell):raise ValueError("unmapped_calendar_cell")
            day=int(cell.rstrip("*").strip())
            out.append((date(2027,month,day),cell.endswith("*")))
    if seen!=list(range(1,13)) or len(out)<90 or len(out)>115 or out!=sorted(out) or len({d for d,_ in out})!=len(out):
        raise ValueError("calendar_shape")
    return out

def verify_schedule(raw,observed_at,decision,cal):
    """Conservative entire-year comparison: any change holds, never substitutes.
    This kernel does not attest retrieval; verified raw bytes and observed time
    must come from exclusive live acquisition receipt, not user-supplied values.
    """
    t,c=utc(observed_at),utc(decision)
    if not t<c or c-t>timedelta(days=7):return False
    actual=parse_schedule(raw)
    expected=[(r["release_date"],r["mapping_basis"]=="unmapped_holiday")
              for r in cal["rows"] if r["release_date"].year==2027]
    return actual==expected

def qa_gate(windows,slot_receipts,slots,observed_at,runtime_verified):
    """Census includes missing dates as failures; no outcomes, signs or backfill."""
    deadline=datetime(2027,1,31,23,59,tzinfo=ROME)
    observed=utc(observed_at)
    if observed>deadline or observed<datetime(2027,1,29,10,0,6,tzinfo=ROME):
        return {"status":"HOLD","reason":"outside_qa_gate_window"}
    dates=[];d=date(2027,1,4)
    while d<=date(2027,1,29):
        if d.weekday()<5:dates.append(d.isoformat())
        d+=timedelta(days=1)
    expected=[s["release_date"].isoformat() for s in slots if s["phase"]=="feasibility" and s["roster_status"]=="planned"]
    if len(expected)!=7 or len(set(expected))!=7 or set(windows)-set(dates) or set(slot_receipts)-set(expected):
        raise ValueError("qa_census")
    support=sum(windows.get(d,{}).get("all_support") is True for d in dates)
    cot=sum(slot_receipts.get(s,{}).get("calendar_verified") is True and
            slot_receipts.get(s,{}).get("cot_status")=="planned_cot_availability_pass_only"
            for s in expected)
    ok=runtime_verified is True and support>=18 and cot>=6
    return {"status":"QA_PASS_PENDING_INDEPENDENT_ACTIVATION" if ok else "HOLD",
            "support_windows":support,"total_windows":20,"cot_slots":cot,"total_cot_slots":7,
            "missing_windows":len(set(dates)-set(windows)),"missing_slots":len(set(expected)-set(slot_receipts)),
            "outcomes_calculated":False}
