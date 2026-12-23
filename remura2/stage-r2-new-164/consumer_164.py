"""R2-NEW.164: isolated candidate, not installed or scheduled.
Exact immutable wire + separate observed/received/durable clocks. No science promotion.
"""
import hashlib
import json
import os
import re
import shutil
import sqlite3
import stat
import sys
import time
import urllib.request
import zlib
from contextlib import closing, contextmanager
from dataclasses import dataclass
from decimal import Decimal, localcontext
from pathlib import Path

ROOT = Path("/srv/remura2")
for stage in ("158", "163"):
    sys.path.insert(0, str(ROOT / ("stage-r2-new-" + stage)))
from codec_transport_158 import verify, old, wire_sha
from reconcile_163 import dec, validate_qa, validate_rows, validate_chart, ohlcv

PRIVATE = ROOT / "private/tv-qa-164"
TAG = "R2-NEW.164/codec1/immutable"
QA, SIM, EDGE = "QA_LOG_REPLAY_164", "EDGE_SIMULATION_164", "EDGE_CANARY_159"
MODE = "XAG_RC35_CANARY_159"
SYMBOL, SESSION, PROFILE, RELEASE = "OANDA:XAGUSD", "regular", "profile-1", "1.0.0-rc3.5"
BATCH, CAP, FLOOR, GRACE = 4, 64 * 1024**2, old.FLOOR, 3600000
HEX = re.compile(r"[0-9a-f]{64}\Z")
PATH = "/v3/canary/codec1/xag"
BASE = "https://remura2-science-v3-production.mirkoworz.workers.dev"
MAX_REPLY = 4 * 1024**2

def need(ok, msg):
    if not ok:
        raise ValueError(msg)

def now_ms():
    return time.time_ns() // 1000000

def epoch(n):
    return old.epoch(n)

def digest_ok(s):
    return type(s) is str and HEX.fullmatch(s) is not None

def event_id(close):
    return f"{SYMBOL}|{SESSION}|5|{close}|{PROFILE}|{RELEASE}"

def validate_window(lo, hi):
    epoch(lo); epoch(hi)
    need(0 < hi-lo <= 3600000, "window duration")

def parse_decimal(raw):
    # Reject pathological precision/exponents in the sidecar only. Structural
    # transport validity and archival ACK use the already approved .158 codec.
    x = dec(raw.decode("utf-8"))
    return x

def bounded_numbers(values):
    for x in values:
        need(type(x) in (int, Decimal), "non-numeric OHLCV")
        d = Decimal(x)
        need(d.is_finite() and len(d.as_tuple().digits) <= 64
             and -40 <= d.as_tuple().exponent <= 40, "OHLCV numeric bound")

def checked_ohlcv(rows, chart, opened, closed):
    with localcontext() as ctx:
        ctx.prec = 256
        validate_chart(chart)
        validate_rows(rows, opened, closed)
        bounded_numbers(chart)
        for r in rows:
            need(type(r[0]) is int and type(r[1]) is int, "M1 timestamp")
            bounded_numbers(r[2:])
        return ohlcv(rows)

@dataclass(frozen=True)
class Item:
    raw: bytes
    sha: str
    kind: str
    event: str
    close: int
    source_ms: int | None
    edge_ms: int | None
    config_sha: str | None
    row_sha: str | None
    status: str
    sent_rows: int
    missing_rows: int | None
    science_claim: bool | None

def original(raw, sha, *, observed_ms=None, received_ms=None):
    need(digest_ok(sha), "raw SHA shape")
    v = verify(raw, sha)
    m = v.meta
    need(m.symbol == SYMBOL and m.event == event_id(m.close_ms), "candidate scope")
    if m.sent_ms is not None:
        epoch(m.sent_ms)
        need(m.sent_ms >= m.close_ms, "sent before close")
    if observed_ms is not None:
        epoch(observed_ms)
        need(observed_ms >= m.close_ms and
             (m.sent_ms is None or 0 <= observed_ms-m.sent_ms <= 1000), "QA source clock")
    if received_ms is not None:
        epoch(received_ms)
        need(m.close_ms <= received_ms <= m.close_ms+120000, "edge receipt clock")
    return Item(raw,sha,"original",m.event,m.close_ms,
                observed_ms if observed_ms is not None else m.sent_ms,received_ms,
                m.config_sha,v.row_sha,m.footprint_status,v.sent_rows,m.missing_rows,m.science_claim)

