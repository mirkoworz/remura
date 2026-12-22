"""R2-NEW.151: bounded canary service after primary, flexible minute.
Stage candidate only. Reuses all of .146's validation, durable archive, transport and window.
There is no second timer or dependency on fixed wall-clock phase. Never preempt primary.
"""
import math
import time
from pathlib import Path
from collectors import tv_rc34_canary_146 as old

# Existing service hard timeout is 45 seconds. Two canary socket timeouts of
# 4 seconds each plus archive/overhead fit nominally in the remaining 25s.
# Socket timeout is not an absolute deadline; systemd remains the hard bound.
ADMISSION_SECONDS = 20
PRIMARY_CAP = 24
GRACE_MS = 3600000

def admission(now_ms, elapsed, result, lo, hi):
    if not lo <= now_ms < hi + GRACE_MS:
        return "outside_window"
    if not math.isfinite(elapsed) or not 0 <= elapsed < ADMISSION_SECONDS:
        return "elapsed_budget"
    if result.get("state") is not None:
        return "primary_state"
    count, ack = result.get("received"), result.get("acknowledged")
    if type(count) is not int or type(ack) is not int or not 0 <= count <= PRIMARY_CAP:
        return "primary_unknown"
    if result.get("ack_shortfall") is not False or ack != count:
        return "primary_ack"
    if count == PRIMARY_CAP:
        return "primary_saturated"
    return "eligible"

def run_if_due(parent, result, started, transport_factory, *, now=time.time,
               clock=time.monotonic):
    parent = Path(parent)
    try:
        try:
            lo, hi = old.read_window(parent / old.CONFIG)
        except FileNotFoundError:
            return {"state":"disabled"}
        reason = admission(int(now()*1000), clock()-started, result, lo, hi)
        if reason != "eligible":
            return {"state":"not_due", "reason":reason}
        # Only one existing bounded pull (<=4) and ACK after durable commit.
        archive = old.CanaryArchive(parent / old.NAME)
        out = old.sync_once(archive, transport_factory())
        return {"state":"polled", **out,
                "ack_shortfall":out["acknowledged"] != out["received"]}
    except Exception as exc:
        # Primary was already committed; isolate and retry next eligible cycle.
        return {"state":"ERROR:"+type(exc).__name__}
