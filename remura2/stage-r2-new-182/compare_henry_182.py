"""R2-NEW.182 offline comparison of the single authorized raw capture.
No network, reservation, archive writes, fresh receipts or scheduling.
"""
from pathlib import Path
from datetime import date,timedelta
from decimal import Decimal
import json,os,stat,resource,time
import acquire_henry_182 as a
import henry_legacy_182 as m
RAW=a.OUT
EXPECTED_NEW=["2026-12-18","2026-12-25"]
def need(test,reason):
    if not test:raise m.Reject(reason)
def safe_file(p):
    s=p.lstat()
    return p.resolve()==p and stat.S_ISREG(s.st_mode) and s.st_uid==os.geteuid() and stat.S_IMODE(s.st_mode)==0o600
def compare(public,old):
    common=sorted(public.keys()&old.keys());eq=0;bad_u=[];bad_n=[];bad_v=[]
    for p in common:
        v,u=public[p];ov,ou,r=old[p]
        if u!=ou:bad_u.append(p)
        elif (v is None)!=(ov is None):bad_n.append(p)
        elif v is None or Decimal(v)==Decimal(ov):eq+=1
        else:bad_v.append(p)
    new=sorted(public.keys()-old.keys())
    return dict(api_rows=len(old),common=len(common),exact_numeric_or_both_null=eq,unit_mismatch=bad_u,null_mismatch=bad_n,numeric_mismatch=bad_v,public_only_periods=new,prior_api_only_periods=sorted(old.keys()-public.keys()),public_only_nulls=[p for p in new if public[p][0] is None])
def coverage(cap,ov,old,amb):
    p=sorted(old)
    return (len(p)==54 and p[0]=="2025-12-05" and p[-1]=="2026-12-11" and all((date.fromisoformat(y)-date.fromisoformat(x)).days==7 for x,y in zip(p,p[1:]))
        and all(v is not None and u==m.UNIT and Decimal(v).is_finite() for v,u,r in old.values()) and not amb
        and ov["common"]==ov["exact_numeric_or_both_null"]==54
        and not any(ov[k] for k in ("unit_mismatch","null_mismatch","numeric_mismatch","prior_api_only_periods","public_only_nulls"))
        and ov["public_only_periods"]==EXPECTED_NEW and cap.release_date=="2026-12-30" and cap.next_release_date=="2027-01-06"
        and cap.historical_absent_periods==("2005-09-30",) and cap.gap_count==0 and len(cap.selected)==56 and cap.leading_days==6 and cap.trailing_days==8
        and all(v is not None and u==m.UNIT and date.fromisoformat(d).weekday()==4 for d,k,v,u,desc in cap.selected))
def run():
    t=time.monotonic();result=dict(version=m.VERSION,series=m.SERIES,status="preflight",new_http_requests=0,new_reservations=0,actual_archive_written=False,point_in_time_attested=False)
    try:
        b=a.load_reuse();before=a.ledger()
        need(before["budget"]==(15,24) and before["own"]==[(a.ID,1)] and before["digest"]=="2f2347e78a8cabc629f5b80af3df21a51d4ac52b41a0dc4b9e1570aef7f20a23","ledger pin")
        need(b.safe_dir(RAW) and all(safe_file(RAW/f) for f in ("source.html","receipt.json","acquisition.json")),"private originals")
        raw=(RAW/"source.html").read_bytes()
        rec=m.Receipt(**json.loads((RAW/"receipt.json").read_text()))
        acq=json.loads((RAW/"acquisition.json").read_text())
        need(acq["version"]==m.VERSION and acq["series"]==m.SERIES and acq["receipt"]==rec.__dict__ and acq["status"]=="raw_isolated" and acq["attempted_http"]==1 and acq["reservation"]=="granted" and acq["exact_final_url"] is True and acq["quota_after"]["digest"]==before["digest"],"acquisition pin")
        end=date.fromisoformat(rec.received_at[:10]);start=end-timedelta(days=399)
        cap=m.parse_candidate(m.SERIES,raw,rec,start.isoformat(),end.isoformat())
        old,amb=b.old_lookup(m.SERIES,rec.received_at,start.isoformat(),end.isoformat())
        public={d:(v,u) for d,k,v,u,desc in cap.selected};ov=compare(public,old)
        need(ov=={k:v for k,v in b.compare(public,old).items() if k in ov},"independent comparison agreement")
        after=a.ledger()
        need(before==after and a.load_reuse() is b and m.sha((RAW/"source.html").read_bytes())==rec.sha256,"post pins")
        ok=coverage(cap,ov,old,amb)
        result.update(status="pass" if ok else "hold_overlap_or_coverage",receipt=rec.__dict__,capture_id=cap.capture_id,profile=m.PROFILE,history_rows=len(cap.rows),history_first=cap.rows[0][0],history_last=cap.rows[-1][0],history_nulls=sum(v is None for d,k,v,u,desc in cap.rows),unit=m.UNIT,release_date=cap.release_date,next_release_date_printed=cap.next_release_date,window_rows=len(cap.selected),window_first=cap.selected[0][0],window_last=cap.selected[-1][0],window_nulls=sum(v is None for d,k,v,u,desc in cap.selected),gap_count=cap.gap_count,leading_days=cap.leading_days,trailing_days=cap.trailing_days,implicit_wrapper=cap.implicit_wrapper,annual_separators=cap.annual_separators,historical_absent_periods=cap.historical_absent_periods,first_unpublished_slot="1997-01-03",api_overlap=ov,ambiguous_latest_periods=amb,quota_snapshot_unchanged=after==before,quota_before=before,quota_after=after,prior_last_receipt=max((r for v,u,r in old.values()),default=None),pins_unchanged=True,decimal_comparison="exact Decimal equality; original 2-place price text retained")
    except Exception as x:result.update(status="hold_parser_or_archive",reason=str(x) if type(x) in (m.Reject,RuntimeError) else type(x).__name__)
    result.update(wall_seconds=round(time.monotonic()-t,4),rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
    print(json.dumps(result,sort_keys=True));return 0 if result["status"]=="pass" else 1
if __name__=="__main__":raise SystemExit(run())
