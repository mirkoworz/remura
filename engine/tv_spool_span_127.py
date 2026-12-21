"""R2-NEW.127: deterministic staged FIFO capacity and D1 usage model.
No provider requests, production changes, or authorization.
"""
from engine.tv_watchlist_plan import simulate
VERSION="R2-NEW.127"
CAP=2048
BATCH=8
MAX_BATCHES=3
MAX_BODY=144000
# Final LAB query: normal successful insert 4 reads/2 writes; ACK 2 reads
# and 1 write per digest; pull 1 read per returned row. A rejected or
# duplicated insert followed by prior SHA lookup <=5 read proxy.
def scenario(outage_minutes=0):
    m=simulate(markets=49,batch=BATCH,batches=MAX_BATCHES,cap=CAP,outage_minutes=outage_minutes)
    m["d1_row_reads_proxy_old"]=m.pop("d1_row_reads_proxy")
    m["d1_row_reads_proxy_span"]=4*m["accepted"]+5*m["lost"]+3*m["drained"]
    m["raw_queue_upper_bytes"]=CAP*MAX_BODY
    m["conservative_span_bound"]=True
    # Recovery metric assumes same batch cadence, no real latency or retries.
    q=0
    recovered=None
    for minute in range(1440):
        if minute%5==0:q=min(CAP,q+49)
        if minute>=outage_minutes:q=max(0,q-BATCH*MAX_BATCHES)
        if minute>=outage_minutes and q==0:
            recovered=minute-outage_minutes+1
            break
    m["minutes_from_resume_to_empty"]=recovered
    return m
