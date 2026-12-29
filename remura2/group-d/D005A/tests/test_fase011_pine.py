"""FASE 011: candidato Pine D005A. Uscita identica byte per byte alla RC3.5, reversibile, senza vie verso il webhook.

Tutto gira nell'esecutore LOCALE: prova l'equivalenza del testo, non le prestazioni in TradingView."""
from collections import Counter
from dataclasses import replace
import hashlib
import json
import pathlib
import random
import re
import sys

import pytest

BASE = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE / "pine" / "d005a"))

import benchmark as bm                                                                        # noqa: E402
import costruisci as build                                                                    # noqa: E402
from faults import hostile                                                                    # noqa: E402
from pine_exec.compiler import NAMESPACES, BUILTIN_SERIES, FREE_FUNCS                          # noqa: E402
from remura_core import Footprint, FootprintRow                                               # noqa: E402
from remura_core.envelope_v3 import payload_text, loads                                       # noqa: E402

OLD, NEW = build.source(), build.optimized()
NAN = float("nan")


def rows_of(values):
    rows = [FootprintRow(*v) for v in values]
    fp = Footprint(1.0, 1.0, 0.0, 2.0, *((rows[0],) * 3 if rows else (None,) * 3), rows)
    return lambda bar: fp


def meta(logs):
    return json.loads(next(x for x in logs if x.startswith("R160|META|"))[10:])


# ---- costruzione e reversibilita' --------------------------------------------------------------------------
def test_candidate_is_rc35_plus_the_listed_changes_and_can_go_back():
    assert hashlib.sha256(build.SOURCE.read_bytes()).hexdigest() == build.SHA
    for path, raw in build.files().items():
        assert path.read_bytes() == raw, path.name
    back = build.revert(build.CANDIDATE.read_bytes().decode("utf-8").replace("\r\n", "\n"))
    assert hashlib.sha256(back.replace("\n", "\r\n").encode("utf-8")).hexdigest() == build.SHA
    for part in (build.PREFIX, build.LAZY_ROW, build.ISOLATION):                     # ciascuna parte si annulla da sola
        assert build.apply(build.apply(OLD, part), part, back=True) == OLD


def test_everything_before_the_codec_is_untouched():
    """I moduli scientifici stanno prima della sezione codec: a parte intestazione, titolo e webhook sono gli stessi."""
    a, b = (t[:t.index("tvCodecSamePrefix(string a")] for t in (build.apply(OLD, build.ISOLATION[:3]), build.candidate()))
    assert a == b
    assert NEW[:NEW.index("tvCodecSamePrefix(string a")] == OLD[:OLD.index("tvCodecSamePrefix(string a")]


def test_no_way_to_the_webhook():
    text = "\n".join(x.split("//")[0] for x in build.candidate().splitlines())
    assert not re.search(r"\balert\s*\(|\balertcondition\b|\bstrategy\b", text) and "input.bool(false, \"RC3.5 WEBHOOK" not in text
    for name in ("security_lower_tf", "footprint(", "requestVolumeDelta"):
        assert text.count(name) == "\n".join(x.split("//")[0] for x in OLD.splitlines()).count(name)
    fp = lambda bar: bm.ladder(bar.l, 20)                                                      # noqa: E731
    assert bm.emit(build.candidate(), fp, "webhook simulato") == []
    assert bm.emit(build.candidate(), fp, "QA") == bm.emit(OLD, fp, "QA") != []


def test_no_builtin_name_is_redeclared():
    """L'esecutore locale tollererebbe 'int na'; TradingView no."""
    reserved = {"na", *NAMESPACES, *BUILTIN_SERIES, *FREE_FUNCS}
    for text in (build.candidate(), build.bench()):
        found = set(re.findall(r"^\s*(?:var(?:ip)? )?(?:int|float|bool|string|array<\w+>|map<[\w,]+>|volume_row) (\w+) =", text, flags=re.M))
        assert not found & reserved and len(found) > 10


