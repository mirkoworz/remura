"""Local cTrader credential enrollment. No secret output, no trading, no refresh yet."""
import argparse
import getpass
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
from collectors.ctrader_probe import discover, ProbeError

ROOT=Path("/srv/remura2/private")
FIELDS=("client_id","client_secret","access_token","refresh_token")

def validate(values):
    if set(values)!=set(FIELDS):
        raise ValueError("invalid credential fields")
    if not all(isinstance(v,str) and 0<len(v)<=4096 and not any(c.isspace() for c in v) for v in values.values()):
        raise ValueError("missing or malformed credential")

def save_private(directory,values,replace=False):
    validate(values)
    directory=Path(directory)
    directory.mkdir(mode=0o700,exist_ok=True)
    st=directory.lstat()
    if not stat.S_ISDIR(st.st_mode) or st.st_uid!=os.geteuid() or stat.S_IMODE(st.st_mode)!=0o700:
        raise PermissionError("private directory must be owned by the service user, mode 0700")
    dest=directory/"ctrader.json"
    if dest.exists() or dest.is_symlink():
        old=dest.lstat()
        if not stat.S_ISREG(old.st_mode) or old.st_uid!=os.geteuid() or stat.S_IMODE(old.st_mode)!=0o600:
            raise PermissionError("unsafe existing credentials file")
        if not replace:
            raise FileExistsError("use --replace for deliberate credential rotation")
    fd,name=tempfile.mkstemp(prefix=".ctrader-",dir=directory)
    try:
        with os.fdopen(fd,"w",encoding="utf-8") as f:
            os.fchmod(f.fileno(),0o600)
            json.dump({"version":1,**values},f,separators=(",",":"))
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        if replace:
            os.replace(name,dest)
        else:
            os.link(name,dest)
            os.unlink(name)
        dfd=os.open(directory,os.O_DIRECTORY|os.O_RDONLY)
        try:os.fsync(dfd)
        finally:os.close(dfd)
    finally:
        if os.path.exists(name):os.unlink(name)

def enroll(values,directory=ROOT,replace=False,probe=discover):
    validate(values)
    result=probe("live",values["client_id"],values["client_secret"],values["access_token"])
    if result.get("scope")!="accounts":
        raise ProbeError("view_scope_not_confirmed")
    matches=[a for a in result.get("accounts",[]) if a.get("broker")=="FP Trading" and a.get("environment")=="live"]
    if len(matches)!=1:
        raise ProbeError("fp_live_account_missing_or_ambiguous")
    save_private(directory,values,replace=replace)

def main():
    parser=argparse.ArgumentParser(description="Save cTrader credentials locally, with native Linux permissions")
    parser.add_argument("--replace",action="store_true",help="Replace an existing local credential file")
    a=parser.parse_args()
    if not sys.stdin.isatty() or not sys.stderr.isatty():
        print("Use your interactive SSH terminal.",file=sys.stderr);return 2
    try:
        labels=("Client ID","Client Secret aggiornato","Access Token (Account info)","Refresh Token")
        values={k:getpass.getpass(label+": ").strip() for k,label in zip(FIELDS,labels)}
        enroll(values,replace=a.replace)
        print("Configurazione privata salvata: FP Trading LIVE, scope accounts.")
        print("Permessi file 0600; refresh token salvato ma rinnovo non ancora collaudato.")
        return 0
    except ProbeError as e:
        print("Configurazione non completata:",str(e),file=sys.stderr);return 1
    except (OSError,ValueError,TypeError,KeyError,RuntimeError) as e:
        print("Configurazione non completata:",type(e).__name__,file=sys.stderr);return 1
if __name__=="__main__":raise SystemExit(main())
