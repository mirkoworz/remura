"""R2-NEW.051: Myfxbook Community Outlook snapshot collector, one-shot.
No trading account access, no orders, no scraping, no automatic login or retry.
"""
import argparse,contextlib,decimal,getpass,hashlib,json,os,re,shutil,sqlite3,stat,time,uuid,zlib
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request,build_opener,HTTPRedirectHandler,ProxyHandler
from urllib.error import HTTPError

VERSION="R2-NEW.069"
BASE="https://www.myfxbook.com/api/"
CAP=72
DAY=86400
INTERVAL=1200
LOGIN_INTERVAL=120
SESSION_MAX=8192
MAX_BYTES=512*1024
DB_CAP=256*1024**2
FLOOR=12*1024**3
FIELDS=("shortPercentage","longPercentage","shortVolume","longVolume","longPositions","shortPositions","totalPositions","avgShortPrice","avgLongPrice")
PERCENT=set(FIELDS[:2])
COUNTS=set(FIELDS[4:7])
class Reject(ValueError):pass
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*a,**kw):return None
def reject_constant(_):raise Reject("nonfinite")
def unique(pairs):
    out={}
    for k,v in pairs:
        if k in out:raise Reject("duplicate key")
        out[k]=v
    return out
def decode(raw):
    if not isinstance(raw,bytes) or not 1<=len(raw)<=MAX_BYTES:raise Reject("response size")
    return json.loads(raw,parse_float=decimal.Decimal,parse_constant=reject_constant,object_pairs_hook=unique)
def numeric(value,field):
    if value is None:return None
    if type(value) not in (int,decimal.Decimal,str):raise Reject("numeric type")
    if len(str(value))>64:raise Reject("numeric length")
    try:n=decimal.Decimal(value)
    except decimal.InvalidOperation:raise Reject("numeric value") from None
    if not n.is_finite() or n<0 or n>decimal.Decimal("1e15") or not -16<=n.as_tuple().exponent<=16:raise Reject("numeric range")
    if field in PERCENT and n>100:raise Reject("percentage")
    if field in COUNTS and n!=n.to_integral_value():raise Reject("position count")
    return format(n,"f")
def normalize(raw):
    x=decode(raw)
    if not isinstance(x,dict) or x.get("error") is not False:raise Reject("provider_error")
    if set(x)-{"error","message","symbols","general"}:raise Reject("unexpected response fields")
    rows=x.get("symbols")
    if not isinstance(rows,list) or not 1<=len(rows)<=1000:raise Reject("symbol count")
    result={}
    for r in rows:
        if not isinstance(r,dict):raise Reject("symbol row")
        name=r.get("name")
        if not isinstance(name,str) or not re.fullmatch(r"[A-Za-z0-9._:/-]{1,48}",name) or name in result:raise Reject("symbol identity")
        values={k:numeric(r.get(k),k) for k in FIELDS}
        a,b=(values[k] for k in FIELDS[:2])
        flags=[]
        if any(v is None for v in values.values()):flags.append("missing_fields")
        if a is not None and b is not None and abs(decimal.Decimal(a)+decimal.Decimal(b)-100)>1:flags.append("percentage_sum_review")
        counts=[values[k] for k in FIELDS[4:7]]
        if all(v is not None for v in counts) and decimal.Decimal(counts[0])+decimal.Decimal(counts[1])!=decimal.Decimal(counts[2]):flags.append("position_total_review")
        result[name]={"values":values,"quality_flags":flags}
    return result
SCHEMA="""CREATE TABLE IF NOT EXISTS attempts(id TEXT PRIMARY KEY,started_s INTEGER NOT NULL,state TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS attempts_time ON attempts(started_s);
CREATE TABLE IF NOT EXISTS snapshots(id TEXT PRIMARY KEY REFERENCES attempts(id),received_us INTEGER NOT NULL,sha256 TEXT NOT NULL,raw_bytes INTEGER NOT NULL,compressed BLOB NOT NULL,symbol_count INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS sentiment(snapshot_id TEXT NOT NULL REFERENCES snapshots(id),symbol TEXT NOT NULL,payload TEXT NOT NULL,PRIMARY KEY(snapshot_id,symbol));"""
@contextlib.contextmanager
def connect(db):
    c=sqlite3.connect(db,timeout=5)
    try:
        c.execute("PRAGMA foreign_keys=ON");c.execute("PRAGMA busy_timeout=5000")
        yield c;c.commit()
    except BaseException:c.rollback();raise
    finally:c.close()
def setup(db):
    with connect(db) as c:
        c.execute("PRAGMA journal_mode=WAL");c.executescript(SCHEMA)
def reserve(db,now,ident,*,login=False):
    with connect(db) as c:
        c.execute("BEGIN IMMEDIATE")
        last=c.execute("SELECT max(started_s) FROM attempts").fetchone()[0]
        used=c.execute("SELECT count(*) FROM attempts WHERE started_s>?",(now-DAY,)).fetchone()[0]
        if last is not None and (now<last or now-last<(LOGIN_INTERVAL if login else INTERVAL)):return False
        if used>=CAP or c.execute("SELECT 1 FROM attempts WHERE state='http_429' AND started_s>? LIMIT 1",(now-DAY,)).fetchone():return False
        c.execute("INSERT INTO attempts VALUES (?,?,'reserved')",(ident,now))
        return True
