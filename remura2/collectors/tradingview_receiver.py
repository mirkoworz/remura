"""R2-NEW.029: private archival receiver, loopback only; no trading or analysis."""
import argparse,hashlib,hmac,json,os,re,secrets,shutil,socket,sqlite3,stat,time
from pathlib import Path
from contextlib import closing
from datetime import datetime
from http.server import BaseHTTPRequestHandler,HTTPServer
VERSION="R2-NEW.029"
SCHEMA="remura-tv-2"
NATIVE_MAX_BODY=16384
MAX_BODY=144000
LEGACY_CHAR_LIMIT=36000
SCIENCE="remura.tv.flow.science.v2"
SCIENCE_ERROR=SCIENCE+".error"
SCIENCE_KEYS={"schema","snapshot","configuration","cvd","clock","chart","delta_qa","level_state","cvd_quality","vwap_configuration","vwap_day","vwap_week","m1","footprint_bounds","footprint_detail"}
CAP=256*1024**2
FLOOR=12*1024**3
ID=re.compile(r"[A-Za-z0-9._:-]{1,128}")
SQL="""CREATE TABLE IF NOT EXISTS alerts(
 event_id TEXT PRIMARY KEY, received_us INTEGER NOT NULL, emitted_at TEXT NOT NULL,
 alert_id TEXT NOT NULL, sha256 TEXT NOT NULL, body BLOB NOT NULL,
 synthetic INTEGER NOT NULL CHECK(synthetic IN (0,1)));
CREATE TABLE IF NOT EXISTS science_archive(
 sha256 TEXT PRIMARY KEY, received_us INTEGER NOT NULL, schema_name TEXT NOT NULL,
 symbol TEXT NOT NULL, bar_close_ms INTEGER NOT NULL, sent_clock_ms INTEGER,
 body BLOB NOT NULL, synthetic INTEGER NOT NULL CHECK(synthetic IN (0,1)));"""
class Reject(Exception):
    def __init__(self,status,reason):self.status=status;self.reason=reason
def pairs(items):
    result={}
    for k,v in items:
        if k in result:raise ValueError("duplicate key")
        result[k]=v
    return result
def bad_constant(_):raise ValueError("nonfinite")
def validate(raw):
    if not 0<len(raw)<=MAX_BODY:raise Reject(413,"body_size")
    try:
        x=json.loads(raw.decode("utf-8"),object_pairs_hook=pairs,parse_constant=bad_constant)
        if isinstance(x,dict) and x.get("schema") in (SCIENCE,SCIENCE_ERROR):
            return validate_science(x,raw)
        if len(raw)>NATIVE_MAX_BODY:raise Reject(413,"native_body_size")
        if not isinstance(x,dict) or set(x)!={"schema","event_id","alert_id","emitted_at","payload"} or x["schema"]!=SCHEMA:raise ValueError("envelope")
        if any(not isinstance(x[k],str) or not ID.fullmatch(x[k]) for k in ("event_id","alert_id")):raise ValueError("identity")
        t=x["emitted_at"]
        if not isinstance(t,str) or len(t)>40 or datetime.fromisoformat(t.replace("Z","+00:00")).utcoffset() is None:raise ValueError("time")
        if not isinstance(x["payload"],dict):raise ValueError("payload")
        # Raw bytes retained, no conversion of market values or source-time assumptions.
        return x
    except (ValueError,TypeError,KeyError,UnicodeError,RecursionError,OverflowError):raise Reject(400,"invalid_envelope") from None
def epoch_ms(value):
    if type(value) is not int or not 946684800000<=value<4102444800000:
        raise ValueError("invalid epoch ms")
    return value
def validate_science(x,raw):
    if len(raw.decode("utf-8"))>LEGACY_CHAR_LIMIT:raise Reject(413,"science_character_limit")
    if x["schema"]==SCIENCE_ERROR:
        if set(x)!={"schema","reason","symbol","bar_close_ms"} or x["reason"]!="CORE_SIZE_LIMIT" or x["symbol"]!="FX:EURUSD":
            raise ValueError("science diagnostic envelope")
        epoch_ms(x["bar_close_ms"])
        return x
    if set(x)!=SCIENCE_KEYS or any(not isinstance(x[k],dict) for k in SCIENCE_KEYS-{"schema"}):
        raise ValueError("science envelope")
    s=x["snapshot"]
    if s.get("schema")!="remura.tv.flow.science.snapshot.v2":raise ValueError("snapshot schema")
    if (s.get("source"),s.get("indicator"),s.get("version"),s.get("symbol"),s.get("feed"))!=("TRADINGVIEW_INTRABAR_ESTIMATE","REMURA_ALL_IN_ONE_PREMIUM","0.9.4-science-v2","FX:EURUSD","FX"):
        raise ValueError("snapshot identity")
    if s.get("confirmed") is not True or s.get("realtime") is not True or s.get("event_type") not in ("BAR_EVENT","HEARTBEAT"):
        raise ValueError("snapshot flags")
    if not isinstance(s.get("timeframe"),str) or not ID.fullmatch(s["timeframe"]):raise ValueError("timeframe")
    if epoch_ms(s["bar_open_ms"])>=epoch_ms(s["bar_close_ms"]):raise ValueError("bar bounds")
    epoch_ms(s["sent_clock_ms"])
    return x
def file_size(p):
    total=0
    for s in ("","-wal","-shm"):
        try:total+=Path(str(p)+s).stat().st_size
        except FileNotFoundError:pass
    return total
