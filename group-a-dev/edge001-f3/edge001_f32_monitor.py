"""REMURA F3.2: bounded, blind readiness monitor and immutable manifest publication.
No collector/PnL calls. Public GitHub manifest contains only F3 metadata, never quotes.
The timer's service account is the owner-controlled sentinelx user.
"""
import base64,email.utils,fcntl,hashlib,json,os,re,shutil,subprocess,tempfile,time
from pathlib import Path
from datetime import timedelta
from urllib.request import Request,urlopen
from urllib.error import HTTPError,URLError
from urllib.parse import quote,urlencode,urlparse
import edge001_f31_manifest as m
from edge001_f31_adapter import Snapshot,pins,filehash,HERE

ROOT=Path("/srv/remura2/private/edge001-f32")
REPO="mirkoworz/remura"
BRANCH="remura2/science-20261215"
GIT_PATH="group-a-dev/edge001-f3/manifests/EDGE-001-development-v1.json"
F31_PINS={"edge001_f31_manifest.py":"f7a05cdce5a21f549b6898cafe391dee63950c3a0d68484439fa36962706d9dc",
          "edge001_f31_adapter.py":"017efb5beae907ee96d0ea7d63279d0d1331b658a2e01d777bc152d9b0d4c254"}
MAX_FILE=131072
SKEW=120*m.SEC

class Pending(Exception):pass
class Conflict(Exception):pass
class Late(Exception):pass

def now_us():return time.time_ns()//1000
def is_git_sha(x):return isinstance(x,str) and re.fullmatch(r"[a-f0-9]{40}",x) is not None
def bytes_json(obj):return (m.canon(obj)+"\n").encode()
def git_blob(data):return hashlib.sha1(b"blob "+str(len(data)).encode()+b"\0"+data).hexdigest()
def sha_bytes(data):return hashlib.sha256(data).hexdigest()

def verified_pins():
    p=pins()
    for k,v in F31_PINS.items():
        if p.get(k)!=v:raise Conflict("F31 pin mismatch")
    return p

def read_bytes(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size>MAX_FILE:
        raise Conflict("invalid state path")
    data=path.read_bytes()
    if len(data)>MAX_FILE:raise Conflict("state file cap")
    return data

def read_json(path):
    data=read_bytes(path)
    try:obj=json.loads(data)
    except (ValueError,TypeError) as ex:raise Conflict("invalid state JSON") from ex
    if bytes_json(obj)!=data:raise Conflict("noncanonical state JSON")
    return obj

def sync_dir(p):
    fd=os.open(p,os.O_RDONLY|os.O_DIRECTORY)
    try:os.fsync(fd)
    finally:os.close(fd)

def atomic_json(path,obj,*,immutable=False):
    data=bytes_json(obj)
    if len(data)>MAX_FILE:raise Conflict("state file cap")
    fd,tmp=tempfile.mkstemp(prefix=".f32-",dir=path.parent)
    try:
        with os.fdopen(fd,"wb") as f:f.write(data);f.flush();os.fsync(f.fileno())
        if immutable:
            try:os.link(tmp,path)
            except FileExistsError:
                if read_bytes(path)!=data:raise Conflict("immutable file differs")
        else:os.replace(tmp,path)
        sync_dir(path.parent)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)

def deadline(p):return m.midnight(m.day(p["dates"][0]))
def timely(clock,limit):
    if clock()>=limit:raise Late("freeze deadline passed")

def validate_local(env,local,expected_pins,cohort):
    p=m.validate_dev(env,local["manifest_sha256"],expected_pins,cohort)
    if set(local)!={"manifest_sha256","file_sha256","local_written_us"} or local["file_sha256"]!=sha_bytes(bytes_json(env)):
        raise Conflict("local receipt mismatch")
    if type(local["local_written_us"]) is not int or not p["issued_us"]<=local["local_written_us"]<deadline(p):
        raise Conflict("local freeze timestamp invalid")
    return p

def validate_receipt(env,local,receipt,limit):
    required={"manifest_sha256","file_sha256","branch","path","commit_sha","blob_sha",
              "observed_us","server_date_us"}
    if set(receipt)!=required or receipt["manifest_sha256"]!=env["sha256"] or receipt["file_sha256"]!=local["file_sha256"]:
        raise Conflict("remote receipt identity")
    if receipt["branch"]!=BRANCH or receipt["path"]!=GIT_PATH or not is_git_sha(receipt["commit_sha"]) or receipt["blob_sha"]!=git_blob(bytes_json(env)):
        raise Conflict("remote commit/blob identity")
    a,b=receipt["observed_us"],receipt["server_date_us"]
    if type(a) is not int or type(b) is not int or not local["local_written_us"]<=a<limit or not b<limit:
        raise Late("remote publication not verified in time")
    if abs(a-b)>SKEW:raise Conflict("remote clock / date mismatch")