def mark(db,ident,state):
    with connect(db) as c:c.execute("UPDATE attempts SET state=? WHERE id=? AND state='reserved'",(state,ident))
def transport(method,params,opener=None):
    if method not in ("login","get-community-outlook"):raise Reject("method")
    req=Request(BASE+method+".json?"+urlencode(params),headers={"Accept":"application/json","User-Agent":"REMURA-Myfxbook/2.0 private research"})
    op=opener or build_opener(ProxyHandler({}),NoRedirect()).open
    try:
        with op(req,timeout=20) as res:
            if res.status!=200:raise Reject("http_status")
            raw=res.read(MAX_BYTES+1)
    except HTTPError as e:raise Reject("http_429" if e.code==429 else "http_error") from None
    except Exception:raise Reject("transport_error") from None
    if len(raw)>MAX_BYTES:raise Reject("response size")
    return raw
def collect(db,session,*,fetch=transport,clock=time.time_ns):
    now=clock()//10**9;ident=uuid.uuid4().hex
    setup(db)
    if not reserve(db,now,ident):return {"status":"quota_or_interval"}
    try:
        raw=fetch("get-community-outlook",{"session":session});rows=normalize(raw);received=clock()//1000
        if received<now*10**6:raise Reject("clock")
        digest=hashlib.sha256(raw).hexdigest()
        with connect(db) as c:
            c.execute("BEGIN IMMEDIATE")
            c.execute("INSERT INTO snapshots VALUES (?,?,?,?,?,?)",(ident,received,digest,len(raw),zlib.compress(raw),len(rows)))
            c.executemany("INSERT INTO sentiment VALUES (?,?,?)",[(ident,k,json.dumps(v,allow_nan=False,sort_keys=True)) for k,v in rows.items()])
            c.execute("UPDATE attempts SET state='ok' WHERE id=?",(ident,))
        return {"status":"ok","symbols":len(rows),"received_us":received,"sha256":digest,"raw_bytes":len(raw)}
    except Exception as e:
        state=str(e) if isinstance(e,Reject) and str(e) in ("http_429","http_error","provider_error","transport_error") else "validation_or_storage_error"
        mark(db,ident,state);return {"status":state}
def private_dir(root):
    p=Path(root)/"private";s=p.lstat()
    if not stat.S_ISDIR(s.st_mode) or s.st_uid!=os.geteuid() or stat.S_IMODE(s.st_mode)!=0o700:raise Reject("private directory")
    return p
def session_value(s):
    # Provider session IDs are opaque; urlencode handles reserved URL characters.
    # Do not strip, decode or transform the token, and never print it.
    if not isinstance(s,str):raise Reject("login_session_type")
    if not 1<=len(s)<=SESSION_MAX:raise Reject("login_session_length")
    if any(not 33<=ord(ch)<=126 for ch in s):raise Reject("login_session_characters")
    return s
LOGIN_STATES={"http_429","http_error","transport_error","login_credentials","login_web_verification","login_required_fields","login_provider_rejected","login_response_format","login_session_format","login_session_type","login_session_length","login_session_characters","quota_or_interval"}
def login_response(raw):
    try:x=decode(raw)
    except (ValueError,TypeError,UnicodeError):raise Reject("login_response_format") from None
    if not isinstance(x,dict) or type(x.get("error")) is not bool:raise Reject("login_response_format")
    if x["error"]:
        msg=x.get("message")
        msg=msg.casefold() if isinstance(msg,str) else ""
        if any(t in msg for t in ("physically","browser","captcha","verify","verification","two-factor","2fa","log in to","login to your account","login through")):state="login_web_verification"
        elif any(t in msg for t in ("wrong email","wrong password","invalid email","invalid password","incorrect email","incorrect password","credentials","email/password")):state="login_credentials"
        elif any(t in msg for t in ("required","missing")):state="login_required_fields"
        else:state="login_provider_rejected"
        raise Reject(state)
    return session_value(x.get("session"))
def enroll(p):
    if not os.isatty(0):raise Reject("local interactive terminal required")
    db=p/"myfxbook-sentiment.sqlite";guard(p,db)
    current=status(p)
    if current["login_retry_after_seconds"] or current["attempts_24h"]>=CAP:raise Reject("quota_or_interval")
    email=getpass.getpass("Myfxbook email: ").strip();password=getpass.getpass("Myfxbook password: ")
    if not email or not password:raise Reject("login_required_fields")
    setup(db)
    ident=uuid.uuid4().hex;at=int(time.time())
    if not reserve(db,at,ident,login=True):raise Reject("quota_or_interval")
    try:
        session=login_response(transport("login",{"email":email,"password":password}))
        mark(db,ident,"login_ok")
    except Exception as e:
        mark(db,ident,str(e) if isinstance(e,Reject) and str(e) in LOGIN_STATES else "login_failed")
        raise
    finally:
        del email,password
    import tempfile
    fd,tmp=tempfile.mkstemp(prefix=".myfxbook-",dir=p)
    try:
        with os.fdopen(fd,"w") as f:json.dump({"session":session,"created_s":int(time.time())},f);f.flush();os.fsync(f.fileno())
        os.replace(tmp,p/"myfxbook-session.json")
    finally:
        if os.path.exists(tmp):os.unlink(tmp)
