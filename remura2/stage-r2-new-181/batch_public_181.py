"""R2-NEW.181: scoped, separately authorized serial public DNav batch.
One irreversible quota reservation/request per allowed series. No API credentials,
retry, redirect escape, persistent archive writes, or scheduled entry point.
"""
import argparse,hashlib,json,os,resource,shutil,sqlite3,sys,time,stat
from pathlib import Path
from datetime import date,timedelta
from decimal import Decimal
from email.utils import parsedate_to_datetime
from urllib.request import Request,build_opener,ProxyHandler
from urllib.error import HTTPError
ROOT=Path("/srv/remura2");STAGE=ROOT/"stage-r2-new-181";OUT=STAGE/"private-batch";DAY="2027-01-02"
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(STAGE))
from collectors import eia_energy as e
from engine.storage import Store
from engine.quota import QuotaManager
import eia_weekly_public_181 as m
BATCH=m.AUTHORIZED_BATCH
def sha(data):return hashlib.sha256(data).hexdigest()
def write_once(path,data):
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,"wb") as f:f.write(data);f.flush();os.fsync(f.fileno())
def write_json(path,o):write_once(path,(json.dumps(o,sort_keys=True)+"\n").encode())
def header_date(headers,key):
    s=headers.get(key)
    if s is None:return None
    try:
        dt=parsedate_to_datetime(s)
        return dt.isoformat() if dt.tzinfo else None
    except (ValueError,TypeError,OverflowError):return None
def check_pins():
    pins=json.loads((ROOT/"stage-r2-new-176/SOURCE-LOCK.json").read_text())["oracle_source_sha256"]
    return all(sha((ROOT/k).read_bytes())==v for k,v in pins.items()) and all(sha((ROOT/k).read_bytes())==v for k,v in {
"stage-r2-new-178/eia_weekly_public_178.py":"065950eee870d29a9a250e4caba48ae146f29affd383383071098ab730157ccd",
"stage-r2-new-178/batch_public_178.py":"97ee54d19d43256cf407da37f0b526b9c182497c678166d3c295308ddc4683ed",
"stage-r2-new-179/gas_legacy_179.py":"2316d26bb0527f5e7e05a243f9ee67dc2390695467c70bdf459ac14e5335a717",
"stage-r2-new-179/compare_gas_179.py":"52a111571132a94e0ebea1d8f7283bc2e4b545c4e5573356df42beab7dde1943",
"stage-r2-new-180/eia_weekly_public_180.py":"1afca66536a29913639f832cb5e9e045bda8c9950b1769da98b3f5f2063ef321",
"stage-r2-new-180/batch_public_180.py":"872b51ee069493e1b563d869f44b12c0f805ed67d8e227b33fe2565cf73a7ddb"}.items())
def safe_dir(p):
    s=p.lstat()
    return p.resolve()==p and stat.S_ISDIR(s.st_mode) and s.st_uid==os.geteuid() and stat.S_IMODE(s.st_mode)==0o700
def request_id(series):return "eia-public:R2-NEW.181:"+series+":"+DAY
def compare(public,old):
    # map period -> (decimal text or None, unit); old -> (value,unit,receipt)
    common=sorted(public.keys()&old.keys());equal=0;bad_u=[];bad_n=[];bad_v=[]
    for p in common:
        v,u=public[p];ov,ou,_=old[p]
        if u!=ou:bad_u.append(p)
        elif (v is None)!=(ov is None):bad_n.append(p)
        elif v is None or Decimal(v)==Decimal(ov):equal+=1
        else:bad_v.append(p)
    new=sorted(public.keys()-old.keys())
    return dict(api_rows=len(old),common=len(common),exact_numeric_or_both_null=equal,
        unit_mismatch=bad_u,null_mismatch=bad_n,numeric_mismatch=bad_v,
        api_first=min(old,default=None),api_last=max(old,default=None),
        api_last_receipt=max((r for v,u,r in old.values()),default=None),
        public_only_periods=new,prior_api_only_periods=sorted(old.keys()-public.keys()),
        public_only_nulls=[p for p in new if public[p][0] is None])
