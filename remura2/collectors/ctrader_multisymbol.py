"""R2-NEW.048: extra-symbol routing and isolated private storage for a shared reader.
No socket, provider calls, order methods, credentials or automatic activation.
"""
from pathlib import Path
import uuid
from collectors.ctrader_live import normalize,disk_guard,SCHEMA
from collectors.ctrader_probe import integer,ProbeError
from engine.storage import Store
from engine.market_catalog import catalog

VERSION="R2-NEW.081"
PRIORITY=("XAUUSD","GBPUSD","USDJPY","USDCHF","AUDUSD","NZDUSD","USDCAD")
MAX_EXTRA=len(PRIORITY)
SOURCE="ctrader_fp_extra_live"
CAP=1024**3
FLOOR=12*1024**3

def candidates(report,names):
    if report.get("provider")!="FP Trading LIVE":raise ValueError("provider")
    if not isinstance(names,(list,tuple)) or not 1<=len(names)<=MAX_EXTRA or len(set(names))!=len(names):raise ValueError("pilot size")
    found={}
    for name in names:
        if name not in PRIORITY or name not in catalog():raise ValueError("pilot market")
        rows=[x for x in report["markets"] if x.get("canonical")==name]
        if len(rows)!=1:raise ValueError("ambiguous inventory")
        x=rows[0]
        if x.get("status")!="exact_name_candidate" or x.get("provider_symbol")!=name:raise ValueError("symbol not confirmed in inventory")
        sid=integer(x["symbol_id"])
        if sid in found:raise ValueError("duplicate ID")
        found[sid]=name
    return found

def subscription(aid,mapping):
    if not mapping or len(mapping)>MAX_EXTRA:raise ValueError("pilot size")
    return {"ctidTraderAccountId":integer(aid),"symbolId":[integer(k) for k in mapping],"subscribeToSpotTimestamp":True}

class Router:
    """One reader calls record(); one transaction commits mixed instruments.
    Call only after provider subscription ACK and contract identity verification.
    """
    def __init__(self,store,aid,mapping,primary_sid,started_us,*,cap=CAP,floor=FLOOR):
        self.store=store;self.aid=integer(aid);self.mapping=dict(mapping);self.cap=cap;self.floor=floor
        if not 1<=len(mapping)<=MAX_EXTRA or integer(primary_sid) in mapping or len(set(mapping.values()))!=len(mapping) or any(type(k) is not int or integer(k)!=k or v not in PRIORITY for k,v in mapping.items()):raise ValueError("mapping")
        self.sessions={sid:uuid.uuid4().hex for sid in mapping};self.seq=dict.fromkeys(mapping,0);self.batch=[];self.closed=False
        self.guard();store.init()
        with store.connect() as c:
            c.executescript(SCHEMA)
            # Only the single owner of this auxiliary stream may create a router.
            c.execute("UPDATE ctrader_sessions SET outcome='interrupted' WHERE source=? AND ended_us IS NULL AND outcome IN ('connecting','streaming')",(SOURCE,))
            c.executemany("INSERT INTO ctrader_sessions(session,source,instrument,started_us,subscribed_us,outcome) VALUES (?,?,?,?,?,'streaming')",[(self.sessions[k],SOURCE,name,started_us,started_us) for k,name in mapping.items()])
    def guard(self):disk_guard(self.store.path,cap=self.cap,floor=self.floor)
    def record(self,m,received_us,early=False):
        if self.closed:raise ValueError("closed router")
        if m.get("payloadType")!=2131:return False
        p=m["payload"]
        if integer(p["ctidTraderAccountId"])!=self.aid:return False
        sid=integer(p["symbolId"])
        if sid not in self.mapping:return False
        if len(self.batch)>=256:self.flush()
        row=normalize(m,self.aid,sid,received_us,self.seq[sid]+1,self.sessions[sid],early)
        if row is not None:self.seq[sid]+=1;self.batch.append(row)
        return True
    def flush(self):
        if not self.batch:return 0
        self.guard()
        counts={}
        for row in self.batch:counts[row[0]]=counts.get(row[0],0)+1
        with self.store.connect() as c:
            c.execute("BEGIN IMMEDIATE")
            c.executemany("INSERT INTO ctrader_ticks VALUES (?,?,?,?,?,?,?,?,?,?)",self.batch)
            c.executemany("UPDATE ctrader_sessions SET ticks=ticks+? WHERE session=?",[(n,s) for s,n in counts.items()])
        n=len(self.batch);self.batch.clear();return n
    def close(self,ended_us,outcome="stopped"):
        if self.closed:return
        if outcome not in ("stopped","sample_complete","connection_ended","storage_review","local_error"):raise ValueError("outcome")
        self.flush()
        with self.store.connect() as c:
            c.executemany("UPDATE ctrader_sessions SET ended_us=?,outcome=? WHERE session=?",[(ended_us,outcome,s) for s in self.sessions.values()])
        self.closed=True

def pilot_store(root):
    # Separate database avoids changing EURUSD-only downstream queries.
    return Store(Path(root)/"private/ctrader-extra-live.sqlite")