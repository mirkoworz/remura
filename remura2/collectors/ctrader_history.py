"""Private bounded FP Trading historical tick pilot, independent of live recorder."""
import argparse, fcntl, json, os, re, socket, ssl, stat, sys, time, uuid
from pathlib import Path
from engine.storage import Store
from engine.quota import QuotaManager
from collectors.ctrader_probe import ENDPOINTS, JsonStream, frame, request, integer, ProbeError, ERRORS
from collectors.ctrader_spot_probe import select_account, select_symbol, market_request
from collectors.ctrader_refresh import load_private
from collectors.ctrader_live import disk_guard

SOURCE="ctrader_fp_history"
SYMBOL="EURUSD"
MAX_WINDOW=900_000
MAX_ROWS=20000
SCHEMA="""
CREATE TABLE IF NOT EXISTS ctrader_history_pages(
 page TEXT PRIMARY KEY, source TEXT NOT NULL, instrument TEXT NOT NULL,
 side TEXT NOT NULL CHECK(side IN ('bid','ask')), from_ms INTEGER NOT NULL,
 to_ms INTEGER NOT NULL, acquired_us INTEGER NOT NULL, has_more INTEGER NOT NULL,
 row_count INTEGER NOT NULL, UNIQUE(source,instrument,side,from_ms,to_ms));
CREATE TABLE IF NOT EXISTS ctrader_history_ticks(
 page TEXT NOT NULL REFERENCES ctrader_history_pages(page), seq INTEGER NOT NULL,
 event_ms INTEGER NOT NULL, price_1e5 INTEGER NOT NULL, raw_time INTEGER NOT NULL,
 raw_price INTEGER NOT NULL, PRIMARY KEY(page,seq)) WITHOUT ROWID;
"""

def signed(v):
    if type(v) is int:n=v
    elif isinstance(v,str) and re.fullmatch(r"-?[0-9]{1,19}",v):n=int(v)
    else:raise ValueError("invalid signed integer")
    if not -(2**63)<=n<2**63:raise ValueError("integer range")
    return n

def decode(payload,aid,start,end):
    if integer(payload["ctidTraderAccountId"])!=aid:raise ValueError("account mismatch")
    more=payload["hasMore"]
    if type(more) is not bool:raise ValueError("invalid hasMore")
    ticks=payload.get("tickData",[])
    if not isinstance(ticks,list) or len(ticks)>MAX_ROWS:raise ValueError("tick limit")
    if more and not ticks:raise ValueError("empty truncated page")
    result=[];t=price=0
    for i,x in enumerate(ticks):
        dt,dp=signed(x["timestamp"]),signed(x["tick"])
        if i and dt>0:raise ValueError("non-descending timestamp")
        t+=dt;price+=dp
        if not start<=t<=end or not 0<price<=10**10:raise ValueError("decoded tick outside bounds")
        result.append((i,t,price,dt,dp))
    return more,result

def fetch(sock,stream,aid,sid,side,start,end):
    ident=uuid.uuid4().hex
    sock.settimeout(4)
    sock.sendall(frame({"payloadType":2145,"clientMsgId":ident,"payload":{
      "ctidTraderAccountId":aid,"symbolId":sid,"type":1 if side=="bid" else 2,
      "fromTimestamp":start,"toTimestamp":end}}))
    deadline=time.monotonic()+8
    for _ in range(100):
        m=stream.receive(deadline)
        if m["payloadType"] in ERRORS or m["payloadType"]==2164:raise ProbeError("history_provider_error")
        if m["payloadType"]==2146 and m.get("clientMsgId")==ident:return m["payload"]
    raise ProbeError("history_response_missing")

def persist(store,pages,start,end):
    disk_guard(store.path)
    with store.connect() as c:
        c.execute("BEGIN IMMEDIATE")
        for side,acquired,more,rows in pages:
            page=uuid.uuid4().hex
            c.execute("INSERT INTO ctrader_history_pages VALUES (?,?,?,?,?,?,?,?,?)",
                (page,SOURCE,SYMBOL,side,start,end,acquired,int(more),len(rows)))
            c.executemany("INSERT INTO ctrader_history_ticks VALUES (?,?,?,?,?,?)",
                ((page,*r) for r in rows))

def run(root,start,end):
    now=time.time_ns()//1_000_000
    if not 946684800000<=start<end<=min(now,2147483646000) or end-start>MAX_WINDOW:
        raise ValueError("invalid pilot window")
    store=Store(root/"data/remura.sqlite");quota=QuotaManager(store,root/"config/quotas.json")
    disk_guard(store.path)
    with store.connect() as c:
        c.executescript(SCHEMA)
        if c.execute("SELECT 1 FROM ctrader_history_pages WHERE source=? AND instrument=? AND from_ms=? AND to_ms=?",
                     (SOURCE,SYMBOL,start,end)).fetchone():raise ValueError("window already recorded")
    fd=os.open(root/"private/.collector.lock",os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    try:
        s=os.fstat(fd)
        if not stat.S_ISREG(s.st_mode) or s.st_uid!=os.geteuid() or stat.S_IMODE(s.st_mode)!=0o600:raise PermissionError("lock")
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        ident=uuid.uuid4().hex
        if quota.reserve("ctrader_spot","history-setup-"+ident,units=5)!="granted":raise ProbeError("setup budget")
        if quota.reserve("ctrader_history",ident,units=2)!="granted":raise ProbeError("history budget")
        v=load_private(root/"private")
        host=ENDPOINTS["live"]
        pages=[]
        with socket.create_connection((host,5036),timeout=8) as raw:
            with ssl.create_default_context().wrap_socket(raw,server_hostname=host) as sock:
                stream=JsonStream(sock)
                request(sock,2100,{"clientId":v["client_id"],"clientSecret":v["client_secret"]},stream)
                aid=select_account(request(sock,2149,{"accessToken":v["access_token"]},stream))
                p=market_request(sock,stream,2102,{"ctidTraderAccountId":aid,"accessToken":v["access_token"]})
                if integer(p["ctidTraderAccountId"])!=aid:raise ProbeError("account mismatch")
                sid=select_symbol(market_request(sock,stream,2114,{"ctidTraderAccountId":aid,"includeArchivedSymbols":False}),aid)
                for side in ("bid","ask"):
                    sock.settimeout(3);sock.sendall(frame({"payloadType":51,"payload":{}}))
                    time.sleep(.25)
                    p=fetch(sock,stream,aid,sid,side,start,end)
                    acquired=time.time_ns()//1000
                    more,rows=decode(p,aid,start,end)
                    pages.append((side,acquired,more,rows))
        persist(store,pages,start,end)
        return {side:{"rows":len(rows),"has_more":more} for side,_,more,rows in pages}
    finally:os.close(fd)

def main():
    p=argparse.ArgumentParser();p.add_argument("--root",type=Path,required=True)
    p.add_argument("--start-ms",type=int,required=True);p.add_argument("--end-ms",type=int,required=True);a=p.parse_args()
    try:print(json.dumps(run(a.root,a.start_ms,a.end_ms)));return 0
    except Exception as e:
        print("history pilot failed:",type(e).__name__,file=sys.stderr);return 1
if __name__=="__main__":raise SystemExit(main())