EXPECTED_PRIOR=54
OLD_FIRST="2025-12-05";OLD_LAST="2026-12-11"
EXPECTED_NEW=["2026-12-18","2026-12-25"]
EXPECTED_RELEASE="2026-12-30"
def old_lookup(series,received,start,end):
    with sqlite3.connect("file:/srv/remura2/private/eia-energy.sqlite?mode=ro",uri=True) as db:
        db.execute("PRAGMA query_only=ON");db.execute("BEGIN")
        sql="""WITH versions AS (
        SELECT v.period,v.value_text,v.units,c.received_at,
        row_number() OVER(PARTITION BY v.period ORDER BY c.received_at DESC,c.id DESC) AS n,
        dense_rank() OVER(PARTITION BY v.period ORDER BY c.received_at DESC) AS newest
        FROM eia_values v JOIN eia_captures c ON v.capture_id=c.id
        WHERE c.series_id=? AND c.source_url=? AND c.received_at<? AND v.period>=? AND v.period<=?)
        SELECT period,value_text,units,received_at,n FROM versions WHERE newest=1 ORDER BY period,n"""
        versions=db.execute(sql,(series,e.BASE+series,received,start,end)).fetchall()
        db.rollback()
    old={};ambiguous=[]
    for p,v,u,r,n in versions:
        if n==1:old[p]=(v,u,r)
        else:
            ov,ou,orr=old[p]
            if u!=ou or (v is None)!=(ov is None) or (v is not None and Decimal(v)!=Decimal(ov)):ambiguous.append(p)
    return old,sorted(set(ambiguous))
def expected_prior(old,ambiguous):
    dates=sorted(old)
    return len(dates)==EXPECTED_PRIOR and dates[0]==OLD_FIRST and dates[-1]==OLD_LAST and all((date.fromisoformat(y)-date.fromisoformat(x)).days==7 for x,y in zip(dates,dates[1:])) and all(v is not None and u=="MBBL/D" for v,u,r in old.values()) and not ambiguous
def coverage(cap,overlap,old,ambiguous):
    return expected_prior(old,ambiguous) and overlap["common"]==EXPECTED_PRIOR and overlap["exact_numeric_or_both_null"]==EXPECTED_PRIOR and not any(overlap[x] for x in ("unit_mismatch","null_mismatch","numeric_mismatch","prior_api_only_periods","public_only_nulls")) and overlap["public_only_periods"]==EXPECTED_NEW and cap.release_date==EXPECTED_RELEASE and cap.gap_count==0 and len(cap.selected)==56 and cap.leading_days==6 and cap.trailing_days==8 and all(x[2] is not None and x[3]=="MBBL/D" and date.fromisoformat(x[0]).weekday()==4 for x in cap.selected)
def prior_now(series,at):
    end=date.fromisoformat(at[:10]);start=end-timedelta(days=399)
    old,ambiguous=old_lookup(series,at,start.isoformat(),end.isoformat())
    return expected_prior(old,ambiguous)
def quota_guard(series):
    with sqlite3.connect("file:/srv/remura2/data/remura.sqlite?mode=ro",uri=True) as db:
        db.execute("PRAGMA query_only=ON")
        budget=db.execute("select used,cap from budgets where provider='eia' and day=?",(DAY,)).fetchone()
        prev=db.execute("select request_id,units from reservations where provider='eia' and day=? and request_id like 'eia-public:R2-NEW.181:%' order by request_id",(DAY,)).fetchall()
    return budget==(10+BATCH.index(series),24) and prev==sorted((request_id(s),1) for s in BATCH[:BATCH.index(series)])
def validation(series,raw,receipt):
    t=time.monotonic()
    end=date.fromisoformat(receipt.received_at[:10]);start=end-timedelta(days=399)
    cap=m.parse_candidate(series,raw,receipt,start.isoformat(),end.isoformat())
    old,ambiguous=old_lookup(series,receipt.received_at,start.isoformat(),end.isoformat())
    public={p:(v,u) for p,k,v,u,d in cap.selected};overlap=compare(public,old)
    clean=coverage(cap,overlap,old,ambiguous)
    return dict(status="pass" if clean else "hold_overlap_or_coverage",capture_id=cap.id,
        history_rows=len(cap.rows),history_first=cap.rows[0][0],history_last=cap.rows[-1][0],
        window_rows=len(cap.selected),window_first=cap.selected[0][0],window_last=cap.selected[-1][0],
        window_nulls=sum(x[2] is None for x in cap.selected),unit=cap.rows[0][3],release_date=cap.release_date,
        received_at=receipt.received_at,gap_count=cap.gap_count,leading_days=cap.leading_days,trailing_days=cap.trailing_days,
        api_overlap=overlap,ambiguous_latest_periods=ambiguous,parse_and_overlap_seconds=round(time.monotonic()-t,4),point_in_time_attested=False,actual_archive_written=False)
