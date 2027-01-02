"""R2-NEW.179 offline comparison. Never opens a network connection.
Reads only the .178 gas capture and exact historical API series in mode=ro.
No new receipt, no market archive write and no quota reservation.
"""
from pathlib import Path
from datetime import date,timedelta
from decimal import Decimal
import json,os,stat,sqlite3,time,resource
import gas_legacy_179 as m

ROOT=Path("/srv/remura2")
STAGE=ROOT/"stage-r2-new-178"
RAW=STAGE/"private-batch"/m.SERIES
ARCHIVE=ROOT/"private/eia-energy.sqlite"
QUOTA=ROOT/"data/remura.sqlite"
BASE="https://api.eia.gov/v2/seriesid/"
LEDGER_DAY="2027-01-02"
def safe_dir(p):
    s=p.lstat()
    return p.resolve()==p and stat.S_ISDIR(s.st_mode) and s.st_uid==os.geteuid() and stat.S_IMODE(s.st_mode)==0o700
def safe_file(p):
    s=p.lstat()
    return p.resolve()==p and stat.S_ISREG(s.st_mode) and s.st_uid==os.geteuid() and stat.S_IMODE(s.st_mode)==0o600
def pins():
    d=json.loads((ROOT/"stage-r2-new-176/SOURCE-LOCK.json").read_text())["oracle_source_sha256"]
    result={k:m.sha((ROOT/k).read_bytes())==v for k,v in d.items()}
    result[".178 petroleum parser"]=m.sha((STAGE/"eia_weekly_public_178.py").read_bytes())=="065950eee870d29a9a250e4caba48ae146f29affd383383071098ab730157ccd"
    result[".178 batch runner"]=m.sha((STAGE/"batch_public_178.py").read_bytes())=="97ee54d19d43256cf407da37f0b526b9c182497c678166d3c295308ddc4683ed"
    return result
def ledger():
    with sqlite3.connect(QUOTA.as_uri()+"?mode=ro",uri=True) as db:
        db.execute("PRAGMA query_only=ON");db.execute("BEGIN")
        budget=db.execute("select used,cap from budgets where provider='eia' and day=?",(LEDGER_DAY,)).fetchone()
        rows=db.execute("select request_id,units from reservations where provider='eia' and day=? order by request_id",(LEDGER_DAY,)).fetchall()
        db.rollback()
    return {"budget":budget,"reservation_count":len(rows),"reserved_units":sum(x[1] for x in rows),"ledger_digest":m.sha(json.dumps(rows,separators=(",",":")).encode())}
def compare(public,old):
    common=sorted(public.keys()&old.keys());eq=0;bad_u=[];bad_n=[];bad_v=[]
    for p in common:
        v,u=public[p];ov,ou,_=old[p]
        if u!=ou:bad_u.append(p)
        elif (v is None)!=(ov is None):bad_n.append(p)
        elif v is None or Decimal(v)==Decimal(ov):eq+=1
        else:bad_v.append(p)
    new=sorted(public.keys()-old.keys())
    return dict(api_rows=len(old),common=len(common),exact_numeric_or_both_null=eq,
        unit_mismatch=bad_u,null_mismatch=bad_n,numeric_mismatch=bad_v,
        api_first=min(old,default=None),api_last=max(old,default=None),
        api_last_receipt=max((r for v,u,r in old.values()),default=None),
        public_only_periods=new,prior_api_only_periods=sorted(old.keys()-public.keys()),
        public_only_nulls=[p for p in new if public[p][0] is None])
