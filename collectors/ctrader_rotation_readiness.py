"""R2-NEW.110: bounded read-only preflight and active-market evidence.
No service control, checkpoint, deletion, catalog activation or authorization.
"""
import argparse, json, os, shutil, sqlite3, subprocess, time
from contextlib import closing
from pathlib import Path
from collectors import ctrader_archive_reader as r
from collectors import ctrader_multisymbol as extra
from collectors import ctrader_live as main
from collectors import ctrader_depth_journal as depth

VERSION = "ctrader-rotation-readiness-v1"
FLOOR = 12 * 1024**3
RAM_FLOOR = 128 * 1024**2
SESSION_CAP = 50000
MIN_INTERVAL_US = 60_000_000
MAX_INTERVAL_US = 900_000_000
FRESH_US = 120_000_000
EXPECTED = {
    "main": ((main.SOURCE, main.SYMBOL),),
    "extra": tuple((extra.SOURCE, name) for name in extra.PRIORITY),
    "depth": (("ctrader_fp_depth", "EURUSD"),),
}
CAPS = {"main": main.DB_CAP, "extra": extra.CAP, "depth": depth.CAP}

def proc():
    output = subprocess.check_output(["systemctl", "show", "remura2-ctrader-live.service",
        "-p", "ActiveState", "-p", "SubState", "-p", "MainPID", "-p", "NRestarts"], text=True, timeout=5)
    return dict(line.split("=", 1) for line in output.splitlines() if "=" in line)

def running(p):
    return p.get("ActiveState") == "active" and p.get("SubState") == "running" and p.get("MainPID", "0").isdigit() and int(p["MainPID"]) > 0

def stat_files(path):
    out = {}
    for suffix in ("", "-wal", "-shm", "-journal"):
        p = Path(str(path) + suffix)
        try:
            s = p.stat()
            out[suffix or "db"] = {"bytes": s.st_size, "device": s.st_dev, "inode": s.st_ino}
        except FileNotFoundError:
            if not suffix:
                raise
    return out

def role_snapshot(root, role):
    _, rel, table, _, st, scols, pk, count_index = r.spec(role)
    path = root / rel
    before = stat_files(path)
    markets = {}
    # Do not perform full scans of tick/events; enumerate bounded session
    # rows and look up last committed identity via the primary key.
    with closing(sqlite3.connect(path.resolve(strict=True).as_uri()+"?mode=ro", uri=True, timeout=3)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        if db.execute("SELECT count(*) FROM "+st).fetchone()[0] > SESSION_CAP:
            raise ValueError("session cap")
        sessions = list(db.execute("SELECT "+scols+" FROM "+st+" ORDER BY "+pk))
        for source, instrument in EXPECTED[role]:
            ss = [s for s in sessions if s[1:3] == (source,instrument) and (role != "depth" or s[8] == 0)]
            k = source + ":" + instrument
            if not ss:
                markets[k] = {"sessions":0,"committed":0,"last_receipt":None,"state":"missing","tail_consistent":False}
                continue
            s = max(ss,key=lambda x:(x[3],x[0]))
            # Spot pre-ack is excluded as evidence of market-active reception.
            tail = db.execute("SELECT seq,received_us FROM "+table+" WHERE session=? ORDER BY seq DESC LIMIT 1",(s[0],)).fetchone()
            fresh = tail if role == "depth" else db.execute("SELECT seq,received_us FROM "+table+" WHERE session=? AND pre_ack=0 ORDER BY seq DESC LIMIT 1",(s[0],)).fetchone()
            consistent = (tail is None and s[count_index] == 0) or (tail is not None and tail[0] == s[count_index])
            if role == "depth" and tail is not None:
                consistent = consistent and tail[1] == s[7]
            markets[k] = {"sessions":len(ss),"committed":sum(x[count_index] for x in ss),
                          "last_receipt":fresh[1] if fresh else None,
                          "state":s[5] if role=="depth" else s[6],
                          "tail_consistent":bool(consistent)}
    after = stat_files(path)
    if (before["db"]["device"],before["db"]["inode"]) != (after["db"]["device"],after["db"]["inode"]):
        raise ValueError("database replaced during observation")
    return {"files":after,"markets":markets}

def snapshot(root):
    root = Path(root)
    started = time.time_ns()//1000
    p = proc()
    roles = {role:role_snapshot(root,role) for role in r.ROLES}
    p2 = proc()
    free = shutil.disk_usage(root).free
    available = int(next(line.split()[1] for line in Path("/proc/meminfo").read_text().splitlines() if line.startswith("MemAvailable:")))*1024
    total = sum(v["bytes"] for x in roles.values() for v in x["files"].values())
    # Conservative planning budget, not an actual space reservation.
    required = FLOOR + 5*total + 16*1024**2
    return {"version":VERSION,"started_us":started,"at_us":time.time_ns()//1000,
            "process":p2,"process_stable":p == p2 and running(p2),"roles":roles,
            "free_bytes":free,"required_free_bytes":required,"available_ram_bytes":available,
            "resources_ok":free>=required and available>=RAM_FLOOR and all(
                sum(v["bytes"] for v in roles[role]["files"].values()) < CAPS[role] for role in r.ROLES)}

def evaluate(a,b):
    if a["version"] != VERSION or b["version"] != VERSION:
        raise ValueError("snapshot version")
    elapsed = b["started_us"]-a["at_us"]
    interval_ok = MIN_INTERVAL_US <= elapsed <= MAX_INTERVAL_US
    stable = a["process_stable"] and b["process_stable"] and a["process"] == b["process"]
    flags = []
    if not interval_ok: flags.append("observation_interval")
    if not stable: flags.append("collector_changed_or_not_running")
    if not (a["resources_ok"] and b["resources_ok"]): flags.append("resource_review")
    markets = {}
    for role, expected in EXPECTED.items():
        old,new = a["roles"][role],b["roles"][role]
        identity_ok = all(old["files"]["db"][k] == new["files"]["db"][k] for k in ("device","inode"))
        if not identity_ok: flags.append(role+":database_replaced")
        for source,instrument in expected:
            key = source+":"+instrument
            x,y = old["markets"][key],new["markets"][key]
            delta = y["committed"]-x["committed"]
            receipt=y["last_receipt"]
            age = None if receipt is None else b["at_us"]-receipt
            recent = age is not None and 0 <= age <= FRESH_US
            ok = (identity_ok and delta>0 and y["sessions"]>=x["sessions"] and
                  x["tail_consistent"] and y["tail_consistent"] and recent and
                  receipt>a["at_us"] and y["state"]==("recording" if role=="depth" else "streaming"))
            markets[role+":"+instrument] = {"committed_delta":delta,"receipt_age_seconds":None if age is None else round(age/1e6,3),"state":y["state"],"local_activity_observed":bool(ok)}
            if not ok: flags.append(role+":"+instrument+":activity_review")
    return {"version":VERSION,"elapsed_seconds":round(elapsed/1e6,3),
            "market_activity_observed":not flags,"flags":flags,"markets":markets,
            "resources_ok":a["resources_ok"] and b["resources_ok"],
            "cutover_authorized":False,"note":"Local activity only; no provider completeness, writer quiescence or authorization. Main shared database deferred."}

def main_cli():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--interval",type=int,default=60,choices=(60,120,300))
    args=p.parse_args()
    a=snapshot(args.root)
    time.sleep(args.interval)
    b=snapshot(args.root)
    print(json.dumps({"first":a,"second":b,"assessment":evaluate(a,b)},sort_keys=True),flush=True)

if __name__=="__main__":
    main_cli()
