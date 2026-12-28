"""COT-001 exclusive evidence storage and official calendar acquisition.
Receipts attest local observed bytes/time, not CFTC publication or provider completeness.
"""
import hashlib
import json
import os
import re
import time
import urllib.request
from datetime import datetime, date, time as dtime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROME=ZoneInfo("Europe/Rome")
UTC=timezone.utc
EPOCH=datetime(1970,1,1,tzinfo=UTC)
SECOND=1_000_000
MAX_DATA=32*1024*1024
URL="https://www.cftc.gov/MarketReports/CommitmentsofTraders/ReleaseSchedule/index.htm"
MAX_CAL=300000

def clock():return time.time_ns()//1000
def dt(us):return EPOCH+timedelta(microseconds=us)
def at(day,h,m=0,s=0):
    elapsed=datetime.combine(day,dtime(h,m,s),ROME).astimezone(UTC)-EPOCH
    return (elapsed.days*86400+elapsed.seconds)*SECOND+elapsed.microseconds
def sha(data):return hashlib.sha256(data).hexdigest()
def encode(obj):
    return (json.dumps(obj,sort_keys=True,separators=(",",":"),allow_nan=False)+"\n").encode()
def decode(raw):
    obj=json.loads(raw)
    if encode(obj)!=raw:raise ValueError("noncanonical_json")
    return obj

def private(path):
    p=Path(path)
    if not p.is_dir() or p.is_symlink() or p.stat().st_mode&0o077:
        raise ValueError("private_directory_required")
    return p

def syncdir(path):
    fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY|getattr(os,"O_NOFOLLOW",0))
    try:os.fsync(fd)
    finally:os.close(fd)

def exclusive(path,raw):
    p=Path(path)
    fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL|getattr(os,"O_NOFOLLOW",0),0o600)
    with os.fdopen(fd,"wb") as f:
        f.write(raw);f.flush();os.fsync(f.fileno())
    syncdir(p.parent)

def read(path,cap):
    p=Path(path)
    fd=os.open(p,os.O_RDONLY|getattr(os,"O_NOFOLLOW",0))
    with os.fdopen(fd,"rb") as f:
        st=os.fstat(f.fileno())
        if not __import__("stat").S_ISREG(st.st_mode) or st.st_mode&0o077 or st.st_size>cap:
            raise ValueError("private_file_or_size")
        raw=f.read(cap+1)
        if len(raw)>cap:raise ValueError("size")
        return raw

def claim(parent,key,kind,pin,lo,hi):
    parent=private(parent)
    if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,80}",key):raise ValueError("key")
    started=clock()
    if not lo<=started<=hi:raise ValueError("outside_attempt_window")
    p=parent/key
    p.mkdir(mode=0o700)
    syncdir(parent)
    o={"schema":"COT001-attempt-v1","key":key,"kind":kind,"pin":pin,"started_us":started}
    exclusive(p/"attempt.json",encode(o))
    return p,o

def finish(p,o,data,meta,deadline):
    if len(data)>MAX_DATA:raise ValueError("record_size")
    if clock()>deadline:raise ValueError("late_attempt")
    p=private(p)
    ab=read(p/"attempt.json",65536)
    if decode(ab)!=o:raise ValueError("attempt_mismatch")
    receipt={"schema":"COT001-evidence-v1","attempt_sha256":sha(ab),
             "data_sha256":sha(data),"size":len(data),"meta":meta}
    rb=encode(receipt)
    exclusive(p/"data.bin",data)
    exclusive(p/"receipt.json",rb)
    complete=clock()
    seal={"receipt_sha256":sha(rb),"completed_us":complete}
    exclusive(p/"seal.json",encode(seal))
    return o["started_us"]<=complete<=deadline