def lookup(receipt,start,end):
    with sqlite3.connect(ARCHIVE.as_uri()+"?mode=ro",uri=True) as db:
        db.execute("PRAGMA query_only=ON");db.execute("BEGIN")
        sql="""WITH versions AS (
        SELECT v.period,v.value_text,v.units,c.received_at,
        row_number() OVER(PARTITION BY v.period ORDER BY c.received_at DESC,c.id DESC) AS n,
        dense_rank() OVER(PARTITION BY v.period ORDER BY c.received_at DESC) AS newest
        FROM eia_values v JOIN eia_captures c ON v.capture_id=c.id
        WHERE c.series_id=? AND c.source_url=? AND c.received_at<? AND v.period>=? AND v.period<=?)
        SELECT period,value_text,units,received_at,n FROM versions WHERE newest=1 ORDER BY period,n"""
        versions=db.execute(sql,(m.SERIES,BASE+m.SERIES,receipt.received_at,start,end)).fetchall()
        db.rollback()
    old={};ambiguous=[]
    for p,v,u,r,n in versions:
        if n==1:old[p]=(v,u,r)
        else:
            ov,ou,orr=old[p]
            if u!=ou or (v is None)!=(ov is None) or (v is not None and Decimal(v)!=Decimal(ov)):ambiguous.append(p)
    return old,sorted(set(ambiguous))
def run():
    t=time.monotonic();out={"version":m.VERSION,"series":m.SERIES,"status":"preflight","new_http_requests":0,"quota_reservations_created":0,"actual_archive_written":False,"point_in_time_attested":False}
    try:
        p=pins();out["source_pins"]=p;m.need(all(p.values()),"pinned sources changed")
        m.need(safe_dir(RAW.parent) and safe_dir(RAW) and all(safe_file(RAW/f) for f in ("source.html","receipt.json","batch-result.json")),"private original")
        before=ledger();out["quota_before"]=before
        raw=(RAW/"source.html").read_bytes();receipt=m.Receipt(**json.loads((RAW/"receipt.json").read_text()))
        prior=json.loads((RAW/"batch-result.json").read_text())
        m.need(prior["version"]=="R2-NEW.178" and prior["series"]==m.SERIES and prior["status"]=="hold_parser_or_archive" and prior["reason"]=="candidate page structure" and prior["receipt"]==receipt.__dict__ and prior["attempted_http"]==1 and prior["receipt_reservations"]==1 and prior["exact_final_url"] is True,".178 original metadata")
        end=date.fromisoformat(receipt.received_at[:10]);start=end-timedelta(days=399)
        cap=m.parse_candidate(m.SERIES,raw,receipt,start.isoformat(),end.isoformat())
        out.update(status="parsed",receipt=receipt.__dict__,capture_id=cap.capture_id,profile=m.PROFILE,history_rows=len(cap.rows),history_first=cap.rows[0][0],history_last=cap.rows[-1][0],history_nulls=sum(x[2] is None for x in cap.rows),unit=m.UNIT,release_date=cap.release_date,next_release_date_printed=cap.next_release_date,window_rows=len(cap.selected),window_first=cap.selected[0][0],window_last=cap.selected[-1][0],window_nulls=sum(x[2] is None for x in cap.selected),gap_count=cap.gap_count,leading_days=cap.leading_days,trailing_days=cap.trailing_days,implicit_wrapper=cap.implicit_wrapper,annual_separators=cap.annual_separators)
        old,ambiguous=lookup(receipt,start.isoformat(),end.isoformat())
        public={d:(v,u) for d,k,v,u,desc in cap.selected};ov=compare(public,old);out["api_overlap"]=ov;out["ambiguous_latest_periods"]=ambiguous
        after=ledger();out["quota_after"]=after;out["quota_snapshot_unchanged"]=after==before
        same_pin=m.sha((RAW/"source.html").read_bytes())==receipt.sha256 and pins()==p
        out["post_pins_unchanged"]=same_pin
        ok=ov["common"]>0 and ov["common"]==ov["exact_numeric_or_both_null"] and not any(ov[k] for k in ("unit_mismatch","null_mismatch","numeric_mismatch","prior_api_only_periods","public_only_nulls")) and not ambiguous and cap.gap_count==0 and out["window_nulls"]==0 and same_pin
        out["status"]="pass" if ok else "hold_overlap_or_coverage"
    except Exception as x:out.update(status="hold_parser_or_archive",reason=str(x) if isinstance(x,m.Reject) else type(x).__name__)
    out["wall_seconds"]=round(time.monotonic()-t,4);out["rss_kib"]=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    print(json.dumps(out,sort_keys=True));return 0 if out["status"]=="pass" else 1
if __name__=="__main__":raise SystemExit(run())