class Archive:
    def __init__(self,path,*,synthetic=True,cap=CAP,floor=FLOOR):
        self.path=Path(path);self.synthetic=synthetic;self.cap=cap;self.floor=floor
        if type(synthetic) is not bool:raise ValueError("synthetic mode")
        if self.path.is_symlink():raise PermissionError("archive symlink")
        if not self.path.exists():
            fd=os.open(self.path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600);os.close(fd)
        st=self.path.stat()
        if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.geteuid() or stat.S_IMODE(st.st_mode)!=0o600:raise PermissionError("private archive")
        with closing(self.connect()) as c:
            c.execute("PRAGMA journal_mode=WAL");c.executescript(SQL)
            c.execute("CREATE TABLE IF NOT EXISTS archive_mode(synthetic INTEGER NOT NULL CHECK(synthetic IN (0,1)))")
            c.execute("BEGIN IMMEDIATE")
            rows=c.execute("SELECT synthetic FROM archive_mode").fetchall()
            if not rows:c.execute("INSERT INTO archive_mode VALUES(?)",(int(synthetic),))
            elif rows!=[(int(synthetic),)]:raise ValueError("archive mode mismatch")
            c.commit()
    def connect(self):
        c=sqlite3.connect(self.path,timeout=.5)
        c.execute("PRAGMA synchronous=FULL")
        return c
    def accept(self,raw,received_us):
        x=validate(raw);digest=hashlib.sha256(raw).hexdigest()
        with closing(self.connect()) as c:
            c.execute("BEGIN IMMEDIATE")
            if x["schema"] in (SCIENCE,SCIENCE_ERROR):
                previous=c.execute("SELECT body FROM science_archive WHERE sha256=?",(digest,)).fetchone()
                if previous:
                    if previous[0]!=raw:raise Reject(409,"digest_conflict")
                    c.commit();return "duplicate"
                if file_size(self.path)>=self.cap or shutil.disk_usage(self.path.parent).free<self.floor:raise Reject(507,"storage_review")
                s=x["snapshot"] if x["schema"]==SCIENCE else x
                c.execute("INSERT INTO science_archive VALUES(?,?,?,?,?,?,?,?)",(digest,received_us,x["schema"],s["symbol"],s["bar_close_ms"],s.get("sent_clock_ms"),raw,int(self.synthetic)))
                c.commit();return "archived"
            old=c.execute("SELECT sha256 FROM alerts WHERE event_id=?",(x["event_id"],)).fetchone()
            if old:
                if old[0]!=digest:raise Reject(409,"identity_conflict")
                c.commit();return "duplicate"
            if file_size(self.path)>=self.cap or shutil.disk_usage(self.path.parent).free<self.floor:raise Reject(507,"storage_review")
            c.execute("INSERT INTO alerts VALUES(?,?,?,?,?,?,?)",(x["event_id"],received_us,x["emitted_at"],x["alert_id"],digest,raw,int(self.synthetic)))
            c.commit()
        return "archived"
class Receiver(HTTPServer):
    request_queue_size=8
    allow_reuse_address=True
    def __init__(self,archive,token,port=0):
        if not isinstance(token,str) or not re.fullmatch(r"[a-f0-9]{64}",token):raise ValueError("internal token")
        self.archive=archive;self.token=token
        super().__init__(("127.0.0.1",port),Handler)
    def get_request(self):
        s,a=super().get_request();s.settimeout(1);return s,a
    def handle_error(self,request,client_address):pass
class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def reply(self,status,reason):
        b=json.dumps({"status":reason},separators=(",",":")).encode()
        self.send_response(status);self.send_header("Content-Type","application/json")
        self.send_header("Content-Length",str(len(b)));self.send_header("Connection","close");self.end_headers();self.wfile.write(b)
    def do_POST(self):
        received=time.time_ns()//1000
        try:
            if self.path!="/v2/alerts":raise Reject(404,"not_found")
            headers=self.headers.get_all("Authorization") or []
            if len(headers)!=1 or not hmac.compare_digest(headers[0].encode("utf-8"),("Bearer "+self.server.token).encode()):raise Reject(401,"unauthorized")
            if self.headers.get("Transfer-Encoding") is not None:raise Reject(400,"transfer_encoding")
            if self.headers.get_content_type()!="application/json":raise Reject(415,"content_type")
            sizes=self.headers.get_all("Content-Length") or []
            if len(sizes)!=1 or not re.fullmatch(r"[0-9]{1,6}",sizes[0]):raise Reject(411,"length_required")
            size=int(sizes[0])
            if not 0<size<=MAX_BODY:raise Reject(413,"body_size")
            raw=self.rfile.read(size)
            if len(raw)!=size:raise Reject(400,"incomplete_body")
            result=self.server.archive.accept(raw,received)
            self.reply(201 if result=="archived" else 200,result)
        except Reject as e:self.reply(e.status,e.reason)
        except (socket.timeout,TimeoutError):self.close_connection=True
        except (sqlite3.Error,OSError):self.reply(503,"archive_unavailable")
    def do_GET(self):self.reply(405,"method_not_allowed")
def main():
    p=argparse.ArgumentParser(description="Local private archival receiver; no public TLS ingress")
    p.add_argument("--db",type=Path,required=True);p.add_argument("--token-file",type=Path,required=True)
    p.add_argument("--port",type=int,default=8765);p.add_argument("--real",action="store_true")
    a=p.parse_args()
    fd=os.open(a.token_file,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"r") as f:
        st=os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.geteuid() or stat.S_IMODE(st.st_mode)!=0o600:raise PermissionError("private internal token")
        token=f.read(128).strip()
    with Receiver(Archive(a.db,synthetic=not a.real),token,a.port) as srv:srv.serve_forever()
if __name__=="__main__":main()
