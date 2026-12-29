#!/usr/bin/env python3
"""Benchmark comparativo RC3.5 / D005A nell'esecutore LOCALE. Righe footprint inventate.

  python3 pine/d005a/benchmark.py [--rapido] [--scrivi]
Conta le operazioni (ripetibili esattamente) e misura il tempo dell'emulatore Python (dipende dalla macchina).
NESSUNO dei due e' una misura di TradingView: vedi REMURA_BENCH_D005A.pine e CRITERI_NATIVI.md.
Prima di ogni misura verifica che le uscite siano identiche byte per byte.
"""
from __future__ import annotations

from collections import Counter
import json
import pathlib
import platform
import random
import statistics
import sys
import time
from types import SimpleNamespace

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(ROOT), str(ROOT / "tests")]

from costruisci import BENCH, optimized, source                                            # noqa: E402
from pine_exec.runtime import PineScript                                                    # noqa: E402
from remura_core import Footprint, FootprintRow, Instrument                                 # noqa: E402
from remura_lab.simulate import Scenario, simulate                                          # noqa: E402

XAG = Instrument("OANDA:XAGUSD", 0.01, "cfd", "", "XAG", "USD")
ROWS = (0, 1, 128, 512, 1024, 2048)
MODES = {"QA": {"tvQaLogMode": True}, "webhook simulato": {"tvQaLogMode": False, "telemetryEnabled": True}}


def bars(n):
    out = []
    for bar, _ in simulate(Scenario("bench", season_volume=True, season_vol=True), 1, 3, tick=.01, sigma=.05):
        bar.realtime = False
        out.append(bar)
        if len(out) == n:
            return out


