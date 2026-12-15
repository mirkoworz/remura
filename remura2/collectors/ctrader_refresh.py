"""cTrader official OAuth refresh, no credential output or automatic retry."""
import fcntl,json,os,stat,sys,uuid
from pathlib import Path
from urllib.request import Request,build_opener,HTTPRedirectHandler,ProxyHandler
from urllib.parse import urlencode
from engine.storage import Store
from engine.quota import QuotaManager
from collectors.ctrader_enroll import ROOT,FIELDS,validate,save_private
from collectors.ctrader_probe import discover,ProbeError

URL="https://openapi.ctrader.com/apps/token"
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None

def load_private(directory):
    directory=Path(directory)
    d=directory.lstat()
    if not stat.S_ISDIR(d.st_mode) or d.st_uid!=os.geteuid() or stat.S_IMODE(d.st_mode)!=0o700:
        raise PermissionError("unsafe_directory")
    fd=os.open(directory/"ctrader.json",os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"r",encoding="utf-8") as f:
        s=os.fstat(f.fileno())
        if not stat.S_ISREG(s.st_mode) or s.st_uid!=os.geteuid() or stat.S_IMODE(s.st_mode)!=0o600 or s.st_size>20000:
            raise PermissionError("unsafe_file")
        obj=json.load(f)
    if obj.pop("version",None)!=1:raise ValueError("invalid_version")
    validate(obj)
    return obj

def renew_http(values):
    params={"grant_type":"refresh_token","refresh_token":values["refresh_token"],
            "client_id":values["client_id"],"client_secret":values["client_secret"]}
    req=Request(URL+"?"+urlencode(params),data=b"",method="POST",
                headers={"Accept":"application/json","Content-Type":"application/json"})
    try:
        with build_opener(ProxyHandler({}),NoRedirect()).open(req,timeout=20) as res:
            raw=res.read(32769)
            if res.status!=200 or len(raw)>32768:raise ProbeError("unexpected_refresh_response")
        obj=json.loads(raw)
    except Exception:
        # Never render an exception URL, request, response or token.
        raise ProbeError("refresh_transport_or_response_failed_no_retry") from None
    if not isinstance(obj,dict) or obj.get("errorCode") not in (None,""):
        raise ProbeError("provider_rejected_refresh")
    return obj

def rotate(directory,quota,fetch=renew_http,probe=discover):
    directory=Path(directory)
    # Native Linux advisory lock, no custom admin permissions.
    values=load_private(directory)
    fd=os.open(directory/".refresh.lock",os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    try:
        s=os.fstat(fd)
        if not stat.S_ISREG(s.st_mode) or s.st_uid!=os.geteuid() or stat.S_IMODE(s.st_mode)!=0o600:
            raise PermissionError("unsafe_lock")
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        values=load_private(directory)
        # One HTTP refresh plus two read-only verification requests.
        decision=quota.reserve("ctrader_auth","refresh-"+uuid.uuid4().hex,units=3)
        if decision!="granted":raise ProbeError("local_auth_budget_unavailable")
        result=fetch(values)
        if not isinstance(result,dict):raise ProbeError("invalid_refresh_response")
        updated={**values,"access_token":result.get("accessToken"),"refresh_token":result.get("refreshToken")}
        try:validate(updated)
        except ValueError:raise ProbeError("invalid_new_token_pair_no_retry") from None
        # The previous pair may already be invalid. Commit new pair BEFORE network verification.
        save_private(directory,updated,replace=True)
        expiry=result.get("expiresIn")
        valid_expiry=type(expiry) is int and 0<expiry<=366*86400
        if not valid_expiry or str(result.get("tokenType","")).lower()!="bearer":
            raise ProbeError("new_pair_saved_metadata_unconfirmed")
        summary=probe("live",updated["client_id"],updated["client_secret"],updated["access_token"])
        matches=[a for a in summary.get("accounts",[]) if a.get("broker")=="FP Trading" and a.get("environment")=="live"]
        if summary.get("scope")!="accounts" or len(matches)!=1:
            raise ProbeError("new_pair_saved_scope_or_account_unconfirmed")
        return {"status":"refreshed_verified","scope":"accounts","broker":"FP Trading",
                "expires_in_seconds":expiry,"tokens_saved":True}
    finally:os.close(fd)

def main():
    try:
        root=ROOT.parent
        store=Store(root/"data/remura.sqlite")
        quota=QuotaManager(store,root/"config/quotas.json")
        print(json.dumps(rotate(ROOT,quota),sort_keys=True))
        return 0
    except Exception as e:
        # Only known internal ProbeError messages, otherwise type name.
        print("Refresh non completato:",str(e) if isinstance(e,ProbeError) else type(e).__name__,file=sys.stderr)
        return 1
if __name__=="__main__":raise SystemExit(main())
