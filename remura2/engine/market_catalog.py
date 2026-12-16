"""R2-NEW.030: canonical market registry. No provider requests or runtime changes."""
from dataclasses import dataclass, asdict
import json

VERSION = "R2-NEW.030"
FX = """EURUSD GBPUSD AUDUSD NZDUSD USDJPY USDCAD USDCHF EURGBP EURJPY EURCHF EURCAD EURAUD EURNZD GBPJPY GBPCHF GBPCAD GBPAUD GBPNZD AUDJPY AUDCAD AUDCHF AUDNZD NZDJPY NZDCAD NZDCHF CADJPY CADCHF CHFJPY""".split()
INDICES = "NAS100 US500 US30 DAX40".split()
METALS = "XAUUSD XAGUSD".split()
EXTRA = "DXY VIX USOIL UKOIL".split()
ALIASES = {"GER30": "DAX40"}
@dataclass(frozen=True)
class Market:
    canonical: str
    group: str
    priority: str
    reference_unit: str
    candidate_timeframe: str = "M5"

@dataclass(frozen=True)
class Mapping:
    canonical: str
    provider: str
    feed: str | None
    ticker: str | None
    instrument_type: str
    status: str
    price_unit: str | None = None
    evidence: str | None = None

def catalog():
    rows = [Market(s, "forex", "core", s[3:] + " per " + s[:3]) for s in FX]
    rows += [Market(s, "index", "core", "index points") for s in INDICES]
    rows += [Market(s, "metal", "core", "USD per troy oz (reference)") for s in METALS]
    rows += [Market("DXY", "index", "extra", "index points"),
             Market("VIX", "index", "extra", "volatility index points"),
             Market("USOIL", "energy", "extra", "USD per barrel (reference)"),
             Market("UKOIL", "energy", "extra", "USD per barrel (reference)")]
    return {m.canonical:m for m in rows}

def canonical(symbol):
    if not isinstance(symbol, str):
        raise ValueError("invalid canonical identifier")
    symbol = ALIASES.get(symbol, symbol)
    if symbol not in catalog():
        raise ValueError("unknown canonical market")
    return symbol

def mappings():
    rows = []
    for m in catalog().values():
        s = m.canonical
        # FX: prefix is a discovery candidate, not account/alert availability.
        rows.append(Mapping(s, "tradingview", "FX" if s in FX else None,
                            "FX:" + s if s in FX else None,
                            "unknown", "candidate"))
        rows.append(Mapping(s, "ctrader", "FP Trading LIVE",
                            s if s in FX else None,
                            "unknown", "candidate"))
    # The observed local source identity is not a numerical provider symbol ID.
    rows.append(Mapping("EURUSD", "ctrader", "ctrader_fp_live", "EURUSD",
                        "broker_quote", "observed_local", "price / 100000",
                        "CTRADER-TICK-CONTRACT-v1.md"))
    return tuple(rows)

def resolve(provider, feed, ticker):
    """Exact observed identity only; no fuzzy cross-feed or futures matching."""
    matches = [m for m in mappings() if m.status == "observed_local"
               and (m.provider, m.feed, m.ticker) == (provider, feed, ticker)]
    if len(matches) != 1:
        raise ValueError("provider mapping not observed")
    return matches[0].canonical

def capacity_scenario(markets, minutes, body_bytes):
    """Continuous closed-bar upper scenario, raw bytes only; not a forecast."""
    if any(type(x) is not int or x <= 0 for x in (markets, minutes, body_bytes)):
        raise ValueError("positive integers required")
    if markets > len(catalog()) or 1440 % minutes:
        raise ValueError("invalid scenario")
    messages = markets * (1440 // minutes)
    return {"messages_per_day": messages, "raw_bytes_per_day": messages*body_bytes}

def export():
    return {"version": VERSION, "markets": [asdict(m) for m in catalog().values()],
            "mappings": [asdict(m) for m in mappings()], "aliases": dict(ALIASES),
            "production_enabled": False}

if __name__ == "__main__":
    print(json.dumps(export(), indent=2, ensure_ascii=False))
