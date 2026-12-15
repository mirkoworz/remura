"""Read-only COT quality snapshot; no network, no change to the market database."""
import argparse
import json
import os
import re
import sqlite3
import tempfile
from datetime import datetime, date, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
from collectors.cot_live import CODES
from collectors.cot import DATASETS
from engine.storage import stamp

ROME=ZoneInfo("Europe/Rome")
# Previous weekly release was 11 Dec with reference date 8 Dec.
BASE_RELEASE=date(2026,12,11)
BASE_REPORT=date(2026,12,8)

def schedule(path):
    dates=[]
    for line in Path(path).read_text().splitlines():
        if line.startswith("OnCalendar="):
            m=re.fullmatch(r"OnCalendar=(\d{4}-\d{2})-([\d,]+) 22:10:00 Europe/Rome",line)
            if not m: raise ValueError("unrecognized COT schedule")
            dates.extend(date.fromisoformat(m[1]+"-"+d) for d in m[2].split(","))
    if not dates or len(dates)!=len(set(dates)): raise ValueError("invalid schedule")
    return sorted(dates)

def expectation(dates,now):
    local=now.astimezone(ROME)
    if local.date()<BASE_RELEASE or local.date()>dates[-1]+timedelta(days=7):
        return None,None,"schedule_outside_coverage"
    due=[d for d in dates if datetime.combine(d,time(22,25),ROME)<=local]
    if not due: return BASE_RELEASE,BASE_REPORT,"weekly_baseline"
    last=due[-1]
    if last.weekday() not in (2,4): return last,None,"holiday_mapping_unverified"
    return last,last-timedelta(days=2),"regular_release_provisional"

def net(payload,dataset):
    keys=DATASETS[dataset][1]
    p=payload["positions"]
    return {"first_net":p[keys[0]]-p[keys[1]],"second_net":p[keys[2]]-p[keys[3]]}

def snapshot(db,dates,now):
    cutoff=stamp(now.isoformat())
    release,expected,basis=expectation(dates,now)
    c=sqlite3.connect(Path(db).resolve().as_uri()+"?mode=ro",uri=True)
    try:
        # A consistent read snapshot across all tracked markets.
        c.execute("BEGIN")
        markets=[]
        for dataset,codes in CODES.items():
            for code in codes:
                rows=c.execute("""SELECT event_at,available_at,revision,payload FROM observations
                    WHERE source='cftc' AND synthetic=0 AND series=? AND instrument=?
                      AND available_at<=? AND received_at<=?
                    ORDER BY event_at DESC,revision DESC""",
                    ("cot_"+dataset,code,cutoff,cutoff))
                unique=[]
                for row in rows:
                    if not unique or row[0]!=unique[-1][0]: unique.append(row)
                    if len(unique)==2: break
                item={"dataset":dataset,"contract_code":code}
                if not unique:
                    item["state"]="missing"
                else:
                    event,available,revision,body=unique[0]
                    p=json.loads(body); observed=date.fromisoformat(event[:10]); n=net(p,dataset)
                    state="schedule_uncertain" if expected is None else ("up_to_expected" if observed>=expected else "late_or_missing")
                    item.update({"state":state,"market_name":p["market_name"],"report_date":observed.isoformat(),
                                 "first_observed_at":available,"revision":revision,"open_interest":p["open_interest"],
                                 "positions":p["positions"],"net":n})
                    if len(unique)>1:
                        previous=json.loads(unique[1][3]); prev_net=net(previous,dataset)
                        item["previous_report_date"]=unique[1][0][:10]
                        item["net_change"]={k:n[k]-prev_net[k] for k in n}
                markets.append(item)
        counts={k:sum(m["state"]==k for m in markets) for k in ("up_to_expected","late_or_missing","missing","schedule_uncertain")}
        return {"schema":"remura-cot-status-v1","generated_at":cutoff,"data_kind":"official_cftc_real",
                "last_expected_release":release.isoformat() if release else None,
                "expected_report_date":expected.isoformat() if expected else None,
                "expectation_basis":basis,"counts":counts,"markets":markets,
                "note":"Freshness is relative to tentative release schedule, not proof of provider publication or trading edge."}
    finally: c.close()

def write_atomic(path,data):
    path=Path(path)
    with tempfile.NamedTemporaryFile(mode="w",dir=path.parent,encoding="utf-8",delete=False) as f:
        name=f.name
        try:
            json.dump(data,f,ensure_ascii=False,allow_nan=False,indent=2)
            f.write("\n");f.flush();os.fsync(f.fileno())
            os.replace(name,path)
        finally:
            if os.path.exists(name):os.unlink(name)

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--root",type=Path,required=True)
    args=p.parse_args()
    root=args.root
    data=snapshot(root/"data/remura.sqlite",schedule(root/"systemd/remura2-cot.timer"),datetime.now(timezone.utc))
    write_atomic(root/"exports/cot-status-v1.json",data)
    print(json.dumps({"generated_at":data["generated_at"],"counts":data["counts"],"expected_report_date":data["expected_report_date"]}))
if __name__=="__main__": main()
