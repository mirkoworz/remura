"""R2-NEW.037: isolated Science v3 archival intake. No public listener or trading."""
import hashlib
import hmac
import json
import math
import os
import re
import shutil
import sqlite3
import stat
import time
import zlib
from contextlib import closing
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

VERSION = "R2-NEW.037"
PINE = "1.0.0-rc3.3"  # legacy fixture/default identity, not an acceptance wildcard
PINE_MODELS = {
    "1.0.0-rc3.3": "D08_SEGMENT_MULTIMARKET_RC3.3",
    "1.0.0-rc3.4": "D08_SEGMENT_MULTIMARKET_RC3.4",
}
SCHEMA = "remura.tv.flow.science.v3"
ERROR = SCHEMA + ".error"
MAX_BODY = 144000
MAX_CHARS = 36000
CAP = 256 * 1024**2
FLOOR = 12 * 1024**3
# Allow enough room for a maximum body, SQLite pages and rollback journal.
RESERVE = 1024**2
# Exact identities: observed plus explicit candidate variants; no generic stripping.
from collectors.tv_watchlist_131 import WATCHLIST_IDENTITIES

def archive_symbol(raw_symbol):
    return WATCHLIST_IDENTITIES.get(raw_symbol,raw_symbol)

ROOTS = frozenset("NQ ES YM GC SI CL 6E 6B 6J MNQ MES MYM MGC SIL MCL M6E M6B MJY".split())
SECTIONS = frozenset("snapshot configuration cvd clock chart delta_qa level_state cvd_quality vwap_configuration vwap_day vwap_week m1 footprint_bounds footprint_detail".split())
M1_COLS = "open_ms close_ms open high low close volume".split()
FP_COLS = "price_low price_high buy sell delta total buy_imbalance sell_imbalance".split()
class Reject(Exception):
    def __init__(self,status,reason):
        self.status,self.reason=status,reason
        super().__init__(reason)

def require(condition):
    if not condition: raise ValueError("contract")

def pairs(items):
    result={}
    for k,v in items:
        require(k not in result)
        result[k]=v
    return result

def finite_float(s):
    f=float(s)
    require(math.isfinite(f))
    return f

def invalid_constant(_):
    raise ValueError("nonfinite")

def epoch(x):
    require(type(x) is int and 946684800000 <= x < 4102444800000)
    return x

def string(x,limit=512):
    require(isinstance(x,str) and 0<len(x)<=limit and not any(ord(c)<32 or ord(c)==127 for c in x))
    return x

def number(x):
    return x is None or type(x) in (int,float)

def count(x):
    require(type(x) is int and 0<=x<=2**31-1)
    return x

@dataclass(frozen=True)
class Envelope:
    event: str
    symbol: str
    close_ms: int
    sent_ms: int | None
    schema: str
    config_sha: str | None
    footprint_status: str
    missing_rows: int | None
    science_claim: bool | None

def identity(s,close,event):
    string(s);string(event,1500)
    parts=event.split("|")
    require(len(parts)==6 and parts[0]==s and parts[2]=="5" and parts[3]==str(close) and parts[5] in PINE_MODELS)
    string(parts[1],128)
    require(re.fullmatch(r"profile-[1-9][0-9]{0,6}",parts[4]) is not None and int(parts[4][8:])<=1000000)
    return parts