def verified(p,kind,key,pin,lo,hi,max_data=MAX_DATA):
    p=private(p)
    ab=read(p/"attempt.json",65536);a=decode(ab)
    rb=read(p/"receipt.json",65536);r=decode(rb)
    sb=read(p/"seal.json",65536);s=decode(sb)
    data=read(p/"data.bin",max_data)
    if (a!={"schema":"COT001-attempt-v1","key":key,"kind":kind,"pin":pin,"started_us":a["started_us"]}
        or r!={"schema":"COT001-evidence-v1","attempt_sha256":sha(ab),"data_sha256":sha(data),
               "size":len(data),"meta":r["meta"]}
        or s!={"receipt_sha256":sha(rb),"completed_us":s["completed_us"]}
        or type(a["started_us"]) is not int or type(s["completed_us"]) is not int
        or not lo<=a["started_us"]<=s["completed_us"]<=hi):
        raise ValueError("receipt_integrity_or_deadline")
    return data,r["meta"],a["started_us"],s["completed_us"],sha(sb)

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):raise ValueError("redirect_not_allowed")

def official_fetch():
    req=urllib.request.Request(URL,headers={"User-Agent":"REMURA-COT001-calendar/1.0","Accept":"text/html","Accept-Encoding":"identity","Cache-Control":"no-cache"})
    with urllib.request.build_opener(NoRedirect()).open(req,timeout=15) as resp:
        if resp.status!=200 or resp.geturl()!=URL:raise ValueError("unexpected_http")
        raw=resp.read(MAX_CAL+1)
        if not 1<=len(raw)<=MAX_CAL:raise ValueError("calendar_body_size")
        return raw,{"http_status":200,"source_url":URL,"http_date":resp.headers.get("Date"),"observed_us":clock()}

def monday(d):return d-timedelta(days=d.weekday())
def calendar_bounds(d):
    if d.weekday()!=0 or not date(2027,1,4)<=d<=date(2027,12,27):
        raise ValueError("calendar_day")
    return at(d,7,30),at(d,7,35)

def calendar_run(parent,day,pin,cal,fetch=official_fetch,preflight=False):
    from cot001_qa import parse_schedule
    key=day.isoformat()
    if preflight:
        lo=clock();hi=lo+60*SECOND
    else:lo,hi=calendar_bounds(day)
    p,a=claim(parent,key,"calendar-preflight" if preflight else "calendar",pin,lo,hi)
    raw=b"";meta={"status":"fetch_failed","source_url":URL}
    try:
        raw,http=fetch()
        meta=dict(http,status="parse_failed")
        if http.get("source_url")!=URL or http.get("http_status")!=200 or not a["started_us"]<=http["observed_us"]<=clock():
            raise ValueError("http_receipt")
        parsed=parse_schedule(raw)
        expected=[(r["release_date"],r["mapping_basis"]=="unmapped_holiday") for r in cal["rows"] if r["release_date"].year==2027]
        meta["status"]="verified_schedule" if parsed==expected else "schedule_diff"
        meta["parsed_2027_dates"]=len(parsed)
    except Exception:
        # Keep the received bytes and failure status; no retries or previous-week fallback.
        pass
    timely=finish(p,a,raw,meta,hi)
    return {"status":meta["status"],"timely":timely,"bytes":len(raw),"sha256":sha(raw),"observed_us":meta.get("observed_us")}

def calendar_proof(parent,decision,pin,cal):
    """Use only the expected week; absent/failed/changed/late means HOLD."""
    from cot001_qa import verify_schedule
    day=monday(decision.astimezone(ROME).date());key=day.isoformat()
    try:
        lo,hi=calendar_bounds(day)
        raw,meta,started,completed,seal=verified(Path(parent)/key,"calendar",key,pin,lo,hi,MAX_CAL)
        obs=meta.get("observed_us")
        t=int((decision-EPOCH).total_seconds()*SECOND)
        if completed>=t:raise ValueError("observation_not_before_decision")
        positive=(meta.get("status")=="verified_schedule" and meta.get("source_url")==URL
                  and meta.get("http_status")==200 and type(obs) is int and started<=obs<=completed
                  and verify_schedule(raw,dt(obs),decision,cal))
        return {"week":key,"verified":bool(positive),"seal_sha256":seal,"raw_sha256":sha(raw),
                "status":meta.get("status","invalid")}
    except (OSError,ValueError,TypeError,KeyError,OverflowError):
        return {"week":key,"verified":False,"status":"missing_or_invalid"}