def late(raw):
    need(type(raw) is bytes and 0 < len(raw) <= 4096, "QA body size")
    x = parse_decimal(raw)
    need(type(x) is dict, "QA object")
    kinds = {"remura.qa.m5shift.reconcile.v1": ("154B","m5_previous_chart","first_next_m1_ms"),
             "remura.qa.m1.reconcile.v1": ("152","m5","capture_close_ms")}
    need(x.get("schema") in kinds, "QA schema")
    kind, chart, timing = kinds[x["schema"]]
    need(set(x) == {"schema","symbol","session","bar_open_ms","bar_close_ms","observed_ms",
                     "mintick","contiguous","m1",chart,timing}, "QA fields")
    for k in ("bar_open_ms","bar_close_ms","observed_ms",timing): epoch(x[k])
    validate_qa(x,kind)
    checked_ohlcv(x["m1"],x[chart],x["bar_open_ms"],x["bar_close_ms"])
    return Item(raw,wire_sha(raw),kind,event_id(x["bar_close_ms"]),x["bar_close_ms"],
                x["observed_ms"],None,None,None,"QA_OHLCV_ONLY",0,None,None)

DDL = [
 "CREATE TABLE metadata(tag TEXT NOT NULL, mode TEXT NOT NULL, from_ms INTEGER NOT NULL, until_ms INTEGER NOT NULL)",
 """CREATE TABLE raw_records(sha TEXT PRIMARY KEY, kind TEXT NOT NULL, event TEXT NOT NULL,
 close_ms INTEGER NOT NULL, source_ms INTEGER, edge_ms INTEGER, config_sha TEXT, row_sha TEXT,
 status TEXT NOT NULL, sent_rows INTEGER NOT NULL, missing_rows INTEGER, science_claim INTEGER,
 raw_bytes INTEGER NOT NULL, compressed BLOB NOT NULL)""",
 """CREATE TABLE available(sha TEXT PRIMARY KEY REFERENCES raw_records(sha),
 durable_ms INTEGER NOT NULL)""",
 "CREATE INDEX event_kind ON raw_records(event,kind)",
]
TABLES = {"metadata","raw_records","available"}

