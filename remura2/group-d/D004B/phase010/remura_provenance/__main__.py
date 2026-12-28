"""Riga di comando, sola lettura.

  python3 -m remura_provenance schede FILE... [--orari ORARI.jsonl] [--valori]
      una scheda JSON per barra. Uscita 0, oppure 1 se ci sono messaggi non validi o in conflitto
  python3 -m remura_provenance riepilogo FILE... [--orari ORARI.jsonl] [--atteso D004-AGGREGATI.json]
      solo conteggi, senza prezzi, volumi, orari o event_id. Con --atteso confronta ogni file, riconosciuto
      dal suo SHA256, con gli aggregati D.004: uscita 1 se differiscono, 2 se un file non e' fra quelli attesi

Uscita 3: file o orari illeggibili. FILE: JSONL, testo o CSV dei Pine Logs. ORARI, una riga per consegna:
  {"sha256": "...del messaggio...", "receipt_ms": 1771467900400, "decision_ms": 1771467901000}
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import pathlib
import sys

from remura_core import envelope_v3 as ev
from remura_core.__main__ import _messages

from .features import FEATURES, comparisons
from .ledger import Ledger


def clock(path) -> dict[str, tuple]:
    out = {}
    for n, line in enumerate(pathlib.Path(path).read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        x = json.loads(line)
        if type(x) is not dict or x.keys() != {"sha256", "receipt_ms", "decision_ms"} or \
                not all(x[k] is None or (type(x[k]) is int and x[k] > 0) for k in ("receipt_ms", "decision_ms")):
            raise ValueError(f"orari, riga {n}: servono sha256, receipt_ms, decision_ms")
        if x["sha256"] in out:
            raise ValueError(f"orari, riga {n}: messaggio ripetuto")
        out[x["sha256"]] = (x["receipt_ms"], x["decision_ms"])
    return out


def load(paths, times, warn=False) -> tuple[Ledger, dict, Counter]:
    book, decisions, ignored, used = Ledger(), {}, Counter(), set()
    for line in (x for p in paths for x in _messages(p, ignored)):
        sha = ev.digest(ev.payload_text(line))
        used.add(sha)
        receipt, decision = times.get(sha, (None, None))
        eid = book.add(line, receipt)
        if eid and decision is not None and decisions.setdefault(eid, decision) != decision:
            raise ValueError("orari: due decisioni diverse per la stessa barra")
    if warn and times.keys() - used:
        print(f"orari senza messaggio: {len(times.keys() - used)}", file=sys.stderr)
    return book, decisions, ignored


def d004_counts(env) -> Counter:
    """Le stesse voci di D004-AGGREGATI.json, per un confronto diretto."""
    q, c, d = env["delta_qa"], env["cvd"], env["footprint_detail"]
    x = comparisons(env)
    vol, fp, cv = (x[k] for k in ("volume.chart|footprint.total", "delta.intrabar|footprint.delta", "delta.intrabar|cvd.trusted_delta"))
    return Counter({
        "packets": 1, "cvd_complete": c["complete"], "cvd_continuous": c["continuous"] is True, "cvd_day_valid": c["day_valid"],
        "cvd_eligible": c["eligible"], "cvd_trusted_present": c["trusted_delta"] is not None, "delta_valid": q["valid"],
        "footprint_available": env["snapshot"]["footprint"]["available"],
        "footprint_rows_consistent": q["footprint_rows_consistent"], "footprint_totals_consistent": q["footprint_totals_consistent"],
        "lookback_ready": q["lookback_ready"], "m1_ok": q["m1_valid"], "ohlc_match": q["m1_m5_ohlc_match"],
        "volume_match": q["m1_m5_volume_match"], "science_eligible": q["science_eligible"],
        "fp_rows_sent": d["sent_rows"], "fp_rows_total": d["total_rows"],
        "fp_chart_volume_pairs": vol["confrontabile"], "fp_chart_volume_equal": bool(vol["uguali"]),
        "delta_fp_pairs": fp["confrontabile"], "delta_fp_equal": bool(fp["uguali"]), "delta_fp_sign_equal": fp["segno"] == "UGUALE",
        "delta_cvd_pairs": cv["confrontabile"], "delta_cvd_equal": bool(cv["uguali"]), "delta_cvd_sign_equal": cv["segno"] == "UGUALE"})


def summary(path, times) -> dict:
    book, decisions, ignored = load([path], times)
    counts, kinds, cohort, status, avail, links = Counter(), Counter(), Counter(), Counter(), Counter(), Counter()
    table = {k: {"qualita": Counter(), "esito": Counter(), "categoria": Counter(), "motivi": Counter()} for k in FEATURES}
    for eid, arrivals in book.events.items():
        card = book.assess(eid, decisions.get(eid))
        avail[card.availability] += 1
        if card.source:
            first = next(a for a in arrivals if a.raw is not None and a.sha256 == card.source["payload_sha256"])
            env = book._env(first)
            counts.update({k: int(v) for k, v in d004_counts(env).items()})
            kinds[str(env["chart"]["volume_type"])] += 1
            cohort[env["snapshot"]["symbol"]] += 1
            status[env["footprint_detail"]["status"]] += 1
            links[card.sequence["legame"]] += 1
        for k, f in card.features.items():
            d = f.to_dict()
            for x in ("qualita", "esito", "categoria"):
                table[k][x][d[x]] += 1
            table[k]["motivi"].update(d["motivi"])
    return {"sha256": hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest(), "messaggi": dict(book.count),
            "record_ignorati": dict(ignored), "errori": dict(Counter(e["codice"] for e in book.errors)),
            "barre_con_versioni_diverse": sum(len({a.stable for a in v}) > 1 for v in book.events.values()),
            "simboli": dict(cohort), "volume_type": dict(kinds), "footprint_status": dict(status), "legami": dict(links),
            "disponibilita": dict(avail), "conteggi": dict(counts), "feature": table}


def against(rep, expected) -> tuple[str, dict]:
    want = next((c for c in expected["campaigns"] if c["sha256"] == rep["sha256"]), None)
    if want is None:
        return "FILE_NON_ATTESO", {}
    diff = {k: {"atteso": want["counts"].get(k, 0), "ottenuto": rep["conteggi"].get(k, 0)}
            for k in want["counts"].keys() | rep["conteggi"].keys() if want["counts"].get(k, 0) != rep["conteggi"].get(k, 0)}
    for a, b in (("cohort", "simboli"), ("volume_type", "volume_type"), ("footprint_status", "footprint_status")):
        if want[a] != rep[b]:
            diff[a] = {"atteso": want[a], "ottenuto": rep[b]}
    return ("DIVERSO" if diff else "COINCIDE"), diff


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="remura_provenance", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("schede", "riepilogo"):
        p = sub.add_parser(name)
        p.add_argument("files", nargs="+")
        p.add_argument("--orari")
        if name == "schede":
            p.add_argument("--valori", action="store_true", help="include i valori: la scheda contiene allora dati di mercato")
        else:
            p.add_argument("--atteso", help="D004-AGGREGATI.json")
    a = ap.parse_args(argv)
    try:
        return run(a)
    except (ValueError, OSError) as e:                        # orari o file illeggibili: nessuna scheda, mai un esito
        print(json.dumps({"errore": f"{type(e).__name__}: {e}"}, ensure_ascii=False), file=sys.stderr)
        return 3


def run(a) -> int:
    times, code = clock(a.orari) if a.orari else {}, 0
    if a.cmd == "schede":
        book, decisions, _ = load(a.files, times, True)             # un solo registro: le esportazioni possono sovrapporsi
        for eid in book.events:
            print(json.dumps(book.assess(eid, decisions.get(eid)).to_dict(a.valori), ensure_ascii=False, allow_nan=False, default=_row))
        for e in book.errors:
            print(json.dumps({"schema": "remura.provenance.errore.v1", **e}, ensure_ascii=False))
        return int(bool(book.errors) or bool(book.count["versioni_diverse"]))
    expected = json.loads(pathlib.Path(a.atteso).read_text(encoding="utf-8")) if a.atteso else None
    reports = []
    for path in a.files:
        rep = summary(path, times)
        code = max(code, int(bool(rep["errori"]) or rep["barre_con_versioni_diverse"] > 0))
        if expected:
            rep["confronto_D004"], rep["differenze_D004"] = against(rep, expected)
            code = 1 if code == 1 or rep["confronto_D004"] == "DIVERSO" else 2 if rep["confronto_D004"] == "FILE_NON_ATTESO" else code
        reports.append(rep)
    print(json.dumps(reports, ensure_ascii=False, indent=1))
    return code


def _row(x):
    """Riga footprint, solo con --valori. NaN diventa null."""
    return [None if v != v else v for v in (x.lo, x.hi, x.buy, x.sell, x.delta, x.total, x.buy_imb, x.sell_imb)]


if __name__ == "__main__":
    sys.exit(main())
