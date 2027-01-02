"""Read-only validation of the single isolated R2-NEW.177 public pilot.
No transport or persistence of observations. Reports counts, not prices/values.
"""
import json,sys,resource,time,sqlite3
from pathlib import Path
from datetime import date,timedelta
from decimal import Decimal
ROOT=Path("/srv/remura2")
STAGE=ROOT/"stage-r2-new-177"
OUT=STAGE/"private-pilot"
SERIES="PET.WCESTUS1.W"
API_SOURCE="https://api.eia.gov/v2/seriesid/"+SERIES
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(STAGE))
import eia_weekly_public_177 as m
def main():
    t=time.monotonic()
    report={}
    raw=(OUT/"source.html").read_bytes()
    receipt=m.Receipt(**json.loads((OUT/"receipt.json").read_text()))
    if receipt.synthetic:raise ValueError("real receipt required")
    end=date.fromisoformat(receipt.received_at[:10]);start=end-timedelta(days=399)
    cap=m.parse_candidate(SERIES,raw,receipt,start.isoformat(),end.isoformat())
    report.update(status="pass",raw_bytes=len(raw),sha256=receipt.sha256,capture_id=cap.id,
         history_rows=len(cap.rows),history_first=cap.rows[0][0],history_last=cap.rows[-1][0],
         window_rows=len(cap.selected),window_first=cap.selected[0][0],window_last=cap.selected[-1][0],
         window_nulls=sum(x[2] is None for x in cap.selected),unit=cap.rows[0][3],
         release_date=cap.release_date,received_at=receipt.received_at,gap_count=cap.gap_count,
         leading_days=cap.leading_days,trailing_days=cap.trailing_days)
    # Strictly scoped prior API rows for same series, source, requested window,
    # receipt strictly earlier than pilot. No mutation, no restating point-in-time.
    with sqlite3.connect("file:/srv/remura2/private/eia-energy.sqlite?mode=ro",uri=True) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        sql="""WITH versions AS (
          SELECT v.period,v.value_text,v.units,c.received_at,
          row_number() OVER(PARTITION BY v.period ORDER BY c.received_at DESC,c.id DESC) AS n
          FROM eia_values v JOIN eia_captures c ON v.capture_id=c.id
          WHERE c.series_id=? AND c.source_url=? AND c.received_at<? AND v.period>=? AND v.period<=?)
          SELECT period,value_text,units,received_at FROM versions WHERE n=1 ORDER BY period"""
        old={p:(v,u,r) for p,v,u,r in db.execute(sql,(SERIES,API_SOURCE,receipt.received_at,start.isoformat(),end.isoformat()))}
        db.rollback()
    public={p:(v,u) for p,k,v,u,d in cap.selected}
    common=sorted(public.keys()&old.keys())
    unit_bad=[];null_bad=[];num_bad=[];equal=0
    for p in common:
        v,u=public[p];ov,ou,_=old[p]
        if u!=ou:unit_bad.append(p)
        elif (v is None)!=(ov is None):null_bad.append(p)
        elif v is None or Decimal(v)==Decimal(ov):equal+=1
        else:num_bad.append(p)
    report["api_overlap"]={
        "scope":"same series/source, latest prior archived per period, selected 400-day window",
        "api_rows":len(old),"common":len(common),"exact_numeric_or_both_null":equal,"unit_mismatch":unit_bad,
        "null_mismatch":null_bad,"numeric_mismatch":num_bad,
        "api_first":min(old,default=None),"api_last":max(old,default=None),
        "api_last_receipt":max((r for v,u,r in old.values()),default=None),
        "public_only_periods":sorted(public.keys()-old.keys()),"prior_api_only_periods":sorted(old.keys()-public.keys())
    }
    report.update(parse_and_overlap_seconds=round(time.monotonic()-t,4),rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        point_in_time_attested=False,actual_archive_written=False)
    print(json.dumps(report,sort_keys=True));return 0
if __name__=="__main__":
    try:raise SystemExit(main())
    except Exception as e:
        print(json.dumps({"status":"hold","reason":str(e) if isinstance(e,m.Reject) else type(e).__name__}))
        raise SystemExit(1)