class Archive:
    """One dedicated database per experiment/mode/window. Not a production writer."""
    def __init__(self,path,mode,lo,hi,*,floor=FLOOR,cap=CAP,clock=now_ms):
        validate_window(lo,hi)
        need(mode in (QA,SIM,EDGE) and type(floor) is int and floor>=0 and
             type(cap) is int and 2*old.RESERVE<=cap<=CAP, "archive settings")
        self.path=Path(path);self.mode=mode;self.lo=lo;self.hi=hi
        self.floor=floor;self.cap=cap;self.clock=clock
        need(self.path.is_absolute() and self.path.parent.is_dir() and
             self.path.parent.resolve()==self.path.parent and
             self.path.parent.resolve().is_relative_to(PRIVATE.resolve()) and
             PRIVATE.resolve()==PRIVATE, "dedicated path")
        ps=self.path.parent.stat()
        need(ps.st_uid==os.geteuid() and stat.S_IMODE(ps.st_mode)==0o700, "private directory")
        expected={QA:"qa-",SIM:"sim-",EDGE:"edge-"}[mode]
        need(self.path.name.startswith(expected) and self.path.suffix==".sqlite", "archive filename")
        self.tag=(TAG,mode,lo,hi)
        # Exclusive create, or inspect an existing file in read-only mode first.
        created=False
        try:
            fd=os.open(self.path,os.O_CREAT|os.O_EXCL|os.O_RDWR|os.O_NOFOLLOW,0o600)
            created=True
        except FileExistsError:
            fd=os.open(self.path,os.O_RDONLY|os.O_NOFOLLOW)
        try:
            s=os.fstat(fd)
            need(stat.S_ISREG(s.st_mode) and s.st_nlink==1 and s.st_uid==os.geteuid()
                 and stat.S_IMODE(s.st_mode)==0o600,"private archive file")
        finally:
            os.close(fd)
        if created:
            with self.transaction() as c:
                for sql in DDL: c.execute(sql)
                c.execute("INSERT INTO metadata VALUES(?,?,?,?)",self.tag)
            # Ensure the newly-created database directory entry is durable.
            fd=os.open(self.path.parent,os.O_RDONLY|os.O_DIRECTORY)
            try: os.fsync(fd)
            finally: os.close(fd)
        else:
            with self.read() as c:
                tables={r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                need(tables==TABLES and c.execute("SELECT * FROM metadata").fetchall()==[self.tag],
                     "not this isolated archive/window")

    @contextmanager
    def read(self):
        with closing(sqlite3.connect(self.path.as_uri()+"?mode=ro",uri=True,timeout=.75)) as c:
            c.execute("PRAGMA query_only=ON")
            yield c

    @contextmanager
    def transaction(self):
        with closing(sqlite3.connect(self.path,timeout=.75)) as c:
            c.execute("PRAGMA journal_mode=DELETE")
            c.execute("PRAGMA synchronous=FULL")
            c.execute("PRAGMA foreign_keys=ON")
            with c:
                c.execute("BEGIN IMMEDIATE")
                yield c
            # context exits only after SQLite COMMIT.

    def scoped(self,item,when):
        need(self.lo<=item.close<self.hi, "archive window")
        if item.source_ms is not None: need(item.source_ms<=when,"source clock in future")
        if self.mode==QA:
            need(item.edge_ms is None, "QA never edge receipt")
        elif item.kind=="original":
            need(item.edge_ms is not None and self.lo<=item.edge_ms<self.hi and item.edge_ms<=when,
                 "edge receipt scope")
        else:
            need(item.edge_ms is None,"QA never edge receipt")

    def _room(self,c,pending):
        page=c.execute("PRAGMA page_size").fetchone()[0]
        used=c.execute("PRAGMA page_count").fetchone()[0]*page
        need(used+old.RESERVE+pending<=self.cap and
             shutil.disk_usage(self.path.parent).free>=self.floor+old.RESERVE+pending,"storage_review")

    def _persist(self,items):
        """Internal validated Items only. Two FULL commits: raw then availability."""
        need(type(items) is list and 1<=len(items)<=BATCH and
             len({i.sha for i in items})==len(items),"batch identity")
        started=epoch(self.clock())
        for i in items:self.scoped(i,started)
        outcomes={}
        with self.transaction() as c:
            pending=0
            for i in items:
                prior=c.execute("SELECT kind,event,source_ms,row_sha,raw_bytes,compressed FROM raw_records WHERE sha=?",(i.sha,)).fetchone()
                if prior:
                    need(prior[:2]==(i.kind,i.event) and prior[3]==i.row_sha and
                         old.restore(prior[5],prior[4],i.sha)==i.raw,"stored integrity")
                    # First recorded receipt is immutable; only byte-identical repeat is a duplicate.
                    outcomes[i.sha]="duplicate"
                    continue
                packed=zlib.compress(i.raw,6)
                pending+=2*len(packed)+32768
                self._room(c,pending)
                conflict=(i.kind=="original" and c.execute(
                    "SELECT 1 FROM raw_records WHERE event=? AND kind='original' LIMIT 1",(i.event,)).fetchone() is not None)
                c.execute("INSERT INTO raw_records VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (i.sha,i.kind,i.event,i.close,i.source_ms,i.edge_ms,i.config_sha,i.row_sha,i.status,
                     i.sent_rows,i.missing_rows,i.science_claim,len(i.raw),packed))
                outcomes[i.sha]="archived_conflict" if conflict else "archived"
            self._room(c,32768)
        # Never backdate availability to bar close, source observation or edge receipt.
        # If interrupted here, raw remains; retry publishes at the next successful commit.
        durable=epoch(self.clock())
        need(durable>=started,"clock moved backwards")
        with self.transaction() as c:
            self._room(c,32768)
            for i in items:
                c.execute("INSERT OR IGNORE INTO available VALUES(?,?)",(i.sha,durable))
            self._room(c,0)
        # Separate connection verifies durability markers and exact receipt identities.
        with self.read() as c:
            for i in items:
                r=c.execute("SELECT durable_ms FROM available WHERE sha=?",(i.sha,)).fetchone()
                need(r is not None and r[0]<=durable,"availability receipt missing")
        return outcomes

    def ingest_log(self,raw,observed_ms):
        need(self.mode==QA,"native QA only")
        i=original(raw,wire_sha(raw),observed_ms=observed_ms)
        return self._persist([i])

    def append_qa(self,raw):
        # Explicit log import only; no network route for delayed observations in .159.
        return self._persist([late(raw)])

    def restore(self,sha):
        need(digest_ok(sha),"digest")
        with self.read() as c:
            r=c.execute("SELECT kind,raw_bytes,compressed,row_sha FROM raw_records WHERE sha=?",(sha,)).fetchone()
        if r is None:raise KeyError(sha)
        raw=old.restore(r[2],r[1],sha)
        if r[0]=="original":need(verify(raw,sha).row_sha==r[3],"restored row digest")
        else:need(late(raw).kind==r[0],"restored QA kind")
        return raw

    def temporal(self,closed,as_of):
        """Read-only point-in-time QA, no availability inferred from provider clock."""
        epoch(closed);epoch(as_of)
        need(self.lo<=closed<self.hi,"comparison window")
        with self.read() as c:
            rs=c.execute("""SELECT r.kind,r.sha,r.raw_bytes,r.compressed,r.science_claim,
                        r.source_ms,r.edge_ms,a.durable_ms FROM raw_records r JOIN available a USING(sha)
                        WHERE event=? AND a.durable_ms<=? ORDER BY a.durable_ms,r.sha""",
                        (event_id(closed),as_of)).fetchall()
        groups={k:[] for k in ("original","154B","152")}
        for k,sha,n,packed,science,src,edge,durable in rs:
            raw=old.restore(packed,n,sha)
            groups[k].append((parse_decimal(raw),sha,science,src,edge,durable))
        out={"event":event_id(closed),"as_of_ms":as_of,"mode":self.mode,
             "sources":{k:[{"sha":r[1],"source_ms":r[3],"edge_received_ms":r[4],"durable_ms":r[5]} for r in v] for k,v in groups.items()},
             "science_promoted":False,"provider_refetch_certified":False}
        orig=groups["original"]
        if not orig:return {**out,"state":"MISSING_ORIGINAL"}
        if len(orig)!=1:return {**out,"state":"ORIGINAL_CONFLICT"}
        x=orig[0][0];out["original_science_claim"]=orig[0][2]
        if x.get("schema")!="remura.tv.flow.science.v3.codec1":
            return {**out,"state":"ORIGINAL_DIAGNOSTIC"}
        try:
            s=x["snapshot"];opened=s["bar_open_ms"];r=x["m1"]["rows"]
            need(x["m1"]["status"]=="COMPLETE_ARRAY","M1 status")
            m=[s["ohlc"][k] for k in ("open","high","low","close")]+[x["chart"]["volume"]]
            ag=checked_ohlcv(r,m,opened,closed)
            need(x["chart"]["mintick"]==Decimal("0.00001"),"mintick")
        except (ValueError,TypeError,KeyError,ArithmeticError,IndexError):
            return {**out,"state":"ORIGINAL_NOT_COMPARABLE"}
        out["immediate_match"]=ag==m
        # Compare same-kind observations without collapsing their raw clocks/digests.
        for kind in ("154B","152"):
            g=groups[kind]
            if g:
                first={k:v for k,v in g[0][0].items() if k!="observed_ms"}
                if any({k:v for k,v in row[0].items() if k!="observed_ms"}!=first for row in g[1:]):
                    return {**out,"state":"LATE_CONFLICT"}
        if not groups["154B"] or not groups["152"]:return {**out,"state":"PENDING_OR_MISSING_LATE"}
        a,b=groups["154B"][0][0],groups["152"][0][0]
        if a["bar_open_ms"]!=opened or b["bar_open_ms"]!=opened:
            return {**out,"state":"LATE_IDENTITY_CONFLICT"}
        if a["m5_previous_chart"]!=m or b["m5"]!=m:
            return {**out,"state":"M5_REVISION_CONFLICT"}
        if a["m1"]!=b["m1"]:return {**out,"state":"LATE_CONFLICT"}
        lag=checked_ohlcv(a["m1"],m,opened,closed)
        if lag!=m:return {**out,"state":"LATE_NOT_RECONCILED"}
        changes=[i+1 for i,(before,after) in enumerate(zip(r,a["m1"])) if before!=after]
        state=("RECONCILED_OHLCV" if ag!=m else
               "OHLCV_MATCH_INTRABAR_CHANGED" if changes else "CONSISTENT_OHLCV")
        with localcontext() as ctx:
            ctx.prec=256
            diff=str(lag[-1]-ag[-1])
        return {**out,"state":state,"later_match":True,"changed_minutes":changes,
                "volume_difference":diff}

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None

