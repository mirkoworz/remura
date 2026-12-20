"""R2-NEW.124: cooperative sandbox projection admission/defer, not a live scheduler."""
import math,shutil,time
from pathlib import Path
from collectors import tradingview_science_v3 as v
from engine import tv_science_v3_archive_cache as legacy
from engine import tv_science_v3_compact_projection as p
from engine import tv_science_v3_compact_writer_rehearsal as w
from engine import tv_science_v3_compact_concurrency as h

VERSION="R2-NEW.124"
RAM_FLOOR=128*1024**2
# Planning defaults, not measured hard bounds. Caller may select a higher estimate.
ATTEMPT_ESTIMATE=2.0
WRITER_RESERVE=2.0
RETRY_DELAY=.05
MAX_ATTEMPTS=2

def resource_sample(root):
    free=shutil.disk_usage(root).free
    lines=Path("/proc/meminfo").read_text().splitlines()
    ram=int(next(x.split()[1] for x in lines if x.startswith("MemAvailable:")))*1024
    return free,ram

def admission(*,remaining,free,ram,floor,writer_pending,estimate=ATTEMPT_ESTIMATE,reserve=WRITER_RESERVE):
    if any(type(x) not in (int,float) or not math.isfinite(x) for x in (remaining,estimate,reserve)):
        raise ValueError("time budget")
    if estimate<=0 or reserve<0 or type(writer_pending) is not bool or any(type(x) is not int or x<0 for x in (free,ram,floor)):
        raise ValueError("admission settings")
    flags=[]
    if writer_pending:flags.append("writer_pending")
    if remaining<estimate+reserve:flags.append("deadline_headroom")
    if free<floor+3*legacy.CAP:flags.append("disk_headroom")
    if ram<RAM_FLOOR:flags.append("ram_headroom")
    return flags

def attempt(ledger,*,deadline,writer_pending=lambda:False,floor=v.FLOOR,
            estimate=ATTEMPT_ESTIMATE,reserve=WRITER_RESERVE,max_attempts=MAX_ATTEMPTS,
            clock=time.monotonic,sleep=time.sleep,sample=resource_sample,now=None):
    """Return fresh projection only on successful on-budget publish.
    Cooperative gate: does not interrupt an in-flight publish or prove lock priority.
    Deferred/error status must never be treated as a fresh previous output.
    No runtime integration; monotonic deadline supplied by caller in same process.
    """
    adapter=w._Adapter(ledger,floor=floor)
    if type(deadline) not in (int,float) or not math.isfinite(deadline) or type(max_attempts) is not int or not 1<=max_attempts<=MAX_ATTEMPTS:
        raise ValueError("attempt settings")
    started=clock();attempts=0;transient=[]
    def result(status,flags,projection=None):
        data=dict(version=VERSION,status=status,fresh_for_consumer=status=="published",attempts=attempts,
                  flags=flags,transient=transient,elapsed_ms=round((clock()-started)*1000,3),
                  cutover_authorized=False,deadline_kind="cooperative_not_hard")
        if projection is not None:data["projection"]=projection
        return data
    for _ in range(max_attempts):
        free,ram=sample(adapter.root)
        flags=admission(remaining=deadline-clock(),free=free,ram=ram,floor=floor,
                        writer_pending=writer_pending(),estimate=estimate,reserve=reserve)
        if flags:return result("deferred",flags)
        attempts+=1
        try:
            projection=p.publish(ledger,now=now,floor=floor)
        except Exception as exc:
            if h.busy(exc):transient.append("sqlite_busy")
            elif isinstance(exc,ValueError) and str(exc)=="storage inventory changed":transient.append("inventory_changed")
            else:raise  # never conceal integrity failure or uncertain publication
            if attempts>=max_attempts:return result("deferred",["transient_retry_exhausted"])
            # Don't begin another attempt or sleep if the next attempt cannot fit.
            if deadline-clock()<RETRY_DELAY+estimate+reserve:return result("deferred",["deadline_headroom"])
            sleep(RETRY_DELAY)
        else:
            if deadline-clock()<reserve:return result("completed_late",["writer_reserve_consumed"])
            return result("published",[],projection)
    raise AssertionError("unreachable")
