"""R2-NEW.102: cooperative adaptive maintenance, sandbox benchmarking only."""
import argparse,collections,os,resource,shutil,sqlite3,tempfile,time,json
from contextlib import closing
from itertools import islice
from pathlib import Path
from collectors import ctrader_archive_reader as r
from collectors import ctrader_archive_wal_rehearsal as wal
VERSION="R2-NEW.102"

class Policy:
    def __init__(self,minimum=16,maximum=256,target_ms=12,pause_ms=4):
        if not 1<=minimum<=maximum<=512 or target_ms<=0 or pause_ms<0:raise ValueError("policy")
        self.minimum=minimum;self.maximum=maximum;self.target=target_ms
        self.n=min(maximum,max(minimum,128));self.pause_min=pause_ms;self.pause=pause_ms
    def feedback(self,held_ms,busy=False):
        if busy or held_ms>self.target*1.25:
            self.n=max(self.minimum,self.n//2)
            self.pause=min(24,max(self.pause_min,self.pause*1.6+1))
        elif held_ms<self.target*.6:
            self.n=min(self.maximum,self.n+max(1,self.n//8))
            self.pause=max(self.pause_min,self.pause*.85)
        return self.n
    def yield_writer(self):time.sleep(self.pause/1000)

def adaptive_batches(path,role,pack,sha,restore=False,fault=None,*,stream_factory=None,pointer_guard=None):
    """Same exact-match and pointer semantics as .101; time budget is soft.
    Pack decode is outside write transaction. On contention maintenance waits,
    preserving the exact pending batch for retry. Never drops pending rows.
    """
    _,_,t,cols,*_=r.spec(role)
    select="SELECT "+cols+" FROM "+t+" WHERE session=? AND seq=?"
    delete="DELETE FROM "+t+" WHERE session=? AND seq=?"
    insert="INSERT INTO "+t+" ("+cols+") VALUES ("+",".join("?" for _ in cols.split(","))+")"
    stream=iter((stream_factory or wal.pack_stream)(pack,sha,role));pending=collections.deque();p=Policy()
    total=changed=transactions=busy=0;worst=hold_max=acquire_max=0;wal_peak=0;max_rows=0
    busy_since=None;hist={}
    with closing(wal.conn(path)) as c:
        c.execute("PRAGMA busy_timeout=10")
        while True:
            if not pending:pending.extend(islice(stream,p.n))
            if not pending:break
            start=time.monotonic();done=delta=0
            try:
                with c:
                    c.execute("BEGIN IMMEDIATE");acquired=time.monotonic()
                    acquire_max=max(acquire_max,(acquired-start)*1000)
                    if pointer_guard is not None:
                        pointer_guard(c,pack,sha)
                    elif c.execute("SELECT pack,sha FROM rehearsal_pointer WHERE id=1").fetchone()!=(str(pack),sha):raise ValueError("pointer mismatch")
                    for row in islice(pending,p.n):
                        cur=c.execute(select,row[:2]).fetchone()
                        if cur is not None and cur!=row:raise ValueError("identity conflict")
                        if restore and cur is None:c.execute(insert,row);delta+=1
                        elif not restore and cur is not None:c.execute(delete,row[:2]);delta+=1
                        done+=1
                        if (time.monotonic()-acquired)*1000>=p.target:break
                    if fault=="before":raise wal.Injected("before adaptive commit")
                finished=time.monotonic()
            except sqlite3.OperationalError as e:
                if "locked" not in str(e).lower() and "busy" not in str(e).lower():raise
                busy+=1
                if busy_since is None:busy_since=time.monotonic()
                if time.monotonic()-busy_since>30:raise RuntimeError("maintenance contention timeout") from e
                p.feedback(0,True);p.yield_writer();continue
            busy_since=None
            if done<=0:raise ValueError("empty commit")
            for _ in range(done):pending.popleft()
            changed+=delta;total+=done;transactions+=1
            hold=(finished-acquired)*1000;hold_max=max(hold_max,hold)
            worst=max(worst,(finished-start)*1000);max_rows=max(max_rows,done)
            bin_ms=next((x for x in (2,5,10,20,50,100,250,500) if hold<=x),1000)
            hist[bin_ms]=hist.get(bin_ms,0)+1
            w=Path(str(path)+"-wal")
            if w.exists():wal_peak=max(wal_peak,w.stat().st_size)
            if fault=="after":raise wal.Injected("after adaptive commit")
            p.feedback(hold);p.yield_writer()
    return {"pack_rows":total,"changed":changed,"transactions":transactions,"maintenance_busy_retries":busy,
            "max_batch_ms":round(worst,3),"max_lock_hold_ms":round(hold_max,3),"max_lock_acquire_ms":round(acquire_max,3),
            "max_rows_per_batch":max_rows,"lock_hold_histogram_upper_ms":hist,"wal_peak_bytes_sampled":wal_peak}

def rehearse(root,pack,sha):
    # Focus on extra, highest observed contention in .101. No repeat all roles.
    os.umask(0o077);size=(root/r.spec("extra")[1]).stat().st_size
    if shutil.disk_usage(root/"private").free<12*1024**3+5*size:raise ValueError("space floor")
    start=time.monotonic();cpu=time.process_time()
    with tempfile.TemporaryDirectory(prefix="ctrader-adaptive-102-",dir=root/"private") as tmp:
        report=wal.run_role(root,Path(tmp),"extra",pack,sha,change_batches_fn=adaptive_batches)
    return {"version":VERSION,"role":report,"seconds":round(time.monotonic()-start,3),"cpu_seconds":round(time.process_time()-cpu,3),
            "max_rss_kib":resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,"live_rotation":False}
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--root",type=Path,required=True)
    p.add_argument("--spot-pack",type=Path,required=True);p.add_argument("--spot-sha256",required=True)
    a=p.parse_args()
    print(json.dumps(rehearse(a.root,a.spot_pack,a.spot_sha256),sort_keys=True),flush=True)
if __name__=="__main__":main()
