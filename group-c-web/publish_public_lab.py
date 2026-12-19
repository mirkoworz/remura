"""Native publisher for the existing REMURA LAB static Worker.
No secrets in arguments or logs. Default: read-only plan; --apply requires
a dedicated LAB token file. No timer activated by this module.
"""
import argparse, base64, hashlib, json, os, re, secrets, stat, subprocess, sys
from pathlib import Path
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.error import HTTPError, URLError
ROOT=Path(__file__).resolve().parent
ACCOUNT="b29b2b9bf706854c75161e9a8df143da"
WORKER="remura2-group-c-preview"
SITE="https://remura2-group-c-preview.remura-lab.workers.dev/"
API="https://api.cloudflare.com/client/v4"
BASE=f"/accounts/{ACCOUNT}/workers/scripts/{WORKER}"
TOKEN=ROOT.parent/"private"/"group-c-lab-publisher.token"
NAMES=("index.html","tokens.css","style.css","logo.svg","shell.js","dashboard.js","app.js","fx.js","cot-public.json","fx-public.json","manifest.webmanifest","sw.js","app-icon.svg","icon-180.png","icon-192.png","icon-512.png")
DATA={"cot-public.json","fx-public.json"}
TYPES={".html":"text/html",".css":"text/css",".svg":"image/svg+xml",".js":"application/javascript",".json":"application/json",".webmanifest":"application/manifest+json",".png":"image/png"}
MAX=6_000_000
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kw): return None
OPENER=build_opener(NoRedirect())
def need(ok,msg):
    if not ok: raise ValueError(msg)
def get_bytes(url,method="GET",body=None,headers=None):
    req=Request(url,data=body,headers=headers or {},method=method)
    try:
        with OPENER.open(req,timeout=25) as r:
            b=r.read(MAX+1)
            need(len(b)<=MAX,"response too large")
            return b
    except HTTPError as e: raise RuntimeError(f"HTTP {e.code}") from None
    except URLError: raise RuntimeError("network unavailable") from None
def api(path,token,method="GET",body=None,ctype="application/json"):
    if isinstance(body,dict):body=json.dumps(body,separators=(",",":")).encode()
    obj=json.loads(get_bytes(API+path,method,body,{"Authorization":"Bearer "+token,"Content-Type":ctype}))
    need(obj.get("success") is True,"Cloudflare rejected request")
    return obj["result"]
def read_assets():
    result={}
    for n in NAMES:
        p=ROOT/n
        need(p.is_file() and not p.is_symlink(),"asset missing or symlink")
        b=p.read_bytes();need(0<len(b)<=MAX,"asset size")
        result[n]=b
    return result
def digest(b):return hashlib.sha256(b).hexdigest()
def manifest(assets):
    need(set(assets)==set(NAMES),"asset allowlist")
    return {"/"+n:{"hash":digest(b)[:32],"size":len(b)} for n,b in assets.items()}
def multipart(parts):
    boundary="remura"+secrets.token_hex(18);out=[]
    for name,filename,mime,b in parts:
        disp=f'Content-Disposition: form-data; name="{name}"'
        if filename is not None:disp+=f'; filename="{filename}"'
        out.extend([("--"+boundary+"\r\n"+disp+"\r\nContent-Type: "+mime+"\r\n\r\n").encode(),b,b"\r\n"])
    out.append(("--"+boundary+"--\r\n").encode())
    return b"".join(out),"multipart/form-data; boundary="+boundary
def remote_assets():
    nonce=secrets.token_hex(6);result={}
    for n in NAMES:
        p=subprocess.run(["curl","-fsS","--max-time","20","--max-filesize",str(MAX),"-H","Cache-Control: no-cache",SITE+("" if n=="index.html" else n)+"?sync_check="+nonce],capture_output=True,timeout=25)
        need(p.returncode==0 and 0<len(p.stdout)<=MAX,"public GET failed")
        result[n]=p.stdout
    return result
