"""R2-NEW.178: scoped, separately authorized serial public DNav batch.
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
ROOT=Path("/srv/remura2");STAGE=ROOT/"stage-r2-new-178";OUT=STAGE/"private-batch";DAY="2027-01-02"
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(STAGE))
from collectors import eia_energy as e
from engine.storage import Store
from engine.quota import QuotaManager
import eia_weekly_public_178 as m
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
    return all(sha((ROOT/k).read_bytes())==v for k,v in pins.items()) and sha((ROOT/"stage-r2-new-177/eia_weekly_public_177.py").read_bytes())=="e034e7b50cd41948c7181d0d5713ace11a6421c0c34b0a4600c1fb1f80f3256a"
def safe_dir(p):
    s=p.lstat()
    return p.resolve()==p and stat.S_ISDIR(s.st_mode) and s.st_uid==os.geteuid() and stat.S_IMODE(s.st_mode)==0o700
def request_id(series):return "eia-public:R2-NEW.178:"+series+":"+DAY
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
def validation(series,raw,receipt):
    t=time.monotonic()
    end=date.fromisoformat(receipt.received_at[:10]);start=end-timedelta(days=399)
    cap=m.parse_candidate(series,raw,receipt,start.isoformat(),end.isoformat())
    with sqlite3.connect("file:/srv/remura2/private/eia-energy.sqlite?mode=ro",uri=True) as db:
        db.execute("PRAGMA query_only=ON");db.execute("BEGIN")
        sql="""WITH versions AS (
        SELECT v.period,v.value_text,v.units,c.received_at,
        row_number() OVER(PARTITION BY v.period ORDER BY c.received_at DESC,c.id DESC) AS n
        FROM eia_values v JOIN eia_captures c ON v.capture_id=c.id
        WHERE c.series_id=? AND c.source_url=? AND c.received_at<? AND v.period>=? AND v.period<=?)
        SELECT period,value_text,units,received_at FROM versions WHERE n=1 ORDER BY period"""
        old={p:(v,u,r) for p,v,u,r in db.execute(sql,(series,e.BASE+series,receipt.received_at,start.isoformat(),end.isoformat()))}
        db.rollback()
    public={p:(v,u) for p,k,v,u,d in cap.selected};overlap=compare(public,old)
    clean=overlap["common"]>0 and overlap["exact_numeric_or_both_null"]==overlap["common"] and not any(overlap[x] for x in ("unit_mismatch","null_mismatch","numeric_mismatch","prior_api_only_periods","public_only_nulls")) and cap.gap_count==0
    return dict(status="pass" if clean else "hold_overlap_or_coverage",capture_id=cap.id,
        history_rows=len(cap.rows),history_first=cap.rows[0][0],history_last=cap.rows[-1][0],
        window_rows=len(cap.selected),window_first=cap.selected[0][0],window_last=cap.selected[-1][0],
        window_nulls=sum(x[2] is None for x in cap.selected),unit=cap.rows[0][3],release_date=cap.release_date,
        received_at=receipt.received_at,gap_count=cap.gap_count,leading_days=cap.leading_days,trailing_days=cap.trailing_days,
        api_overlap=overlap,parse_and_overlap_seconds=round(time.monotonic()-t,4),point_in_time_attested=False,actual_archive_written=False)
def run(series):
    t=time.monotonic();url=m.SOURCES[series].url;result={"version":"R2-NEW.178","series":series,"url":url,"attempted_http":0,"status":"preflight"}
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
