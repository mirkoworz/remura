"""R2-NEW.054: scheduled FRED snapshot refresh; preserve full initial history."""
import argparse,json,os,stat
from datetime import timedelta
from pathlib import Path
from collectors import fred_macro as f
from engine.storage import Store
from engine.quota import QuotaManager

VERSION="R2-NEW.063"
LOOKBACK={"D":90,"W":400,"M":730}
def plan(at):
    vintage=f.provider_day(at)-timedelta(days=1)
    rows=[]
    for s,(_,frequency) in f.SERIES.items():
        start=vintage-timedelta(days=LOOKBACK[frequency]-1)
        if frequency=="M":start=start.replace(day=1)
        rows.append((s,start.isoformat(),vintage.isoformat(),vintage.isoformat()))
    return rows

def run(archive,quota,key,at,*,capture=f.collect):
    result=[]
    for s,start,end,vintage in plan(at):
        try:
            r=capture(archive,quota,key,s,"snapshot",start,end,vintage)
            state=r.get("status")
            result.append({"series":s,"status":state,"rows":r.get("rows",0),"missing":r.get("missing",0)})
            if state=="denied":break
        except f.Reject as e:
            reason=str(e)
            state=reason if reason in ("http_429","http_error","transport_error","storage review") else "validation_error"
            result.append({"series":s,"status":state})
            if state in ("http_429","http_error","transport_error","storage review"):break
        except Exception:
            result.append({"series":s,"status":"local_error"});break
    return {"version":VERSION,"vintage":plan(at)[0][-1],"planned":len(f.SERIES),"results":result,"complete":len(result)==len(f.SERIES) and all(x["status"] in ("ok","already_captured") for x in result)}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--root",type=Path,required=True);p.add_argument("--plan-only",action="store_true");a=p.parse_args()
    at=f.now()
    if a.plan_only:
        print(json.dumps({"version":VERSION,"plan":plan(at)}));return 0
    os.umask(0o077)
    try:
        private=f.private_dir(a.root);db=private/"fred-macro.sqlite";main_db=a.root/"data/remura.sqlite"
        if not db.is_file() or not main_db.is_file():raise f.Reject("archive absent")
        st=db.lstat()
        if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.geteuid() or stat.S_IMODE(st.st_mode)!=0o600:raise f.Reject("archive permissions")
        result=run(Store(db),QuotaManager(Store(main_db),a.root/"config/quotas.json"),f.load(private),at)
        print(json.dumps(result,sort_keys=True));return 0 if result["complete"] else 1
    except Exception:
        print("FRED daily: local setup failed");return 1
if __name__=="__main__":raise SystemExit(main())
