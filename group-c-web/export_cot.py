"""Offline export of a verified immutable COT SQLite backup; no provider calls.
Development only. Contract proposed, not agreed with Group B."""
import argparse, json, sqlite3
from pathlib import Path
from datetime import datetime, timezone

def export(path):
    path=Path(path).resolve(strict=True)
    if not path.is_file(): raise ValueError("not a file")
    with sqlite3.connect(path.as_uri()+"?mode=ro&immutable=1",uri=True) as db:
        db.execute("PRAGMA query_only=ON")
        if db.execute("PRAGMA integrity_check").fetchone()[0]!="ok": raise ValueError("integrity")
        rows=db.execute("""SELECT instrument,series,event_at,available_at,received_at,revision,payload
         FROM observations a WHERE source='cftc' AND synthetic=0 AND series IN ('cot_tff','cot_disagg')
         AND revision=(SELECT MAX(b.revision) FROM observations b WHERE b.source=a.source AND
           b.instrument=a.instrument AND b.series=a.series AND b.event_at=a.event_at AND b.synthetic=0)
         ORDER BY series,instrument,event_at LIMIT 10001""").fetchall()
    if len(rows)>10000: raise ValueError("snapshot too large")
    result=[]
    for code,series,event,available,received,revision,body in rows:
        p=json.loads(body)
        if p.get("availability_basis")!="first_observed_public_api" or p["report_date"]!=event[:10]:
            raise ValueError("unexpected provenance")
        result.append(dict(source="cftc",synthetic=False,instrument=code,series=series,
          report_date=p["report_date"],market_name=p["market_name"],open_interest=p["open_interest"],
          positions=p["positions"],available_at=available,received_at=received,revision=revision))
    return dict(schema="remura.cot.snapshot.v1",kind="historical_real",generated_at=datetime.now(timezone.utc).isoformat(),rows=result)

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--backup",required=True,type=Path,help="Immutable standalone SQLite backup, never active DB")
    p.add_argument("--output",required=True,type=Path)
    a=p.parse_args()
    if a.backup.resolve()==a.output.resolve(): raise ValueError("input equals output")
    data=export(a.backup)
    with a.output.open("x",encoding="utf-8") as f: json.dump(data,f,ensure_ascii=False,allow_nan=False)
    print(json.dumps({"rows":len(data["rows"]),"contracts":len({(r["series"],r["instrument"]) for r in data["rows"]})}))
