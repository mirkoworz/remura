"""Read-only ECB reference-rate export for the REMURA interface."""
from datetime import datetime,timezone,date,timedelta
from pathlib import Path
import sqlite3,json
from collectors.ecb_fx import CURRENCIES
from engine.storage import stamp
from engine.cot_status import write_atomic
def snapshot(db,now):
    cutoff=stamp(now.isoformat());today=date.fromisoformat(cutoff[:10])
    c=sqlite3.connect(Path(db).resolve().as_uri()+"?mode=ro",uri=True)
    try:
        c.execute("BEGIN");pairs=[]
        for code in CURRENCIES:
            pair="EUR"+code
            rows=c.execute("""SELECT event_at,available_at,revision,payload FROM observations WHERE source='ecb' AND series='fx_reference_daily' AND instrument=? AND synthetic=0 AND available_at<=? AND received_at<=? ORDER BY event_at DESC,revision DESC""",(pair,cutoff,cutoff))
            history=[];seen=set()
            for event,available,revision,body in rows:
                d=event[:10]
                if d in seen:continue
                seen.add(d);p=json.loads(body)
                if p.get("kind")!="official_reference_rate":raise ValueError("unexpected data kind")
                history.append({"date":d,"rate":p["rate"],"first_observed_at":available,"revision":revision})
                if len(history)>=90:break
            latest=history[0] if history else None
            age=(today-date.fromisoformat(latest["date"])).days if latest else None
            pairs.append({"pair":pair,"state":"missing" if latest is None else ("review_required" if age>4 else "available"),"calendar_age_days":age,"latest":latest,"history":list(reversed(history))})
        return {"schema":"remura-fx-reference-v1","generated_at":cutoff,"data_kind":"official_reference_rate","attribution":"European Central Bank","pairs":pairs,"note":"Daily informational reference rates; not execution prices. Age >4 calendar days triggers review, not a proof of missed ECB release. No volume or delta."}
    finally:c.close()
def main():
    import argparse
    p=argparse.ArgumentParser();p.add_argument("--root",type=Path,required=True);a=p.parse_args()
    d=snapshot(a.root/"data/remura.sqlite",datetime.now(timezone.utc))
    write_atomic(a.root/"exports/fx-reference-v1.json",d)
    print(json.dumps({"generated_at":d["generated_at"],"pairs":len(d["pairs"]),"available":sum(p["state"]=="available" for p in d["pairs"])}))
if __name__=="__main__":main()