def ladder(low, n, seed=7, decimals=2):
    rng, rows = random.Random(seed), []
    for i in range(n):
        b, s = round(rng.random() * 90, decimals), round(rng.random() * 90, decimals)
        rows.append(FootprintRow(round(low + i * .01, 2), round(low + (i + 1) * .01, 2), b, s, round(b - s, decimals),
                                 round(b + s, decimals), rng.random() < .1, rng.random() < .1))
    B, S = sum(x.buy for x in rows), sum(x.sell for x in rows)
    return Footprint(B, S, B - S, B + S, *((rows[n // 2], rows[-1], rows[0]) if n else (None,) * 3), rows)


def script(text, inputs=None, inst=XAG):
    p = PineScript(text, inst, inputs, rule="profilo")
    p.alert = SimpleNamespace(freq_once_per_bar_close="once_per_bar_close")       # percorso simulato: nulla esce da qui

    def substring(s, a, b=None):                                                  # Python perdona gli indici oltre la fine, Pine no
        if not 0 <= a <= (len(s) if b is None else b) <= len(s):
            raise IndexError(f"str.substring fuori dal testo: {a}, {b}, lunghezza {len(s)}")
        return s[a:b]
    p.str.substring = substring
    return p


def emit(text, footprint, mode="QA", inst=XAG, inputs=None):
    """Una barra confermata con quel footprint: tutto cio' che lo script scrive."""
    p, data = script(text, {**MODES[mode], **(inputs or {})}, inst), bars(3)
    for b in data[:2]:
        p.step(b)
    data[2].realtime, data[2].footprint = True, footprint(data[2]) if callable(footprint) else footprint
    p.step(data[2])
    return p.logs + p.alerts


def instrument(p) -> Counter:
    """Conta chiamate native, stringhe create per concatenazione e caratteri copiati."""
    count = Counter()
    for space, names in (("str", ("length", "substring", "tostring")), ("map", ("contains", "get", "put", "size")),
                         ("array", ("get", "set", "push", "join", "size"))):
        ns = getattr(p, space)
        for name in names:
            def wrapped(*a, f=getattr(ns, name), key=f"{space}.{name}"):
                count[key] += 1
                if key == "array.push" and type(a[1]) is str:
                    count["caratteri trattenuti in array"] += len(a[1])
                return f(*a)
            setattr(ns, name, wrapped)
    scope = p.main.__globals__

    def add(a, b, f=scope["_add"]):
        r = f(a, b)
        if type(r) is str:
            count["concatenazioni"] += 1
            count["caratteri copiati"] += len(r)
        return r
    scope["_add"] = add
    return count


def loop_operations(rows, refs, budget):
    """Operazioni del solo ciclo, dal bench nativo eseguito in locale: i due cicli sono contati separatamente."""
    out = {}
    for who in ("serOriginale", "serCandidata"):
        p = script(BENCH.read_text(encoding="utf-8"), {"rowsN": rows, "reps": 2})
        count, calls = instrument(p), {}
        for name in ("serOriginale", "serCandidata"):
            calls[name] = p.main.__globals__["f_" + name]

        def only(R, G, n, b, q, f=calls[who], count=count):
            before = Counter(count)
            r = f(R, G, rows, budget, refs)
            out[who] = {k: v - before[k] for k, v in count.items() if v - before[k]}
            return r
        for name in calls:
            p.main.__globals__["f_" + name] = only if name == who else (lambda R, G, n, b, q, f=calls[name]: f(R, G, rows, budget, refs))
        p.step(bars(1)[0])
        assert p.G.different == 0
    return out


def loop_times(rows, refs, budget, repeats):
    """Tempo del solo ciclo, a coppie alternate."""
    p = script(BENCH.read_text(encoding="utf-8"), {"rowsN": rows, "reps": 2})
    p.step(bars(1)[0])
    f = {k: p.main.__globals__["f_" + k] for k in ("serOriginale", "serCandidata")}
    t = {k: [] for k in f}
    for i in range(repeats):
        for k in (list(f) if i % 2 else list(f)[::-1]):
            a = time.perf_counter()
            f[k](p, p.G, rows, budget, refs)
            t[k].append(time.perf_counter() - a)
    ratio = sorted(b / a for a, b in zip(t["serOriginale"], t["serCandidata"]))
    med = {k: statistics.median(v) * 1000 for k, v in t.items()}
    q = lambda x: ratio[min(len(ratio) - 1, int(x * len(ratio)))]                             # noqa: E731
    return {"ms_rc35": round(med["serOriginale"], 3), "ms_d005a": round(med["serCandidata"], 3),
            "rapporto_mediano": round(statistics.median(ratio), 3), "quartili_rapporto": [round(q(.25), 3), round(q(.75), 3)]}


def main(argv) -> int:
    quick, old, new = "--rapido" in argv, source(), optimized()
    report = {"avvertenza": "Emulatore Python locale, non TradingView. Le operazioni sono esatte, i tempi indicativi.",
              "ambiente": f"Python {platform.python_version()} {platform.machine()}", "ciclo": []}
    for mode, refs in (("QA", True), ("webhook simulato", False)):
        for n in ROWS:
            fp = lambda bar, n=n: ladder(bar.l, n)                                                # noqa: E731
            a, b = emit(old, fp, mode), emit(new, fp, mode)
            assert a == b and a, (mode, n)
            ops = loop_operations(n, refs, 28500)
            row = {"modalita": mode, "righe": n, "uscita_identica": True, "operazioni_rc35": ops["serOriginale"],
                   "operazioni_d005a": ops["serCandidata"]}
            if n:
                row["tempo_emulatore"] = loop_times(n, refs, 28500, 10 if quick else 60)
            report["ciclo"].append(row)
            x, y = ops["serOriginale"], ops["serCandidata"]
            keys = ("concatenazioni", "caratteri copiati", "caratteri trattenuti in array", "str.length", "str.tostring")
            print(f"{mode:17}{n:5}", *(f"{k}: {x.get(k, 0)}->{y.get(k, 0)}" for k in keys), row.get("tempo_emulatore", ""), sep="  ")
    if "--scrivi" in argv:
        (HERE / "benchmark.json").write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