class CandidateTransport:
    """Exact .159 route. Explicit distinct token; no default credential or startup."""
    def __init__(self,token):
        need(digest_ok(token),"candidate token")
        self._token=token
        self._opener=urllib.request.build_opener(NoRedirect(),urllib.request.ProxyHandler({}))
    def _request(self,route,body=None):
        need(route in ("/pull","/ack") and (route=="/pull")==(body is None),"candidate route")
        headers={"Authorization":"Bearer "+self._token,"Accept":"application/json","User-Agent":"REMURA-Codec1-164"}
        payload=None
        if body is not None:
            payload=json.dumps(body,separators=(",",":")).encode()
            headers["Content-Type"]="application/json"
        q=urllib.request.Request(BASE+PATH+route,data=payload,headers=headers)
        with self._opener.open(q,timeout=4) as r:
            need(r.status==200 and r.headers.get_content_type()=="application/json"
                 and not r.headers.get("Content-Encoding"),"candidate response")
            raw=r.read(MAX_REPLY+1)
        need(len(raw)<=MAX_REPLY,"reply size")
        return json.loads(raw.decode("utf-8"), object_pairs_hook=old.pairs,
                          parse_constant=old.invalid_constant,parse_float=old.finite_float)
    def pull(self):return self._request("/pull")
    def ack(self,shas):
        need(type(shas) is list and 1<=len(shas)<=BATCH and len(set(shas))==len(shas)
             and all(digest_ok(s) for s in shas),"ACK identity")
        return self._request("/ack",{"sha":shas})

