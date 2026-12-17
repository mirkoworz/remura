"""R2-NEW.056: weekly EIA snapshot refresh with bounded local selection."""
import argparse,json,os,stat
from datetime import datetime,timedelta
from pathlib import Path
from collectors import eia_energy as e
from engine.storage import Store,stamp
from engine.quota import QuotaManager
VERSION="R2-NEW.056"
def plan(at):
    end=datetime.fromisoformat(stamp(at)).date()
    start=end-timedelta(days=399)
    return [(s,start.isoformat(),end.isoformat()) for s in e.SERIES]
def run(archive,quota,key,at,*,capture=e.collect):
    result=[]
    for s,a,b in plan(at):
        try:
            r=capture(archive,quota,key,s,a,b)
            state=r.get("status")
            result.append({"series":s,"status":state,"rows":r.get("rows",0),"missing":r.get("missing",0)})
            if state=="denied":break
        except e.Reject as exc:
            reason=str(exc)
            state=reason if reason in ("http_429","http_error","transport_error","storage review") else "validation_error"
            result.append({"series":s,"status":state})
            if state in ("http_429","http_error","transport_error","storage review"):break
        except Exception:
            result.append({"series":s,"status":"local_error"});break
    return {"version":VERSION,"planned":len(e.SERIES),"results":result,"complete":len(result)==len(e.SERIES) and all(x["status"] in ("ok","already_captured") for x in result)}
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--root",type=Path,required=True);p.add_argument("--plan-only",action="store_true");a=p.parse_args()
    at=e.now()
    if a.plan_only:
        print(json.dumps({"version":VERSION,"plan":plan(at)}));return 0
    os.umask(0o077)
    try:
        private=e.private_dir(a.root);db=private/"eia-energy.sqlite";main_db=a.root/"data/remura.sqlite"
        if not db.is_file() or not main_db.is_file():raise e.Reject("archive absent")
        st=db.lstat()
        if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.geteuid() or stat.S_IMODE(st.st_mode)!=0o600:raise e.Reject("archive permissions")
        result=run(Store(db),QuotaManager(Store(main_db),a.root/"config/quotas.json"),e.load(private),at)
        print(json.dumps(result,sort_keys=True));return 0 if result["complete"] else 1
    except Exception:
        print("EIA weekly: local setup failed");return 1
if __name__=="__main__":raise SystemExit(main())