def validate(raw):
    if not isinstance(raw,bytes) or not 0<len(raw)<=MAX_BODY:
        raise Reject(413,"body_size")
    try:
        decoded=raw.decode("utf-8")
        if len(decoded)>MAX_CHARS: raise Reject(413,"character_limit")
        x=json.loads(decoded,object_pairs_hook=pairs,parse_float=finite_float,parse_constant=invalid_constant)
        require(isinstance(x,dict))
        if x.get("schema")==ERROR:
            require(set(x)=={"schema","reason","symbol","event_id","bar_close_ms"} and x["reason"]=="CORE_SIZE_LIMIT")
            close=epoch(x["bar_close_ms"])
            identity(x["symbol"],close,x["event_id"])
            return Envelope(x["event_id"],archive_symbol(x["symbol"]),close,None,ERROR,None,"CORE_SIZE_LIMIT",None,None)
        require(x.get("schema")==SCHEMA and set(x)==SECTIONS|{"schema"})
        require(all(isinstance(x[k],dict) for k in SECTIONS))
        s,c,ch,clock,q=(x[k] for k in ("snapshot","configuration","chart","clock","delta_qa"))
        version=string(s["version"],32)
        require(version in PINE_MODELS)
        require((s["schema"],s["source"],s["indicator"])==("remura.tv.flow.science.snapshot.v3","TRADINGVIEW_INTRABAR_ESTIMATE","REMURA_ALL_IN_ONE_PREMIUM"))
        require(x["cvd"]["model"]==PINE_MODELS[version])
        require(s["confirmed"] is True and s["realtime"] is True and s["event_type"] in ("BAR_EVENT","HEARTBEAT") and s["timeframe"]=="5")
        symbol=string(s["symbol"]);string(s["feed"],128)
        close=epoch(s["bar_close_ms"]);opened=epoch(s["bar_open_ms"]);sent=epoch(s["sent_clock_ms"])
        # Session-ending bars can be shorter than 5 minutes. Preserve them.
        require(0<close-opened<=300000 and clock["bar_duration_ms"]==close-opened)
        parts=identity(symbol,close,s["event_id"])
        require(parts[1]==clock["chart_session"] and parts[4]==s["profile"] and parts[5]==version)
        require((c["symbol"],c["timeframe"],c["indicator_version"],c["profile"],c["lower_tf"])==(symbol,"5",version,s["profile"],"1"))
        require(c["telemetry_enabled"] is True and c["telemetry_heartbeat"] is True)
        standard=string(ch["ticker_standard"])
        require(standard.startswith(s["feed"]+":"))
        if symbol in WATCHLIST_IDENTITIES:
            require(standard==archive_symbol(symbol) and s["feed"]==archive_symbol(symbol).split(":")[0])
        if ch["instrument_type"]=="futures":
            require(ch["futures_continuous"] is True and ch["futures_root"] in ROOTS and standard.rsplit(":",1)[-1]==ch["futures_root"]+"1!")
        else:
            require(ch["futures_continuous"] is False)
        require(ch["futures_roll_history_verified"] is False)
        require(type(q["science_eligible"]) is bool)
        require(isinstance(s["ohlc"],dict) and set(s["ohlc"])=={"open","high","low","close","prev_close","atr14"})
        require(all(number(v) for v in s["ohlc"].values()))
        for k in ("footprint","levels","level_scores","level_origin_ms","events","quality"):
            require(isinstance(s[k],dict))
        # Capture reported quality; do not reject economically abnormal data.
        m=x["m1"]; n=count(q["m1_count"])
        require(set(m)=={"status","columns","rows"} and m["columns"]==M1_COLS and isinstance(m["rows"],list))
        require(m["status"] in ("SHAPE_MISMATCH","COUNT_LIMIT","EMPTY","COMPLETE_ARRAY"))
        require(len(m["rows"])<=16)
        if m["status"]=="COMPLETE_ARRAY":
            require(0<n<=16 and len(m["rows"])==n)
        else:
            require(not m["rows"])
            if m["status"]=="EMPTY": require(n==0)
            if m["status"]=="COUNT_LIMIT": require(n>16)
        for row in m["rows"]:
            require(isinstance(row,list) and len(row)==7)
            require(all(number(v) for v in row))
            require(all(v is None or type(v) is int for v in row[:2]))
        f=x["footprint_detail"];status=f["status"];total=count(f["total_rows"]);sent_rows=count(f["sent_rows"])
        require(sent_rows<=min(total,2048))
        if status=="ENVELOPE_SIZE_LIMIT":
            require(set(f)=={"status","total_rows","sent_rows","rows"} and sent_rows==0 and f["rows"] is None)
        else:
            require(set(f)=={"status","total_rows","sent_rows","rows","columns"} and f["columns"]==FP_COLS)
            if status=="COMPLETE_ARRAY":
                require(total==sent_rows and sent_rows>0)
            elif status in ("PARTIAL_COUNT_LIMIT","PARTIAL_SIZE_LIMIT"):
                require(sent_rows<total)
                if status=="PARTIAL_COUNT_LIMIT": require(sent_rows==2048)
            elif status in ("EMPTY","UNAVAILABLE","DISABLED"):
                require(sent_rows==0)
                if status!="DISABLED": require(total==0)
            else: raise ValueError("footprint status")
            if sent_rows:
                require(isinstance(f["rows"],list) and len(f["rows"])==sent_rows)
                for row in f["rows"]:
                    require(isinstance(row,list) and len(row)==8 and all(number(v) for v in row[:6]) and all(type(v) is bool for v in row[6:]))
            else: require(f["rows"] is None)
        # Full configuration includes VWAP mode; never mix different parameter sets.
        config=json.dumps([c,x["vwap_configuration"]],sort_keys=True,separators=(",",":"),ensure_ascii=True,allow_nan=False).encode()
        return Envelope(s["event_id"],archive_symbol(symbol),close,sent,SCHEMA,hashlib.sha256(config).hexdigest(),status,total-sent_rows,q["science_eligible"])
    except (ValueError,TypeError,KeyError,UnicodeError,RecursionError,OverflowError):
        raise Reject(400,"invalid_science_v3") from None

