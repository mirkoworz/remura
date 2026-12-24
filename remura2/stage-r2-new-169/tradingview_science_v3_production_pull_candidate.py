"""R2-NEW.079: bounded, adaptive Science v3 transfer. No LAB credentials."""
import argparse
import hashlib
import json
import os
import re
import stat
import time
import urllib.request
from pathlib import Path
from collectors import tradingview_science_v3 as archive_v3

BASE = "https://remura2-science-v3-production.mirkoworz.workers.dev"
PILOT_SYMBOL = "FX:EURUSD"
BATCH = 8
MAX_REPLY = 4 * 1024**2
VERSION = "R2-NEW.084"
MAX_BATCHES = 3
# The oneshot has 45 s. Do not start a further pair of 10 s requests after 15 s.
NEXT_BATCH_CUTOFF = 15
# Local limit, not preallocated. Other archives retain their own limits.
PRODUCTION_CAP = 2 * 1024**3
from collectors.tv_watchlist_131 import PRODUCTION_COHORT
COHORTS = {
    "PRODUCTION_PILOT": {PILOT_SYMBOL: ("forex",)},
    "PRODUCTION_INTERCLASS": PRODUCTION_COHORT,
}
def cohort_packet(raw, mode):
    m=archive_v3.validate(raw)
    allowed=COHORTS.get(mode,{})
    if m.symbol not in allowed:raise ValueError("not the approved production cohort")
    if m.schema==archive_v3.SCHEMA:
        x=json.loads(raw);ch=x["chart"];s=x["snapshot"]
        if ch["ticker_standard"]!=m.symbol or ch["instrument_type"] not in allowed[m.symbol] or s["feed"]!=m.symbol.split(":")[0]:
            raise ValueError("cohort identity mismatch")
    return m

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

def read_token(path):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"r",encoding="utf-8") as f:
        st=os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.geteuid() or stat.S_IMODE(st.st_mode)!=0o600 or st.st_nlink!=1:
            raise PermissionError("private credentials required")
        data=f.read(4097)
    if len(data)>4096:raise ValueError("credential size")
    token=json.loads(data)["pull"]
    if not isinstance(token,str) or not re.fullmatch(r"[a-f0-9]{64}",token):
        raise ValueError("invalid production credential")
    return token

class ProductionTransport:
    def __init__(self, token, *, canary=False):
        if not isinstance(token,str) or not re.fullmatch(r"[a-f0-9]{64}",token):
            raise ValueError("invalid token")
        self.token=token
        self.routes=('/v3/canary/xag/pull','/v3/canary/xag/ack') if canary else ('/v3/production/pull','/v3/production/ack')
        self.timeout=4 if canary else 10
        self.opener=urllib.request.build_opener(NoRedirect(),urllib.request.ProxyHandler({}))
    def request(self,path,payload=None):
        if path not in self.routes:raise ValueError("production route")
        if (path==self.routes[0])!=(payload is None):raise ValueError("method")
        headers={"Authorization":"Bearer "+self.token,"Accept":"application/json","User-Agent":"REMURA-Science-v3-Production/1.0"}
        body=None
        if payload is not None:
            body=json.dumps(payload,separators=(",",":")).encode()
            headers["Content-Type"]="application/json"
        request=urllib.request.Request(BASE+path,data=body,headers=headers)
        with self.opener.open(request,timeout=self.timeout) as response:
            if response.status!=200 or response.headers.get_content_type()!="application/json":
                raise ValueError("unexpected production response")
            raw=response.read(MAX_REPLY+1)
        if len(raw)>MAX_REPLY:raise ValueError("reply too large")
        return json.loads(raw.decode("utf-8"),object_pairs_hook=archive_v3.pairs,parse_constant=archive_v3.invalid_constant,parse_float=archive_v3.finite_float)
    def pull(self):return self.request(self.routes[0])
    def ack(self,digests):return self.request(self.routes[1],{"sha":digests})

