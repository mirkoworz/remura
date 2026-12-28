"""Pinned production entry point. Fixed DB, calendar, private spool, no external trade API."""
import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from datetime import datetime,timezone

ROOT=Path("/srv/remura2/group-a-dev/cot001")
BASE=Path("/srv/remura2/private/cot001/runtime-v1")
DB=Path("/srv/remura2/data/remura.sqlite")
REQUIRED={
    "cot001_science.py",
    "pit/COT-001-PROTOCOL-v1.json","pit/COT-001-PREREG-v1.md",
    "pit/COT-001-ROSTER-2027.json","pit/cftc_calendar_20261228.json",
    "pit/cot001_calendar.py","pit/cot001_price_audit.py","pit/test_cot001_pit.py",
    "runtime/cot001_capture.py","runtime/cot001_evaluator.py","runtime/cot001_qa.py",
    "runtime/cot001_snapshot.py","runtime/test_cot001_runtime.py",
    "runtime/cot001_records.py","runtime/cot001_dispatch.py","runtime/cot001_review.py",
    "runtime/cot001_launcher.py","runtime/test_cot001_orchestration.py",
}

def sha(blob):return hashlib.sha256(blob).hexdigest()

def verify_manifest(root,expected):
    root=Path(root)
    raw=(root/"runtime/COT001-RELEASE-v1.json").read_bytes()
    if not re.fullmatch(r"[a-f0-9]{64}",expected) or sha(raw)!=expected:raise ValueError("manifest_sha")
    m=json.loads(raw)
    if (m.get("schema")!="COT001-release-v1" or set(m["files"])!=REQUIRED
        or not re.fullmatch(r"[a-f0-9]{40}",m["code_commit"]) or m["prereg_commit"]!="60c4c9abb3856be8e4f86f4a6a9f4f3e916557a8"):
        raise ValueError("manifest_contract")
    stamp=datetime.fromisoformat(m["verified_utc"].replace("Z","+00:00"))
    if stamp.tzinfo is None or stamp>=datetime(2027,1,4,tzinfo=timezone.utc):
        raise ValueError("release_pin_date")
    for name,digest in m["files"].items():
        p=root/name
        if p.is_symlink() or p.resolve()!=p.absolute() or not p.is_file() or sha(p.read_bytes())!=digest:
            raise ValueError("code_or_protocol_pin")
    return m,{"manifest_sha256":expected,"code_commit":m["code_commit"]}

def frozen_roster(root,m):
    from cot001_calendar import load,roster
    cal=load(root/"pit/cftc_calendar_20261228.json",m["files"]["pit/cftc_calendar_20261228.json"])
    slots=roster(cal)
    frozen=json.loads((root/"pit/COT-001-ROSTER-2027.json").read_bytes())
    projected=[]
    for s in slots:
        projected.append({"release_date":s["release_date"].isoformat(),"scheduled_utc":s["scheduled_utc"].isoformat(),
           "report_date":s["report_date"].isoformat() if s["report_date"] is not None else None,
           "mapping_basis":s["mapping_basis"],"decision_utc":s["decision_utc"].isoformat(),
           "previous_report_date":s["previous"]["report_date"].isoformat() if s["previous"] is not None and s["previous"]["report_date"] is not None else None,
           "status":s["roster_status"],"phase":s["phase"]})
    if (frozen["schema"]!="COT-001-frozen-roster-v1" or frozen["calendar_sha256"]!=cal["sha256"]
        or frozen["slots"]!=projected or len(slots)!=103
        or sum(s["phase"]=="feasibility" and s["roster_status"]=="planned" for s in slots)!=7
        or sum(s["phase"]=="confirmatory" and s["roster_status"]=="planned" for s in slots)!=87):
        raise ValueError("frozen_roster_mismatch")
    return cal,slots

def clock_and_disk():
    p=subprocess.run(["/usr/bin/timedatectl","show","-p","NTPSynchronized","--value"],
                     capture_output=True,text=True,timeout=2,check=True)
    if p.stdout.strip()!="yes":raise ValueError("host_clock_not_synchronized")
    if shutil.disk_usage(BASE).free<2*1024**3:raise ValueError("disk_reserve")

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("action",choices=("calendar","pre","post","gate","final","verify"))
    parser.add_argument("--manifest-sha",required=True)
    args=parser.parse_args()
    m,pin=verify_manifest(ROOT,args.manifest_sha)
    sys.path[:0]=[str(ROOT/"runtime"),str(ROOT/"pit"),str(ROOT)]
    import cot001_records as rec
    import cot001_dispatch as dispatch
    import cot001_review as review
    cal,slots=frozen_roster(ROOT,m)
    for sub in ("calendar","pre-attempt","pre","qa-window","post","gate","final"):
        rec.private(BASE/sub)
    clock_and_disk()
    d=dispatch.day_now()
    if args.action=="verify":
        print("COT001_PINS_ROSTER_PRIVATE_PATHS_NTP_DISK_OK")
        return
    if args.action=="calendar":
        if not dispatch.QA_START<=d<=dispatch.LAST or d.weekday()!=0:
            print("SKIP_CALENDAR_DATE");return
        result=rec.calendar_run(BASE/"calendar",d,pin,cal)
        # No raw body or position/price output, only acquisition status.
        print("CALENDAR_"+result["status"].upper()+"_"+("SEALED" if result["timely"] else "LATE"))
        if not result["timely"]:raise ValueError("calendar_receipt_late")
    elif args.action=="pre":print(dispatch.pre(BASE,DB,cal,slots,pin))
    elif args.action=="post":print(dispatch.post(BASE,DB,cal,slots,pin))
    elif args.action=="gate":
        state,q=review.gate_run(BASE,slots,pin,cal)
        print("QA_"+state+" WINDOWS="+str(q["support_windows"])+"/20 COT="+str(q["cot_slots"])+"/7")
    elif args.action=="final":print(review.final_run(BASE,slots,pin,cal))

if __name__=="__main__":
    try:main()
    except Exception as exc:
        # Never write an exception traceback or raw data into the service journal.
        print("COT001_FAIL_CLOSED_"+type(exc).__name__,file=sys.stderr)
        sys.exit(1)