SQL="""CREATE TABLE IF NOT EXISTS metadata (id INTEGER PRIMARY KEY CHECK(id=1), version TEXT NOT NULL, synthetic INTEGER NOT NULL CHECK(synthetic IN (0,1)));
CREATE TABLE IF NOT EXISTS packets (
 sha256 TEXT PRIMARY KEY, event_id TEXT NOT NULL, symbol TEXT NOT NULL,
 close_ms INTEGER NOT NULL, sent_ms INTEGER, received_us INTEGER NOT NULL,
 schema_name TEXT NOT NULL, config_sha256 TEXT, footprint_status TEXT NOT NULL,
 missing_rows INTEGER, science_claim INTEGER, identity_conflict INTEGER NOT NULL,
 raw_bytes INTEGER NOT NULL, compressed BLOB NOT NULL
);
CREATE INDEX IF NOT EXISTS packets_event ON packets(event_id);
CREATE INDEX IF NOT EXISTS packets_symbol_time ON packets(symbol,close_ms);"""

class Archive:
    """One private DB for synthetic data, another for real. No automatic deletion."""
    def __init__(self,path,*,synthetic=True,cap=CAP,floor=FLOOR):
        self.path=Path(path);self.synthetic=synthetic;self.cap=cap;self.floor=floor
        if type(synthetic) is not bool or type(cap) is not int or type(floor) is not int or cap<2*RESERVE or floor<0:
            raise ValueError("archive settings")
        if not self.path.parent.is_dir() or self.path.is_symlink(): raise PermissionError("archive path")
        fd=os.open(self.path,os.O_CREAT|os.O_NOFOLLOW|os.O_RDWR,0o600)
        try:
            st=os.fstat(fd)
            if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.geteuid() or stat.S_IMODE(st.st_mode)!=0o600 or st.st_nlink!=1: raise PermissionError("private archive")
        finally: os.close(fd)
        with closing(self.connect()) as c:
            existing=c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall()
            if existing and {r[0] for r in existing}!={"metadata","packets"}: raise ValueError("not a Science v3 archive")
            if not existing:
                c.executescript(SQL)
                c.execute("INSERT INTO metadata VALUES(1,?,?)",(VERSION,int(synthetic)));c.commit()
            if c.execute("SELECT version,synthetic FROM metadata").fetchall()!=[(VERSION,int(synthetic))]: raise ValueError("archive mode/version mismatch")

    def connect(self):
        c=sqlite3.connect(self.path,timeout=.75)
        c.execute("PRAGMA synchronous=FULL")
        c.execute("PRAGMA journal_mode=DELETE")
        return c

    def accept(self,raw,received_us):
        return self.accept_many([(raw, received_us)])[0]

    def accept_many(self, packets):
        """One FULL transaction per verified transport batch, preserving schema v3."""
        if not 1 <= len(packets) <= 8:
            raise ValueError("archive batch")
        prepared = []
        for raw, received_us in packets:
            m = validate(raw)
            if type(received_us) is not int or received_us <= 0:
                raise ValueError("receipt time")
            prepared.append((m, received_us, raw, hashlib.sha256(raw).hexdigest(),
                             zlib.compress(raw, 6)))
        results = []
        with closing(self.connect()) as c, c:
            c.execute("BEGIN IMMEDIATE")
            page_size = c.execute("PRAGMA page_size").fetchone()[0]
            space = shutil.disk_usage(self.path.parent).free
            reserved = 0
            for m, received_us, raw, digest, packed in prepared:
                prior = c.execute("SELECT compressed,raw_bytes FROM packets WHERE sha256=?",
                                  (digest,)).fetchone()
                if prior:
                    if restore(prior[0], prior[1], digest) != raw:
                        raise Reject(409, "digest_conflict")
                    results.append("duplicate")
                    continue
                # Include pending pages even while the database file has not grown.
                size = c.execute("PRAGMA page_count").fetchone()[0] * page_size
                reserved += 2 * len(packed) + 8 * page_size
                if (size + RESERVE + 2 * len(packed) > self.cap or
                        space < self.floor + RESERVE + reserved):
                    raise Reject(507, "storage_review")
                conflict = c.execute("SELECT 1 FROM packets WHERE event_id=? LIMIT 1",
                                     (m.event,)).fetchone() is not None
                if conflict:
                    c.execute("UPDATE packets SET identity_conflict=1 WHERE event_id=? AND identity_conflict=0",
                              (m.event,))
                c.execute("INSERT INTO packets VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                          (digest, m.event, m.symbol, m.close_ms, m.sent_ms, received_us, m.schema,
                           m.config_sha, m.footprint_status, m.missing_rows, m.science_claim,
                           int(conflict), len(raw), packed))
                if c.execute("PRAGMA page_count").fetchone()[0] * page_size > self.cap:
                    raise Reject(507, "storage_review")
                results.append("archived_conflict" if conflict else "archived")
        return results

