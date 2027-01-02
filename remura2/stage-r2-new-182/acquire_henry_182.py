"""R2-NEW.182: one-shot public Henry Hub acquisition, separately authorized.
No API credentials, retries, redirects, proxy, archive writes or scheduler.
Raw isolation only; validation is a separate offline program.
"""
import json,sys,os,sqlite3,shutil,time,resource,hashlib
from pathlib import Path
from datetime import date,timedelta
from decimal import Decimal
from urllib.request import Request,build_opener,ProxyHandler
from urllib.error import HTTPError
sys.dont_write_bytecode=True
ROOT=Path("/srv/remura2")
STAGE=ROOT/"stage-r2-new-182"
OUT=STAGE/"private"
DAY="2027-01-02"
SERIES="NG.RNGWHHD.W"
URL="https://www.eia.gov/dnav/ng/hist/rngwhhdw.htm"
ID="eia-public:R2-NEW.182:"+SERIES+":"+DAY
def need(test,reason):
    if not test:raise RuntimeError(reason)
def sha(raw):return hashlib.sha256(raw).hexdigest()
def load_reuse():
    prior=ROOT/"stage-r2-new-181"
    for f,d in {"batch_public_181.py":"563383212c37dc56b53ef802d40d4290cb224ff736c7a8fc4a9dcc5ba125de47","eia_weekly_public_181.py":"6c8ff943329111e91e5bf3b76eafd872c6f06bf6e528c47a7122d135b00fa9f0"}.items():
        need(sha((prior/f).read_bytes())==d,".181 pin")
    pins=json.loads((ROOT/"stage-r2-new-176/SOURCE-LOCK.json").read_text())["oracle_source_sha256"]
    need(all(sha((ROOT/k).read_bytes())==v for k,v in pins.items()),"operational pins")
    sys.path.insert(0,str(prior))
    import batch_public_181 as b
    need(b.check_pins() and b.m.SOURCES[SERIES].url==URL and b.m.SOURCES[SERIES].unit=="$/MMBTU","prior/source pins")
    return b
def ledger():
    with sqlite3.connect("file:/srv/remura2/data/remura.sqlite?mode=ro",uri=True) as db:
        db.execute("PRAGMA query_only=ON");db.execute("BEGIN")
        budget=db.execute("select used,cap from budgets where provider='eia' and day=?",(DAY,)).fetchone()
        rows=db.execute("select request_id,units from reservations where provider='eia' and day=? order by request_id",(DAY,)).fetchall()
        db.rollback()
    return dict(budget=budget,count=len(rows),units=sum(x[1] for x in rows),digest=sha(json.dumps(rows,separators=(",",":")).encode()),own=[x for x in rows if x[0]==ID])
def prior(b,at):
    end=date.fromisoformat(at[:10]);start=end-timedelta(days=399)
    old,amb=b.old_lookup(SERIES,at,start.isoformat(),end.isoformat())
    p=sorted(old)
    need(len(p)==54 and p[0]=="2025-12-05" and p[-1]=="2026-12-11" and all(date.fromisoformat(x).weekday()==4 for x in p) and all((date.fromisoformat(y)-date.fromisoformat(x)).days==7 for x,y in zip(p,p[1:])) and not amb and all(v is not None and u=="$/MMBTU" and Decimal(v).is_finite() for v,u,r in old.values()),"prior shape")
    return dict(count=len(p),first=p[0],last=p[-1],unit="$/MMBTU",ambiguity=amb,last_receipt=max(r for v,u,r in old.values()))
def run():
    t=time.monotonic();result=dict(version="R2-NEW.182",series=SERIES,url=URL,status="preflight",attempted_http=0,actual_archive_written=False)
    created=False
    try:
        b=load_reuse();at=b.e.now()
        need(at[:10]==DAY and STAGE.resolve()==STAGE and STAGE.stat().st_uid==os.geteuid() and shutil.disk_usage(STAGE).free>=b.e.FLOOR,"day/path/disk")
        result["prior"]=prior(b,at);before=ledger();result["quota_before"]=before
        need(before["budget"]==(14,24) and before["count"]==before["units"]==14 and before["digest"]=="db7b067b562673c8784c4a4c6a7aed843e77be225c91fa1efb178879d067e58a" and not before["own"],"ledger changed")
        OUT.mkdir(mode=0o700,exist_ok=False);created=True
        need(b.safe_dir(OUT),"private directory")
        req=Request(URL,headers={"Accept":"text/html","User-Agent":"REMURA-Energy/2.0 public historical research"})
        op=build_opener(ProxyHandler({}),b.e.NoRedirect())
        q=b.QuotaManager(b.Store(ROOT/"data/remura.sqlite"),ROOT/"config/quotas.json")
        decision=q.reserve("eia",ID,now=at)
        result.update(reservation=decision,request_started_at=at,quota_day=DAY)
        if decision=="granted":
            time.sleep(1);result["attempted_http"]=1
            try:
                with op.open(req,timeout=25) as r:
                    status=int(r.status);ctype=r.headers.get_content_type()
                    result.update(http_status=status,content_type=ctype,exact_final_url=(r.geturl()==URL),server_date=b.header_date(r.headers,"Date"),last_modified=b.header_date(r.headers,"Last-Modified"))
                    if status!=200 or ctype!="text/html" or r.geturl()!=URL:result["status"]="reject_response"
                    else:
                        raw=r.read(b.e.MAX_BYTES+1)
                        if not 0<len(raw)<=b.e.MAX_BYTES:result["status"]="reject_size"
                        else:
                            received=b.e.now();need(received>=at and received[:10]==DAY,"clock")
                            rec=dict(url=URL,received_at=received,raw_bytes=len(raw),sha256=sha(raw),content_type=ctype,http_status=status,synthetic=False)
                            b.write_once(OUT/"source.html",raw);b.write_json(OUT/"receipt.json",rec)
                            result.update(receipt=rec,status="raw_isolated")
            except HTTPError as x:
                result.update(status="http_error_stop",http_status=int(x.code),content_type=x.headers.get_content_type() if x.headers else None);x.close()
            except Exception as x:result.update(status="transport_or_local_stop",exception_type=type(x).__name__)
        else:result["status"]="reservation_not_granted"
        after=ledger();result["quota_after"]=after
        if after["budget"]!=(15,24) or after["own"]!=[(ID,1)] or after["count"]!=15 or after["units"]!=15:
            result["status"]="hold_ledger"
    except Exception as x:result.update(status="preflight_or_report_stop",reason=str(x) if type(x) is RuntimeError else type(x).__name__)
    result.update(wall_seconds=round(time.monotonic()-t,4),rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
    if created:b.write_json(OUT/"acquisition.json",result)
    print(json.dumps(result,sort_keys=True));return 0 if result["status"]=="raw_isolated" else 1
if __name__=="__main__":
    if sys.argv[1:]!=["--once"]:raise SystemExit("explicit --once required")
    os.umask(0o077);raise SystemExit(run())