def sync_once(archive,transport):
    if archive.synthetic is not False:raise ValueError("production requires real archive")
    batch=transport.pull()
    if not isinstance(batch,dict) or batch.get("mode") not in COHORTS or not isinstance(batch.get("packets"),list) or len(batch["packets"])>BATCH:
        raise ValueError("unexpected production mode or batch")
    verified=[]
    for packet in batch["packets"]:
        if not isinstance(packet,dict) or set(packet)!={"sha","received_ms","body","raw_bytes"}:
            raise ValueError("packet fields")
        sha=packet["sha"];size=packet["raw_bytes"];stamp=packet["received_ms"]
        if not isinstance(sha,str) or not re.fullmatch(r"[a-f0-9]{64}",sha) or type(size) is not int or not isinstance(packet["body"],str):
            raise ValueError("packet types")
        raw=packet["body"].encode("utf-8")
        if not 0<size<=archive_v3.MAX_BODY or len(raw)!=size or hashlib.sha256(raw).hexdigest()!=sha:
            raise ValueError("transport integrity")
        archive_v3.epoch(stamp)
        m=cohort_packet(raw,batch["mode"])
        if abs(stamp-m.close_ms)>86400000:
            raise ValueError("pilot receipt outside 24h of bar close")
        verified.append((sha,raw,stamp))
    if len({s for s,_,_ in verified})!=len(verified):raise ValueError("duplicate batch identity")
    if not verified:
        return {"version":VERSION,"received":0,"acknowledged":0}
    outcomes = archive.accept_many([(raw, stamp * 1000) for _, raw, stamp in verified])
    if len(outcomes) != len(verified) or any(
            x not in ("archived", "archived_conflict", "duplicate") for x in outcomes):
        raise ValueError("archive receipt")
    results = {row[0]: outcome for row, outcome in zip(verified, outcomes)}
    # All local transactions have committed before any removal from the transport spool.
    ack=transport.ack(list(results))
    if not isinstance(ack,dict) or ack.get("status")!="acknowledged" or type(ack.get("deleted")) is not int or not 0<=ack["deleted"]<=len(results):
        raise ValueError("unexpected ACK response")
    return {"version":VERSION,"received":len(results),"acknowledged":ack["deleted"],"results":list(results.values())}

def drain(archive, transport, *, clock=time.monotonic):
    """Stop on a short batch, partial ACK, exhausted budget or any exception."""
    started = clock()
    received = acknowledged = polls = 0
    outcomes = []
    for _ in range(MAX_BATCHES):
        if polls and clock() - started >= NEXT_BATCH_CUTOFF:
            break
        result = sync_once(archive, transport)
        polls += 1
        received += result["received"]
        acknowledged += result["acknowledged"]
        outcomes.extend(result.get("results", []))
        if result["received"] < BATCH or result["acknowledged"] != result["received"]:
            break
    size = archive.path.stat().st_size
    return {"version": VERSION, "polls": polls, "received": received,
            "acknowledged": acknowledged, "results": outcomes,
            "archive_bytes": size, "cap_bytes": archive.cap,
            "storage_review": size * 5 >= archive.cap * 4,
            "ack_shortfall": acknowledged != received}

def main():
    p=argparse.ArgumentParser(description="One-shot bounded production transfer")
    p.add_argument("--credentials",type=Path,required=True)
    p.add_argument("--db",type=Path,required=True)
    a=p.parse_args()
    if a.db.name!="tv-v3-production-real.sqlite":p.error("dedicated production archive required")
    started=time.monotonic()
    token=read_token(a.credentials)
    transport=ProductionTransport(token)
    from engine.tv_science_v3_lifecycle_130 import run_cycle
    result=run_cycle(a.db,transport,drain)
    try:
        from collectors.tv_combined_canary_169 import dispatch_after_primary
        result["canary"]=dispatch_after_primary(a.db.parent,result,started,lambda:ProductionTransport(token,canary=True),production_token=token)
    except Exception as exc:
        result["canary"]={"state":"ERROR:"+type(exc).__name__}
    print(json.dumps(result))
if __name__=="__main__":main()