def sync_once(archive,transport):
    """Actual consumer protocol, no default invocation. Whole batch or no ACK."""
    need(type(archive) is Archive and archive.mode in (SIM,EDGE),"dedicated edge archive")
    need((archive.mode==EDGE)==(type(transport) is CandidateTransport),"simulation/live separation")
    when=epoch(archive.clock())
    need(archive.lo<=when<archive.hi+GRACE,"drain window")
    batch=transport.pull()
    need(type(batch) is dict and set(batch)=={"mode","packets"} and batch["mode"]==MODE
         and type(batch["packets"]) is list and len(batch["packets"])<=BATCH,"candidate response mode")
    items=[]
    for p in batch["packets"]:
        need(type(p) is dict and set(p)=={"sha","received_ms","body","raw_bytes","row_sha"},"packet fields")
        need(type(p["body"]) is str and type(p["raw_bytes"]) is int and
             (p["row_sha"] is None or digest_ok(p["row_sha"])),"packet types")
        raw=p["body"].encode("utf-8")
        need(0<p["raw_bytes"]<=old.MAX_BODY and len(raw)==p["raw_bytes"],"raw size")
        i=original(raw,p["sha"],received_ms=p["received_ms"])
        need(i.row_sha==p["row_sha"],"edge/Oracle row SHA mismatch")
        items.append(i)
    if not items:return {"received":0,"deleted":0,"ack_shortfall":False}
    receipts=archive._persist(items)
    need(set(receipts)=={i.sha for i in items},"commit receipt identity")
    need(archive.clock()<archive.hi+GRACE,"drain grace expired; durable, no ACK")
    ack=transport.ack(list(receipts))
    need(type(ack) is dict and set(ack)=={"status","deleted"} and ack["status"]=="acknowledged"
         and type(ack["deleted"]) is int and 0<=ack["deleted"]<=len(items),"ACK response")
    return {"received":len(items),"deleted":ack["deleted"],"ack_shortfall":ack["deleted"]!=len(items),
            "results":receipts}