class GitPublisher:
    def __init__(self,root=ROOT,clock=now_us):
        self.root=Path(root);self.clock=clock
        self.key=self.root/"github-ed25519"
        self.hostfile=self.root/"github-known-hosts"
    def configured(self):
        return all(p.is_file() and not p.is_symlink() for p in (self.key,self.hostfile))
    def api(self,suffix,params):
        u="https://api.github.com/repos/"+REPO+suffix+"?"+urlencode(params)
        req=Request(u,headers={"Accept":"application/vnd.github+json","User-Agent":"REMURA-F32",
                              "Cache-Control":"no-cache","Pragma":"no-cache"})
        try:
            with urlopen(req,timeout=10) as r:
                if urlparse(r.geturl()).hostname!="api.github.com":raise Conflict("unexpected API host")
                observed=self.clock()
                d=email.utils.parsedate_to_datetime(r.headers["Date"])
                if d.tzinfo is None:raise Conflict("GitHub Date missing timezone")
                server=int(d.timestamp()*m.SEC)
                if abs(observed-server)>SKEW:raise Pending("remote clock not current")
                data=r.read(MAX_FILE+1)
                if len(data)>MAX_FILE:raise Conflict("GitHub response cap")
                return json.loads(data),observed,server
        except HTTPError as ex:
            if ex.code==404:return None,None,None
            raise Pending("GitHub HTTP unavailable") from None
        except (URLError,TimeoutError,OSError,ValueError,TypeError,KeyError) as ex:
            raise Pending("GitHub readback unavailable") from None
    def exact_blob(self,info,data):
        if not isinstance(info,dict) or info.get("path")!=GIT_PATH or info.get("type")!="file" or info.get("encoding")!="base64":
            raise Conflict("manifest path is not a regular GitHub file")
        try:raw=base64.b64decode("".join(info["content"].split()),validate=True)
        except (ValueError,TypeError,KeyError):raise Conflict("GitHub blob encoding") from None
        if raw!=data or info.get("size")!=len(data) or info.get("sha")!=git_blob(data):
            raise Conflict("existing GitHub manifest differs")
    def verify_remote(self,env,data,limit):
        timely(self.clock,limit)
        suffix="/contents/"+quote(GIT_PATH,safe="/")
        info,_,_=self.api(suffix,{"ref":BRANCH})
        if info is None:return None
        self.exact_blob(info,data)
        commits,_,_=self.api("/commits",{"sha":BRANCH,"path":GIT_PATH,"per_page":1})
        if not isinstance(commits,list) or not commits or not is_git_sha(commits[0].get("sha")):
            raise Pending("GitHub commit unavailable")
        commit=commits[0]["sha"]
        exact,observed,server=self.api(suffix,{"ref":commit})
        if exact is None:raise Pending("GitHub commit readback unavailable")
        self.exact_blob(exact,data)
        # Re-read branch after immutable commit verification; never rely on client git timestamps.
        current,observed,server=self.api(suffix,{"ref":BRANCH})
        if current is None:raise Pending("GitHub branch readback unavailable")
        self.exact_blob(current,data)
        timely(self.clock,limit)
        if observed>=limit or server>=limit:raise Late("GitHub readback after deadline")
        return dict(manifest_sha256=env["sha256"],file_sha256=sha_bytes(data),branch=BRANCH,
                    path=GIT_PATH,commit_sha=commit,blob_sha=git_blob(data),
                    observed_us=observed,server_date_us=server)
    def _git(self,args,cwd=None,limit=None):
        if limit is not None:timely(self.clock,limit)
        env=dict(os.environ,GIT_TERMINAL_PROMPT="0",GIT_ASKPASS="/bin/false",
                 GIT_SSH_COMMAND=("ssh -F /dev/null -i "+str(self.key)+
                   " -o IdentitiesOnly=yes -o IdentityAgent=none -o BatchMode=yes"
                   " -o StrictHostKeyChecking=yes -o UserKnownHostsFile="+str(self.hostfile)+
                   " -o GlobalKnownHostsFile=/dev/null -o HostKeyAlgorithms=ssh-ed25519 -o ConnectTimeout=10"))
        budget=45 if limit is None else min(45,max(1,(limit-self.clock())//m.SEC))
        try:r=subprocess.run(["git",*args],cwd=cwd,env=env,capture_output=True,timeout=budget)
        except (OSError,subprocess.TimeoutExpired):raise Pending("git transport unavailable") from None
        if r.returncode:raise Pending("git operation failed")
        return r.stdout
    def publish(self,env,limit):
        data=bytes_json(env)
        existing=self.verify_remote(env,data,limit)
        if existing:return existing
        if not self.configured():raise Pending("repository write identity not configured")
        if self.key.stat().st_mode&0o077:raise Conflict("unsafe key mode")
        if limit-self.clock()<30*m.SEC:raise Pending("insufficient time for safe git transaction")
        if shutil.disk_usage(self.root).free<5*1024**3:raise Pending("disk reserve")
        with tempfile.TemporaryDirectory(prefix="git-f32-",dir=self.root) as tmp:
            repo=Path(tmp)/"repo"
            self._git(["clone","--depth=1","--single-branch","--branch",BRANCH,"--no-tags",
                       "https://github.com/"+REPO+".git",str(repo)],limit=limit)
            path=repo/GIT_PATH
            if path.exists() or path.is_symlink():
                # Concurrent publication; never overwrite. Resolve through exact remote readback.
                found=self.verify_remote(env,data,limit)
                if found is None:raise Pending("branch race")
                return found
            if not path.resolve().is_relative_to(repo.resolve()):raise Conflict("manifest path escapes checkout")
            path.parent.mkdir(parents=True,exist_ok=True)
            if not path.resolve().is_relative_to(repo.resolve()):raise Conflict("manifest path escapes checkout")
            with path.open("xb") as f:f.write(data)
            self._git(["add","--",GIT_PATH],repo,limit)
            staged=self._git(["rev-parse",":"+GIT_PATH],repo,limit).decode().strip()
            if staged!=git_blob(data):raise Conflict("staged Git blob differs")
            self._git(["-c","user.name=REMURA Science","-c","user.email=remura-science@local.invalid",
                       "commit","-m","EDGE-001: preregister development calendar (blind freeze)"],repo,limit)
            self._git(["push","git@github.com:"+REPO+".git","HEAD:refs/heads/"+BRANCH],repo,limit)
        found=self.verify_remote(env,data,limit)
        if found is None:raise Pending("push not yet externally verified")
        return found

class Monitor:
    def __init__(self,root=ROOT,*,clock=now_us,snapshot=Snapshot,publisher=None,expected_pins=None,cohort=m.COHORT):
        self.root=Path(root);self.clock=clock;self.snapshot=snapshot;self.cohort=cohort
        self.expected_pins=expected_pins if expected_pins is not None else verified_pins()
        self.publisher=publisher or GitPublisher(self.root,clock)
        self.root.mkdir(mode=0o700,exist_ok=True)
        if self.root.is_symlink() or self.root.stat().st_mode&0o077:raise Conflict("unsafe private monitor directory")
        self.state=self.root/"state.json";self.manifest=self.root/"development-manifest.json"
        self.local=self.root/"local-receipt.json";self.remote=self.root/"github-receipt.json";self.hold=self.root/"hold.json"
    def report(self,status,**info):
        report=dict(version="EDGE-001-F3.2-v1",status=status,checked_us=self.clock(),cohort=self.cohort,
                    selected_quote_payload_read=False,real_returns_calculated=False,**info)
        atomic_json(self.state,report);return report
    def terminal(self,status,detail):
        obj=dict(status=status,reason=detail,recorded_us=self.clock())
        if not self.hold.exists():atomic_json(self.hold,obj,immutable=True)
        else:obj=read_json(self.hold)
        return self.report(obj["status"],reason=obj["reason"])
    def _run(self):
        if self.hold.exists():
            h=read_json(self.hold);return self.report(h["status"],reason=h["reason"])
        if self.state.exists() and self.clock()<read_json(self.state)["checked_us"]:
            return self.terminal("HOLD_CLOCK","local monitor clock regression")
        try:
            with self.snapshot(blind=True,cohort=self.cohort) as snap:
                ready_result=None
                def readiness():
                    nonlocal ready_result
                    if ready_result is None:ready_result=snap.first_readiness()
                    return ready_result
                if snap.pin!=self.expected_pins:raise Conflict("source pins changed")
                if not self.manifest.exists():
                    if self.local.exists() or self.remote.exists():raise Conflict("receipt without manifest")
                    r=readiness()
                    if r["status"]=="HOLD_WARMUP":return self.terminal("HOLD_WARMUP","readiness deadline")
                    if r["status"]!="READY":
                        return self.report("WARMUP",readiness=r,write_identity_configured=self.publisher.configured())
                    first=r["first"]
                    # Never create a new development start after the first calendar deadline.
                    start=m.calendar(m.day(first["day"])+timedelta(days=1),20)[0]
                    timely(self.clock,m.midnight(m.day(start)))
                    e=m.seal(m.dev_payload(first,snap.asof,snap.pin,self.cohort))
                    atomic_json(self.manifest,e,immutable=True)
                    timely(self.clock,deadline(e["payload"]))
                else:e=read_json(self.manifest)
                # The locally sealed envelope is not yet a registered Git freeze.
                p=m.validate_dev(e,e["sha256"],snap.pin,self.cohort)
                limit=deadline(p)
                if not self.local.exists():
                    if self.remote.exists():raise Conflict("remote receipt without local receipt")
                    timely(self.clock,limit)
                    # Recovery after a crash may attest the local manifest only before deadline.
                    if readiness()["first"]!=p["readiness"]:raise Conflict("readiness changed")
                    lr=dict(manifest_sha256=e["sha256"],file_sha256=sha_bytes(bytes_json(e)),local_written_us=self.clock())
                    timely(self.clock,limit);atomic_json(self.local,lr,immutable=True)
                lr=read_json(self.local);p=validate_local(e,lr,snap.pin,self.cohort)
                if self.remote.exists():
                    gr=read_json(self.remote);validate_receipt(e,lr,gr,limit)
                    # Blind progress only, no analysis or grouping on realized outcomes.
                    progress=snap.progress(e,e["sha256"])
                    summary={k:v for k,v in progress.items() if k!="days"}
                    status="DEVELOPMENT_MATURE" if progress["mature_days"]==20 else "FROZEN"
                    return self.report(status,manifest_sha256=e["sha256"],git_commit=gr["commit_sha"],
                                       development_start=p["dates"][0],development_end=p["dates"][-1],progress=summary)
                timely(self.clock,limit)
                # Validate same first readiness on recovery, not a new later readiness.
                if readiness()["first"]!=p["readiness"]:raise Conflict("first readiness mismatch")
            # Close read transaction before network use.
            receipt=self.publisher.publish(e,limit)
            validate_receipt(e,lr,receipt,limit)
            atomic_json(self.remote,receipt,immutable=True)
            return self.report("FROZEN",manifest_sha256=e["sha256"],git_commit=receipt["commit_sha"],
                               development_start=p["dates"][0],development_end=p["dates"][-1])
        except Late:
            return self.terminal("HOLD_FREEZE_LATE","deadline crossed without verified timely registration")
        except Pending:
            if self.manifest.exists():
                e=read_json(self.manifest)
                if self.clock()>=deadline(e["payload"]):
                    return self.terminal("HOLD_FREEZE_LATE","deadline crossed while Git pending")
                return self.report("READY_LOCAL_PENDING_GIT",manifest_sha256=e["sha256"],
                                   deadline_us=deadline(e["payload"]),write_identity_configured=self.publisher.configured())
            return self.report("RETRY_TRANSIENT",reason="temporary publisher failure")
        except (Conflict,ValueError,KeyError,TypeError,AttributeError) as ex:
            # Do not publish exception messages or market data.
            return self.terminal("HOLD_INTEGRITY",type(ex).__name__)
        except (OSError,__import__("sqlite3").OperationalError):
            if self.manifest.exists():
                e=read_json(self.manifest)
                if self.clock()>=deadline(e["payload"]):return self.terminal("HOLD_FREEZE_LATE","temporary error at deadline")
            return self.report("RETRY_TRANSIENT",reason="temporarily unavailable")
    def run(self):
        path=self.root/"monitor.lock"
        fd=os.open(path,os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
        try:
            try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:return dict(status="ALREADY_RUNNING",real_returns_calculated=False)
            return self._run()
        finally:os.close(fd)

if __name__=="__main__":
    os.umask(0o077)
    try:print(m.canon(Monitor().run()))
    except (OSError,ValueError,Conflict,KeyError,TypeError) as ex:
        print(m.canon(dict(status="HOLD_MONITOR_ERROR",error_type=type(ex).__name__,real_returns_calculated=False)))
        raise SystemExit(2)