def plan(local,remote):
    need(set(local)==set(remote)==set(NAMES),"asset sets differ")
    changed=[n for n in NAMES if local[n]!=remote[n]]
    need(set(changed)<=DATA,"public code differs; use manual C release")
    for n in changed:
        a=json.loads(local[n]);b=json.loads(remote[n]);from prepare_public_fx import stamp
        need(a.get('schema')==b.get('schema'),'schema changed')
        need(stamp(a['generated_at'])>=stamp(b['generated_at']),'public data regression')
        if n=='cot-public.json':need(stamp(a['status']['generated_at'])>=stamp(b['status']['generated_at']),'public status regression')
    return changed
def active(token):
    ds=api(BASE+"/deployments",token)["deployments"];need(ds,"no deployment")
    v=ds[0]["versions"];need(len(v)==1 and v[0]["percentage"]==100,"non-single deployment")
    return v[0]["version_id"]
def token_read():
    need(TOKEN.is_file() and not TOKEN.is_symlink(),"LAB token not configured")
    need(stat.S_IMODE(TOKEN.stat().st_mode)==0o600,"token permissions must be 0600")
    t=TOKEN.read_text().strip();need(re.fullmatch(r"[A-Za-z0-9._-]{20,200}",t),"LAB token not configured")
    return t
def publish(assets,token,previous):
    man=manifest(assets);byhash={man["/"+n]["hash"]:(n,b) for n,b in assets.items()}
    session=api(BASE+"/assets-upload-session",token,"POST",{"manifest":man})
    jwt=session["jwt"]
    seen=set()
    for bucket in session.get("buckets",[]):
        need(isinstance(bucket,list) and bucket,"bad upload bucket")
        parts=[]
        for key in bucket:
            need(key in byhash and key not in seen,"unexpected asset hash");seen.add(key)
            n,b=byhash[key];parts.append((key,key,TYPES[Path(n).suffix],base64.b64encode(b)))
        body,ct=multipart(parts)
        r=api(f"/accounts/{ACCOUNT}/workers/assets/upload?base64=true",jwt,"POST",body,ct)
        if r and r.get("jwt"):jwt=r["jwt"]
    need(active(token)==previous,"deployment changed during preparation")
    meta={"assets":{"jwt":jwt,"config":{"html_handling":"auto-trailing-slash","not_found_handling":"none"}},"compatibility_date":"2026-12-15"}
    body,ct=multipart([("metadata",None,"application/json",json.dumps(meta).encode())])
    api(BASE,token,"PUT",body,ct)
    # No blind retry or auto-rollback on ambiguous result: report and reconcile.
    current=active(token)
    need(current!=previous,"deployment not confirmed")
    verified=remote_assets()
    need(all(verified[n]==b for n,b in assets.items()),"verification failed")
    return current
def main():
    parser=argparse.ArgumentParser();parser.add_argument("--apply",action="store_true");args=parser.parse_args()
    # Read-only dry run does not mutate snapshots; apply prepares them first.
    p=subprocess.run([sys.executable,str(ROOT/"prepare_public_sync.py")]+(["--apply"] if args.apply else []),capture_output=True,text=True,timeout=60)
    need(p.returncode==0,"snapshot preparation failed")
    prepared=json.loads(p.stdout)
    local=read_assets();remote=remote_assets();changed=plan(local,remote)
    if not args.apply:
        print(json.dumps({"mode":"plan","local_pending":prepared["changed"],"remote_diff":changed,"token_configured":TOKEN.is_file() and TOKEN.stat().st_size>0}));return
    if not changed:print(json.dumps({"status":"unchanged"}));return
    token=token_read();previous=active(token)
    # Verify again to avoid overwriting a concurrent manual C release.
    need(plan(local,remote_assets())==changed,"remote changed")
    current=publish(local,token,previous)
    print(json.dumps({"status":"published","version":current,"previous":previous,"changed":changed}))
if __name__=="__main__":
    try:
        import fcntl
        with (ROOT/'.lab-publish.lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            main()
    except Exception as e:
        # Fixed category only; no token, provider body or exception payload in logs.
        print(json.dumps({"status":"review","error_type":type(e).__name__}),file=sys.stderr);raise SystemExit(1)
