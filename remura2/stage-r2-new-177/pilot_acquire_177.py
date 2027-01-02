"""R2-NEW.177: separately authorized SINGLE public DNav pilot, not EIA API.
Never call from a timer; no API credential or live archive connection.
"""
import argparse,hashlib,json,os,resource,shutil,sqlite3,sys,time
from pathlib import Path
from email.utils import parsedate_to_datetime
from urllib.request import Request,build_opener,ProxyHandler
from urllib.error import HTTPError

ROOT=Path("/srv/remura2")
STAGE=ROOT/"stage-r2-new-177"
OUT=STAGE/"private-pilot"
URL="https://www.eia.gov/dnav/pet/hist/LeafHandler.ashx?f=W&n=PET&s=WCESTUS1"
SERIES="PET.WCESTUS1.W"
DAY="2027-01-02"
RESERVATION="eia-public:R2-NEW.177:"+SERIES+":"+DAY
def digest(b):return hashlib.sha256(b).hexdigest()
def write_once(path,data):
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,"wb") as f:f.write(data);f.flush();os.fsync(f.fileno())
def date_header(headers,field):
    s=headers.get(field)
    if s is None:return None
    try:
        x=parsedate_to_datetime(s)
        return x.isoformat() if x.tzinfo else None
    except (ValueError,TypeError,OverflowError):return None
def check_pins():
    pins=json.loads((ROOT/"stage-r2-new-176/SOURCE-LOCK.json").read_text())["oracle_source_sha256"]
    return all(digest((ROOT/k).read_bytes())==v for k,v in pins.items()) and digest((ROOT/"stage-r2-new-176/eia_weekly_public_176.py").read_bytes())=="6077a0f7a83dbdefa990b41dfb0d3190259af4039091d44252cb9996d5bf156c"
def run():
    sys.path.insert(0,str(ROOT))
    from collectors import eia_energy as e
    from engine.storage import Store
    from engine.quota import QuotaManager
    t=time.monotonic()
    report={"pilot":"R2-NEW.177","series":SERIES,"url":URL,"attempted_http":0,"status":"preflight"}
    try:
        at=e.now()
        if at[:10]!=DAY or not check_pins() or STAGE.resolve()!=STAGE or STAGE.stat().st_uid!=os.geteuid() or shutil.disk_usage(STAGE).free<e.FLOOR:
            raise RuntimeError("guard")
        OUT.mkdir(mode=0o700,exist_ok=False)
        request=Request(URL,headers={"Accept":"text/html","User-Agent":"REMURA-Energy/2.0 public historical research"})
        opener=build_opener(ProxyHandler({}),e.NoRedirect())
        q=QuotaManager(Store(ROOT/"data/remura.sqlite"),ROOT/"config/quotas.json")
        decision=q.reserve("eia",RESERVATION,now=at)
        report.update(reservation=decision,request_started_at=at,quota_day=DAY)
        if decision=="granted":
            report["attempted_http"]=1
            try:
                with opener.open(request,timeout=25) as r:
                    status=int(r.status);ctype=r.headers.get_content_type()
                    report.update(http_status=status,content_type=ctype,exact_final_url=(r.geturl()==URL),
                                  server_date=date_header(r.headers,"Date"),last_modified=date_header(r.headers,"Last-Modified"))
                    if status!=200 or ctype!="text/html" or r.geturl()!=URL:report["status"]="reject_response"
                    else:
                        raw=r.read(e.MAX_BYTES+1)
                        if not 0<len(raw)<=e.MAX_BYTES:report["status"]="reject_size"
                        else:
                            received=e.now()
                            if received<at:raise RuntimeError("clock")
                            rec=dict(url=URL,received_at=received,raw_bytes=len(raw),sha256=digest(raw),
                                     content_type=ctype,http_status=status,synthetic=False)
                            write_once(OUT/"source.html",raw)
                            write_once(OUT/"receipt.json",(json.dumps(rec,sort_keys=True)+"\n").encode())
                            report.update(receipt=rec,status="raw_isolated")
            except HTTPError as ex:
                report.update(status="http_error_stop",http_status=int(ex.code),content_type=ex.headers.get_content_type() if ex.headers else None)
                ex.close()
            except Exception as ex:
                report.update(status="transport_or_local_stop",exception_type=type(ex).__name__)
        else:report["status"]="reservation_not_granted"
        with sqlite3.connect("file:/srv/remura2/data/remura.sqlite?mode=ro",uri=True) as db:
            report["budget"]=db.execute("select used,cap from budgets where provider='eia' and day=?",(DAY,)).fetchone()
            report["receipt_reservations"]=db.execute("select count(*) from reservations where provider='eia' and day=? and request_id=?",(DAY,RESERVATION)).fetchone()[0]
        report.update(wall_seconds=round(time.monotonic()-t,4),rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
        write_once(OUT/"acquisition-report.json",(json.dumps(report,sort_keys=True)+"\n").encode())
    except Exception as ex:
        report.update(status="preflight_or_report_stop",exception_type=type(ex).__name__)
    print(json.dumps(report,sort_keys=True))
    return 0 if report["status"]=="raw_isolated" else 1
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--once",action="store_true",required=True);p.parse_args()
    os.umask(0o077)
    raise SystemExit(run())