def restore(packed,size,digest):
    if type(size) is not int or not 0<size<=MAX_BODY: raise ValueError("stored size")
    d=zlib.decompressobj()
    raw=d.decompress(packed,size+1)
    if len(raw)!=size or not d.eof or d.unused_data or d.unconsumed_tail or hashlib.sha256(raw).hexdigest()!=digest:
        raise ValueError("archive integrity")
    return raw

class Receiver(HTTPServer):
    """Loopback-only test harness; no public TLS, not a deployed service."""
    request_queue_size=16
    def __init__(self,archive,token,port=0):
        if not isinstance(token,str) or not re.fullmatch(r"[a-f0-9]{64}",token): raise ValueError("internal token")
        self.archive,self.token=archive,token
        super().__init__(("127.0.0.1",port),Handler)
    def get_request(self):
        sock,addr=super().get_request();sock.settimeout(1);return sock,addr
    def handle_error(self,*args): pass

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args): pass
    def reply(self,status,reason):
        body=json.dumps({"status":reason},separators=(",",":")).encode()
        self.send_response(status);self.send_header("Content-Type","application/json")
        self.send_header("Content-Length",str(len(body)));self.send_header("Connection","close")
        self.end_headers();self.wfile.write(body)
    def do_GET(self): self.reply(405,"method_not_allowed")
    def do_POST(self):
        received=time.time_ns()//1000
        try:
            if self.path!="/v3/alerts": raise Reject(404,"not_found")
            a=self.headers.get_all("Authorization") or []
            if len(a)!=1 or not hmac.compare_digest(a[0].encode("utf-8"),("Bearer "+self.server.token).encode()): raise Reject(401,"unauthorized")
            if self.headers.get("Transfer-Encoding") is not None: raise Reject(400,"transfer_encoding")
            if self.headers.get_content_type()!="application/json" or self.headers.get("Content-Encoding") is not None: raise Reject(415,"content_type")
            sizes=self.headers.get_all("Content-Length") or []
            if len(sizes)!=1 or not re.fullmatch(r"[0-9]{1,6}",sizes[0]): raise Reject(411,"length_required")
            size=int(sizes[0])
            if not 0<size<=MAX_BODY: raise Reject(413,"body_size")
            raw=self.rfile.read(size)
            if len(raw)!=size: raise Reject(400,"incomplete_body")
            result=self.server.archive.accept(raw,received)
            self.reply(200 if result=="duplicate" else 201,result)
        except Reject as e: self.reply(e.status,e.reason)
        except (TimeoutError,ConnectionError): self.close_connection=True
        except (sqlite3.Error,OSError,ValueError,zlib.error): self.reply(503,"archive_unavailable")