# ---- uscita identica -----------------------------------------------------------------------------------------------
@pytest.mark.parametrize("mode", bm.MODES)
@pytest.mark.parametrize("n", [0, 1, 2, 3, 5, 8, 13, 21, 128, 512, 1024, 2047, 2048, 2049])
def test_same_bytes_at_every_size(mode, n):
    for decimals in (0, 2, 9):
        fp = lambda bar: bm.ladder(bar.l, n, seed=n, decimals=decimals)                      # noqa: E731
        a, b = bm.emit(OLD, fp, mode), bm.emit(NEW, fp, mode)
        assert a == b and a
        if mode == "QA":
            assert meta(a)["total_rows"] == n


ODD = [NAN, 0.0, 1.0, -0.0, 1e-16, 0.1 + 0.2, 123456789.123456, 1e20, 1e63, 1e64, 1e70, 7.0, 2000.01, 2000.02]


def odd_rows(rng, n):
    pick = lambda: rng.choice(ODD if rng.random() < .3 else ODD[:9]) if rng.random() < .5 else round(rng.random() * 100, rng.choice((0, 1, 2, 12)))  # noqa: E731
    return [(pick(), pick(), pick(), pick(), pick(), pick(), rng.random() < .5, rng.random() < .5) for _ in range(n)]


@pytest.mark.parametrize("seed", range(3))
def test_same_bytes_with_odd_tokens(seed):
    """Assenti, zeri, 16 decimali, numeri oltre i 64 caratteri che fermano il ciclo."""
    rng, seen = random.Random(seed), Counter()
    for _ in range(40):
        fp = rows_of(odd_rows(rng, rng.choice((1, 2, 4, 9, 30, 200))))
        for mode in bm.MODES:
            a, b = bm.emit(OLD, fp, mode), bm.emit(NEW, fp, mode)
            assert a == b
            if mode == "QA":
                m = meta(a)
                seen[m["selected"]] += 1
                seen["fermato"] += m["actual_sent"] < m["total_rows"]
    assert seen["legacy"] and seen["stream-dict-prefix-v1"] and seen["fermato"]


def test_same_bytes_at_every_size_limit():
    """Il nucleo del messaggio viene allungato fino a esaurire e superare i 36000 caratteri."""
    seen = Counter()
    core = meta(bm.emit(OLD, lambda b: bm.ladder(b.l, 40)))["core_chars"]
    for room in (36000, 3000, 1500, 700, 560, 530, 514, 512, 511, 300, 170, 150, 100, 20, 1, 0, -1, -400):
        inst = replace(bm.XAG, basecurrency="X" * max(3, 36000 - room - core + 3)) if room < 36000 else bm.XAG
        for n in (0, 1, 40):
            fp = lambda bar: bm.ladder(bar.l, n)                                              # noqa: E731
            for mode in bm.MODES:
                a, b = bm.emit(OLD, fp, mode, inst), bm.emit(NEW, fp, mode, inst)
                assert a == b
                if mode == "QA":
                    seen[meta(a)["actual_status"]] += 1
                    wire = next(x for x in a if x.startswith("R160|WIRE|"))[10:]
                    assert len(wire) <= 36000 and meta(a)["wire_chars"] == len(wire)
    assert {"COMPLETE_ARRAY", "PARTIAL_SIZE_LIMIT", "EMPTY", "ENVELOPE_SIZE_LIMIT", "CORE_SIZE_LIMIT"} <= set(seen)


def loops(text=None):
    p = bm.script(text or build.bench(), {"rowsN": 12, "reps": 2})
    p.step(bm.bars(1)[0])
    g = p.main.__globals__
    return lambda n, limit, refs: tuple(g["f_" + k](p, p.G, n, limit, refs) for k in ("serOriginale", "serCandidata")), p


def test_every_budget_character_by_character():
    """Stessa scelta, stesse righe, stesso testo e stessi contatori per ogni spazio disponibile."""
    both, _ = loops()
    seen = Counter()
    for refs in (True, False):
        for limit in range(-3, 800):
            a, b = both(12, limit, refs)
            assert a == b, limit
            seen[a[5], a[4]] += 1
    assert {k[0] for k in seen} == {"none", "legacy", "stream-dict-prefix-v1"} and len(seen) > 12


