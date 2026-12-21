"""R2-NEW.126: proposed 49-symbol watchlist and isolated capacity model.
Not a live allowlist. Market identifiers, instrument type and delay must be
confirmed by actual TradingView delivery before activation.
"""
from engine.market_catalog import FX, catalog

VERSION = "R2-NEW.126"
# One selection per canonical market; retain real observed BATS and delayed NQ/MNQ.
# Other futures' exchange-prefixed tickers are watchlist candidates, not an
# assertion of account entitlements or delivered feed identifiers.
CANDIDATES = {s:("FX:"+s, "forex") for s in FX}
CANDIDATES.update({
    "NAS100": ("OANDA:NAS100USD","cfd"),
    "US500": ("OANDA:SPX500USD","cfd"),
    "US30": ("OANDA:US30USD","cfd"),
    "DAX40": ("FOREXCOM:GER40","cfd"),
    "XAUUSD": ("OANDA:XAUUSD","forex"),
    "XAGUSD": ("OANDA:XAGUSD","forex"),
    "DXY": ("TVC:DXY","index"),
    "VIX": ("TVC:VIX","index"),
    "USOIL": ("TVC:USOIL","cfd"),
    "UKOIL": ("TVC:UKOIL","cfd"),
    "NQ1!": ("CME_MINI_DL:NQ1!","futures"),
    "ES1!": ("CME_MINI:ES1!","futures"),
    "YM1!": ("CBOT_MINI:YM1!","futures"),
    "GC1!": ("COMEX:GC1!","futures"),
    "SI1!": ("COMEX:SI1!","futures"),
    "CL1!": ("NYMEX:CL1!","futures"),
    "6E1!": ("CME:6E1!","futures"),
    "6B1!": ("CME:6B1!","futures"),
    "6J1!": ("CME:6J1!","futures"),
    "MNQ1!": ("CME_MINI_DL:MNQ1!","futures"),
    "QQQ": ("BATS:QQQ","fund"),
})
OBSERVED = frozenset(("FX:EURUSD","BATS:QQQ","CME_MINI_DL:NQ1!","CME_MINI_DL:MNQ1!"))
def watchlist():
    assert set(CANDIDATES) == set(catalog()) | set("NQ1! ES1! YM1! GC1! SI1! CL1! 6E1! 6B1! 6J1! MNQ1! QQQ".split())
    assert len({s for s,_ in CANDIDATES.values()}) == 49
    return tuple(s for s,_ in CANDIDATES.values())

def simulate(*, markets=49, batch=8, batches=3, cap=512, days=1, outage_minutes=0):
    """Deterministic minute model, burst at M5, arrival before poll.
    Full batches, no network/CPU latency or retries; outage at beginning.
    count(*) work approximated conservatively as queue count per insert.
    """
    if any(type(x) is not int or x<=0 for x in (markets,batch,batches,cap,days)) or type(outage_minutes) is not int or not 0<=outage_minutes<=1440*days:
        raise ValueError("invalid scenario")
    queued=peak=lost=accepted=drained=reads=polls=acks=0
    for minute in range(1440*days):
        if minute%5 == 0:
            for _ in range(markets):
                reads+=queued
                if queued == cap:
                    lost+=1
                else:
                    queued+=1
                    accepted+=1
            peak=max(peak,queued)
        if minute<outage_minutes: continue
        for _ in range(batches):
            polls+=1
            n=min(batch,queued)
            if n:
                acks+=1
                queued-=n
                drained+=n
                reads+=2*n
            if n<batch:break
    return dict(markets=markets,accepted=accepted,lost=lost,drained=drained,queued=queued,peak=peak,
                worker_requests=accepted+lost+polls+acks,d1_row_reads_proxy=reads,
                d1_row_writes_sample_projection=3*accepted,production_authorized=False)

def capacity(observed_rows, observed_bytes, *, markets=49, cap_bytes=2*1024**3):
    if any(type(x) is not int or x<=0 for x in (observed_rows,observed_bytes,markets,cap_bytes)):
        raise ValueError("invalid capacity inputs")
    projected_per_day=markets*288*observed_bytes/observed_rows
    return {"packets_per_day_max":markets*288,"observed_allocated_per_packet":observed_bytes/observed_rows,
            "projected_allocated_per_day":projected_per_day,"planning_per_day_2x":2*projected_per_day,
            "days_to_80pct_2x":max(0,(cap_bytes*.8-observed_bytes)/(2*projected_per_day)),
            "production_authorized":False}
