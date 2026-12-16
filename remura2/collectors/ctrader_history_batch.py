"""R2-NEW.014: bounded historical batches; one maintenance connection, no live changes."""
import argparse,fcntl,json,os,socket,ssl,stat,sys,time,uuid
from pathlib import Path
from collections import Counter,deque
from engine.storage import Store
from engine.quota import QuotaManager
from collectors.ctrader_history import SOURCE,SYMBOL,decode,fetch,persist
from collectors.ctrader_live import disk_guard
from collectors.ctrader_probe import ENDPOINTS,JsonStream,frame,request,integer,ProbeError
from collectors.ctrader_spot_probe import select_account,select_symbol,market_request
from collectors.ctrader_refresh import load_private

MAX_WINDOW=3_600_000
MAX_PAIRS=6
def split(a,b):
    if a>=b:raise ValueError("unsplittable")
    m=(a+b)//2
    return (a,m),(m+1,b)

def validate(windows,now):
    if not 1<=len(windows)<=MAX_PAIRS:raise ValueError("window count")
    w=sorted(windows)
    for i,(a,b) in enumerate(w):
        if not 946684800000<=a<=b<now or b-a>=MAX_WINDOW:raise ValueError("window bounds")
        if i and w[i-1][1]>=a:raise ValueError("overlapping requested windows")
    return w

def existing(store,a,b):
    with store.connect() as c:
        return c.execute("""SELECT count(*) FROM ctrader_history_pages WHERE source=? AND instrument=?
            AND from_ms<=? AND to_ms>=?""",(SOURCE,SYMBOL,b,a)).fetchone()[0]

def batch(windows,get_pair,commit,allowed,limit=MAX_PAIRS):
    queue=deque(windows);done=[];unresolved=[];attempts=0;splits=0;failure=None
    while queue:
        a,b=queue.popleft()
        try:
            if attempts>=limit or not allowed(a,b):
                unresolved.extend([(a,b),*queue]);break
            attempts+=1
            pages=get_pair(a,b)
        except Exception as e:
            failure=type(e).__name__
            unresolved.extend([(a,b),*queue]);break
        if any(more for _,_,more,_ in pages):
            if a==b:unresolved.append((a,b));continue
            left,right=split(a,b);queue.appendleft(right);queue.appendleft(left);splits+=1
        else:
            try:
                commit(pages,a,b)
            except Exception as e:
                failure=type(e).__name__
                unresolved.extend([(a,b),*queue]);break
            done.append({"from_ms":a,"to_ms":b,"bid":len(pages[0][3]),"ask":len(pages[1][3])})
    return {"attempted_pairs":attempts,"splits":splits,"completed":done,"unresolved":unresolved,"failure":failure}

def comparison(store,a,b):
    result={}
    with store.connect() as c:
        c.execute("PRAGMA query_only=ON");c.execute("BEGIN")
        for side in ("bid","ask"):
            live=Counter(c.execute(f"""SELECT t.source_ms,t.{side}_1e5 FROM ctrader_ticks t
                JOIN ctrader_sessions s ON t.session=s.session WHERE s.source='ctrader_fp_live' AND s.instrument='EURUSD'
                AND t.source_ms BETWEEN ? AND ? AND t.pre_ack=0 AND t.timestamp_state='plausible_ms' AND t.{side}_1e5 IS NOT NULL""",(a,b)))
            hist=Counter(c.execute("""SELECT t.event_ms,t.price_1e5 FROM ctrader_history_ticks t
                JOIN ctrader_history_pages p ON p.page=t.page WHERE p.source=? AND p.instrument=? AND p.side=?
                AND p.has_more=0 AND t.event_ms BETWEEN ? AND ?""",(SOURCE,SYMBOL,side,a,b)))
            n=sum((live&hist).values());l=sum(live.values());h=sum(hist.values())
            result[side]={"live_updates":l,"history_updates":h,"exact_multiset_matches":n,
                          "live_unmatched":l-n,"history_unmatched":h-n}
    return result

def run(root,windows):
    windows=validate(windows,time.time_ns()//1_000_000)
    store=Store(root/"data/remura.sqlite");quota=QuotaManager(store,root/"config/quotas.json")
    fd=os.open(root/"private/.collector.lock",os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    try:
        s=os.fstat(fd)
        if not stat.S_ISREG(s.st_mode) or s.st_uid!=os.geteuid() or stat.S_IMODE(s.st_mode)!=0o600:raise PermissionError("lock")
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        for a,b in windows:
            if existing(store,a,b):raise ValueError("already recorded overlap")
        disk_guard(store.path)
        if quota.reserve("ctrader_spot","history-batch-"+uuid.uuid4().hex,units=5)!="granted":raise ProbeError("setup budget")
        v=load_private(root/"private");host=ENDPOINTS["live"]
        with socket.create_connection((host,5036),timeout=8) as raw:
            with ssl.create_default_context().wrap_socket(raw,server_hostname=host) as sock:
                stream=JsonStream(sock)
                request(sock,2100,{"clientId":v["client_id"],"clientSecret":v["client_secret"]},stream)
                aid=select_account(request(sock,2149,{"accessToken":v["access_token"]},stream))
                p=market_request(sock,stream,2102,{"ctidTraderAccountId":aid,"accessToken":v["access_token"]})
                if integer(p["ctidTraderAccountId"])!=aid:raise ProbeError("account mismatch")
                sid=select_symbol(market_request(sock,stream,2114,{"ctidTraderAccountId":aid,"includeArchivedSymbols":False}),aid)
                def allowed(a,b):
                    disk_guard(store.path)
                    return not existing(store,a,b) and quota.reserve("ctrader_history","batch-"+uuid.uuid4().hex,units=2)=="granted"
                def get_pair(a,b):
                    pages=[]
                    for side in ("bid","ask"):
                        sock.settimeout(3);sock.sendall(frame({"payloadType":51,"payload":{}}));time.sleep(.25)
                        p=fetch(sock,stream,aid,sid,side,a,b);acquired=time.time_ns()//1000
                        more,rows=decode(p,aid,a,b);pages.append((side,acquired,more,rows))
                    return pages
                return batch(windows,get_pair,lambda p,a,b:persist(store,p,a,b),allowed)
    finally:os.close(fd)

def main():
    p=argparse.ArgumentParser();p.add_argument("--root",type=Path,required=True)
    p.add_argument("--window",nargs=2,type=int,action="append",required=True);a=p.parse_args()
    try:
        r=run(a.root,[tuple(w) for w in a.window]);print(json.dumps(r));return 2 if r["unresolved"] else 0
    except Exception as e:
        print("batch failed:",type(e).__name__,file=sys.stderr);return 1
if __name__=="__main__":raise SystemExit(main())