def test_full_stream_and_scientific_variables():
    """Due giorni con guasti: stessi log e stesse variabili globali, barra per barra."""
    p, q = bm.script(OLD, {"tvQaLogMode": True}), bm.script(build.candidate(), {"tvQaLogMode": True})
    plain, bars, compared = (int, float, str, bool, type(None)), 0, set()
    for bar in hostile(5, days=2, rate=.05, fp=True):
        g, h = vars(p.step(bar)), vars(q.step(bar))
        assert p.logs == q.logs
        for x in p.logs:
            if x.startswith("R160|WIRE|"):
                loads(payload_text(x))
        p.logs.clear(), q.logs.clear()
        names = [k for k, v in g.items() if type(v) in plain]                         # esclusi solo gli oggetti grafici e le righe
        assert g.keys() == h.keys() and all(repr(g[k]) == repr(h[k]) for k in names)
        compared.update(names)
        bars += 1
    assert bars > 400 and len(compared) > 200


# ---- beneficio, in operazioni contate -----------------------------------------------------------------------------------
def test_operation_counts_go_down():
    for n in (128, 512, 2048):
        web, qa = bm.loop_operations(n, False, 28500), bm.loop_operations(n, True, 28500)
        cut = lambda x, k: 1 - x["serCandidata"].get(k, 0) / x["serOriginale"][k]                 # noqa: E731
        assert cut(web, "concatenazioni") > .4 and cut(web, "caratteri copiati") > .5 and cut(web, "str.tostring") > .2
        assert cut(web, "caratteri trattenuti in array") > .45 and cut(web, "str.length") > .45
        assert cut(qa, "concatenazioni") == cut(qa, "caratteri copiati") == 0 and cut(qa, "str.length") > .45
        for x in (web, qa):
            assert all(x["serCandidata"].get(k, 0) <= v for k, v in x["serOriginale"].items())


def test_known_cost_when_legacy_wins():
    """Con pochissime righe vince la codifica legacy e il candidato le rilegge: lavoro in piu', limitato."""
    wins = [n for n in range(1, 60) if meta(bm.emit(OLD, lambda b: bm.ladder(b.l, n)))["selected"] == "legacy"]
    assert wins and max(wins) <= 12
    x = bm.loop_operations(max(wins), True, 28500)
    assert x["serCandidata"]["str.tostring"] <= 2 * x["serOriginale"]["str.tostring"]


# ---- bench nativo ------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("n", bm.ROWS)
@pytest.mark.parametrize("refs", [True, False])
def test_native_bench_runs_and_finds_no_difference(n, refs):
    p = bm.script(build.BENCH.read_text(encoding="utf-8"), {"rowsN": n, "refRows": refs, "reps": 3})
    for b in bm.bars(5):
        p.step(b)
    row = json.loads(p.logs[0].removeprefix("D005A|BENCH|"))
    assert len(p.logs) == 1 and p.G.different == 0 == row["different"] and (row["rows"], row["ref"], row["reps"]) == (n, refs, 3)
    text = build.bench()
    assert not re.search(r"request\.|alert|strategy|webhook\w*\(", "\n".join(x.split("//")[0] for x in text.splitlines()))


BROKEN = [("+ 9 + (bi", "+ 8 + (bi"), ("(si ? 4 : 5)", "(si ? 5 : 4)"), ("lenF > 0 and lenF <= 64", "lenF > 0 and lenF <= 4"),
          ("for i = 0 to tvLegacyN - 1\n", "for i = 0 to math.max(0, tvLegacyN - 2)\n"), ("m >= 6 and", "m >= 7 and"),
          ("math.min(str.length(a), str.length(b))", "str.length(a)")]


@pytest.mark.parametrize("old,new", BROKEN)
def test_broken_candidates_are_noticed(old, new):
    text = build.candidate()
    assert text.count(old) == 1
    try:
        both, _ = loops(build.bench(text.replace(old, new)))
        same = all(a == b for refs in (True, False) for limit in range(0, 800) for a, b in [both(12, limit, refs)])
    except IndexError:                                       # indice oltre la fine: in Pine sarebbe un errore
        same = False
    fp = rows_of([(1234.5, 1234567.25, 1.0, 12.5, 123.0, 7.0, True, False), (123.0, 12345.5, 1234.5, 12.25, 1.5, 123456.0, False, True)] * 9)
    same = same and bm.emit(OLD, fp) == bm.emit(build.apply(text.replace(old, new), build.ISOLATION, back=True), fp)
    assert not same