def load(p):
    fd=os.open(p/"myfxbook-session.json",os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd) as f:
        s=os.fstat(f.fileno())
        if not stat.S_ISREG(s.st_mode) or s.st_uid!=os.geteuid() or stat.S_IMODE(s.st_mode)!=0o600 or s.st_size>2*SESSION_MAX+1024:raise Reject("session file")
        x=json.load(f)
    if not 0<=time.time()-x["created_s"]<28*DAY:raise Reject("session renewal")
    return session_value(x["session"])
def guard(p,db):
    if db.exists():
        s=db.lstat()
        if not stat.S_ISREG(s.st_mode) or s.st_uid!=os.geteuid() or stat.S_IMODE(s.st_mode)!=0o600:raise Reject("archive permissions")
    if shutil.disk_usage(p).free<FLOOR or sum(f.stat().st_size for f in (db,Path(str(db)+"-wal"),Path(str(db)+"-shm")) if f.exists())>=DB_CAP:raise Reject("storage review")
def status(p,now=None):
    now=int(time.time()) if now is None else now
    db=p/"myfxbook-sentiment.sqlite"
    session="absent"
    if (p/"myfxbook-session.json").exists():
        try:load(p);session="configured"
        except Exception:session="renewal_or_invalid"
    result={"version":VERSION,"session":session,"rolling_cap":CAP,"minimum_interval_seconds":INTERVAL,"attempts_24h":0,"snapshot_count":0,"symbol_rows":0,"retry_after_seconds":0,"login_retry_after_seconds":0,"login_interval_seconds":LOGIN_INTERVAL}
    if db.exists():
        guard(p,db)
        with sqlite3.connect(db.resolve().as_uri()+"?mode=ro",uri=True) as c:
            result["attempts_24h"]=c.execute("SELECT count(*) FROM attempts WHERE started_s>?",(now-DAY,)).fetchone()[0]
            last=c.execute("SELECT max(started_s) FROM attempts").fetchone()[0]
            cooldown=c.execute("SELECT max(started_s) FROM attempts WHERE state='http_429' AND started_s>?",(now-DAY,)).fetchone()[0]
            result["retry_after_seconds"]=max(0,last+INTERVAL-now if last is not None else 0,cooldown+DAY-now if cooldown is not None else 0)
            result["login_retry_after_seconds"]=max(0,last+LOGIN_INTERVAL-now if last is not None else 0,cooldown+DAY-now if cooldown is not None else 0)
            result["snapshot_count"]=c.execute("SELECT count(*) FROM snapshots").fetchone()[0]
            result["symbol_rows"]=c.execute("SELECT count(*) FROM sentiment").fetchone()[0]
    return result
def probe(db,session,*,fetch=transport,clock=time.time_ns):
    """Test official response without persisting the returned market values."""
    ident=uuid.uuid4().hex;now=clock()//10**9
    setup(db)
    if not reserve(db,now,ident):return {"status":"quota_or_interval","network_requests":0}
    try:
        raw=fetch("get-community-outlook",{"session":session})
        rows=normalize(raw)
        mark(db,ident,"probe_ok")
        return {"status":"ok","symbols":len(rows),"symbols_with_quality_flags":sum(bool(v["quality_flags"]) for v in rows.values()),"network_requests":1,"market_data_archived":False}
    except Exception as e:
        state=str(e) if isinstance(e,Reject) and str(e) in ("http_429","http_error","provider_error","transport_error") else "validation_or_storage_error"
        mark(db,ident,state)
        return {"status":state,"network_requests":1,"market_data_archived":False}
def main():
    a=argparse.ArgumentParser();a.add_argument("--root",type=Path,required=True);a.add_argument("action",choices=("enroll","collect","status","probe"));x=a.parse_args()
    os.umask(0o077)
    try:
        p=private_dir(x.root)
        if x.action=="enroll":
            enroll(p);print("Myfxbook session saved locally");return 0
        if x.action=="status":print(json.dumps(status(p),sort_keys=True));return 0
        db=p/"myfxbook-sentiment.sqlite";guard(p,db)
        r=(probe if x.action=="probe" else collect)(db,load(p));print(json.dumps(r));return 0 if r["status"]=="ok" else 1
    except Exception as e:
        reason=str(e) if isinstance(e,Reject) and str(e) in LOGIN_STATES else "local_setup_or_request_failed"
        print(json.dumps({"status":reason,"automatic_retry":False}));return 1
if __name__=="__main__":raise SystemExit(main())