def run(series):
    t=time.monotonic();url=m.SOURCES[series].url;result={"version":"R2-NEW.181","series":series,"url":url,"attempted_http":0,"status":"preflight"}
    d=None
    try:
        at=e.now()
        if at[:10]!=DAY or not check_pins() or STAGE.resolve()!=STAGE or STAGE.stat().st_uid!=os.geteuid() or shutil.disk_usage(STAGE).free<e.FLOOR:
            raise RuntimeError("guard")
        OUT.mkdir(mode=0o700,exist_ok=True)
        if not safe_dir(OUT):raise RuntimeError("private directory")
        for prior in BATCH[:BATCH.index(series)]:
            p=OUT/prior
            if not safe_dir(p) or json.loads((p/"batch-result.json").read_text()).get("status")!="pass":raise RuntimeError("earlier series not passed")
        if not quota_guard(series) or not prior_now(series,at):raise RuntimeError("quota or prior changed")
        d=OUT/series;d.mkdir(mode=0o700,exist_ok=False)
        request=Request(url,headers={"Accept":"text/html","User-Agent":"REMURA-Energy/2.0 public historical research"})
        opener=build_opener(ProxyHandler({}),e.NoRedirect())
        q=QuotaManager(Store(ROOT/"data/remura.sqlite"),ROOT/"config/quotas.json")
        decision=q.reserve("eia",request_id(series),now=at)
        result.update(reservation=decision,request_started_at=at,quota_day=DAY)
        if decision=="granted":
            time.sleep(1.0);result["attempted_http"]=1
            try:
                with opener.open(request,timeout=25) as r:
                    status=int(r.status);ctype=r.headers.get_content_type()
                    result.update(http_status=status,content_type=ctype,exact_final_url=(r.geturl()==url),
                         server_date=header_date(r.headers,"Date"),last_modified=header_date(r.headers,"Last-Modified"))
                    if status!=200 or ctype!="text/html" or r.geturl()!=url:result["status"]="reject_response"
                    else:
                        raw=r.read(e.MAX_BYTES+1)
                        if not 0<len(raw)<=e.MAX_BYTES:result["status"]="reject_size"
                        else:
                            received=e.now()
                            if received<at:raise RuntimeError("clock")
                            rec=m.Receipt(url,received,len(raw),sha(raw),ctype,status,False)
                            write_once(d/"source.html",raw);write_json(d/"receipt.json",rec.__dict__)
                            result.update(receipt=rec.__dict__,status="raw_isolated")
                            try:
                                v=validation(series,raw,rec);result.update(validation=v,status=v["status"])
                            except Exception as x:result.update(status="hold_parser_or_archive",reason=str(x) if isinstance(x,m.Reject) else type(x).__name__)
            except HTTPError as x:
                result.update(status="http_error_stop",http_status=int(x.code),content_type=x.headers.get_content_type() if x.headers else None);x.close()
            except Exception as x:result.update(status="transport_or_local_stop",exception_type=type(x).__name__)
        else:result["status"]="reservation_not_granted"
        with sqlite3.connect("file:/srv/remura2/data/remura.sqlite?mode=ro",uri=True) as db:
            result["budget"]=db.execute("select used,cap from budgets where provider='eia' and day=?",(DAY,)).fetchone()
            result["receipt_reservations"]=db.execute("select count(*) from reservations where provider='eia' and day=? and request_id=?",(DAY,request_id(series))).fetchone()[0]
        result.update(wall_seconds=round(time.monotonic()-t,4),rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
        write_json(d/"batch-result.json",result)
    except Exception as x:result.update(status="preflight_or_report_stop",exception_type=type(x).__name__)
    print(json.dumps(result,sort_keys=True));return 0 if result["status"]=="pass" else 1
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--once",action="store_true",required=True);p.add_argument("--series",choices=BATCH,required=True);args=p.parse_args()
    os.umask(0o077);raise SystemExit(run(args.series))
