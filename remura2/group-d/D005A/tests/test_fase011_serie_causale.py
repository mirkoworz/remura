"""FASE 011, limite A6: raggruppamento point-in-time con series_as_of. series() resta retrospettiva."""
from collections import Counter
import random

import pytest

from provenance import wires
from remura_core.envelope_v3 import loads
from remura_provenance import Ledger
from test_data_provenance import book_of, clean, ladder, patch
from test_differential import SOURCE, XAG
from test_fase010_regressions import reissue, sent
from test_parity_adversarial import edit
from test_parity_provenance import futures

NAMES = ("volume.chart", "footprint.total", "cvd.segment_cvd", "cvd.daily_cvd")


@pytest.fixture(scope="module")
def msgs():
    bars = clean()
    for b in bars:
        b.footprint = ladder(b)
    return wires(SOURCE, bars, XAG)


@pytest.fixture(scope="module")
def rolls():
    return [patch(m, chart__volume_type="base") for m in futures(simple=False, switch=(20, 40), n=55)]


def shape(groups):
    return [(len(g.points), g.reason, g.certain) for g in groups]


def flat(groups):
    return [(g.key, g.reason, g.certain, g.points) for g in groups]


# ---- il controesempio A6 -----------------------------------------------------------------------------------
def a6(rolls):
    book, when = book_of(rolls[10:12] + rolls[13:15])
    return book, when, max(when.values()), patch(rolls[12], chart__futures_live_roll_epoch=1)


def test_a6_future_delivery_does_not_move_boundaries(rolls):
    book, when, last, late = a6(rolls)
    before = flat(book.series_as_of("volume.chart", last, when))
    assert [len(g[3]) for g in before] == [4] and sorted(map(len, book.series("volume.chart", when).values())) == [4]
    book.add(late, last + 1000)
    assert flat(book.series_as_of("volume.chart", last, when)) == before
    assert flat(book.series_as_of("volume.chart", last)) == flat(book.series_as_of("volume.chart", last, when))
    # l'analisi retrospettiva conserva la sua semantica
    assert sorted(map(len, book.series("volume.chart", when).values())) == [2, 2]
    assert book.series_retrospective("volume.chart", when) == book.series("volume.chart", when)
    # quando il cutoff supera la ricezione, la divisione c'e' ed e' provata
    after = book.series_as_of("volume.chart", last + 1000, when)
    assert [(n, certain) for n, _, certain in shape(after)] == [(2, True), (2, True)]
    assert after[1].reason in ("SCRIPT_RIPARTITO", "EPOCA_ROLLOVER_DIVERSA")


def test_a6_undated_delivery_can_only_divide_with_a_declared_doubt(rolls):
    book, when, last, late = a6(rolls)
    book.add(late, None)
    got = shape(book.series_as_of("volume.chart", last, when))
    assert [x[0] for x in got] == [2, 2] and [x[2] for x in got] == [True, False]


def test_undated_or_late_bar_never_fills_a_gap(msgs):
    for receipt in (None, 10 ** 13):
        book, when = book_of(msgs[10:15] + msgs[16:20])
        last = max(when.values())
        want = [flat(book.series_as_of(k, last, when)) for k in NAMES]
        assert [len(g[3]) for g in want[0]] == [9] and [len(g[3]) for g in want[2]] == [5, 4]
        book.add(msgs[15], receipt)
        assert [flat(book.series_as_of(k, last, when)) for k in NAMES] == want


# ---- argomenti ------------------------------------------------------------------------------------------------
def test_cutoff_and_decisions_are_explicit(msgs):
    book, when = book_of(msgs[:4])
    last = max(when.values())
    for bad in (None, 0, True, 1.5):
        with pytest.raises(ValueError):
            book.series_as_of("volume.chart", bad)
    for bad in ({**when, "x": last + 1}, {**when, "x": None}):
        with pytest.raises(ValueError):
            book.series_as_of("volume.chart", last, bad)
    with pytest.raises(KeyError):
        book.series_as_of("volume.aggressor", last)
    assert book.series_as_of("volume.chart", last, {}) == [] and book.series_as_of("volume.chart", 1) == []


def test_common_cutoff_is_not_the_same_as_own_decisions(msgs):
    """Una versione diversa arrivata fra decisione e cutoff: il punto deciso prima resta, quello giudicato ora no."""
    book, when = book_of(msgs[:6])
    ids, last = list(when), max(when.values()) + 10
    book.add(edit(msgs[2], "chart.volume", lambda v: v + 1), last - 5)
    own, common = book.series_as_of("volume.chart", last, when), book.series_as_of("volume.chart", last)
    assert shape(own) == [(3, "INIZIO", True), (3, "PRECEDENTE_IN_CONFLITTO", True)]
    assert shape(common) == [(2, "INIZIO", True), (3, "PRECEDENTE_IN_CONFLITTO", True)]
    assert shape(book.series_as_of("volume.chart", when[ids[5]], when)) == [(6, "INIZIO", True)]


def test_bars_without_a_decision_only_divide(rolls):
    book, when = book_of(rolls[15:25])                       # rollover alla barra 20
    ids, last = list(when), max(when.values())
    some = {k: v for k, v in when.items() if k not in ids[5:7]}
    got = book.series_as_of("volume.chart", last, some)
    assert [(len(g.points), g.reason) for g in got] == [(5, "INIZIO"), (3, "CONTRATTO_DIVERSO")]
    got = book.series_as_of("volume.chart", last, when)      # la barra del rollover e' esclusa
    assert [len(g.points) for g in got] == [5, 4]


# ---- cumulati ------------------------------------------------------------------------------------------------------
def test_cumulative_values_need_a_proven_neighbour(msgs):
    book, when = Ledger(), {}
    for i, m in enumerate(msgs[10:20]):
        when[book.add(m, None if i == 5 else sent(m) + 1)] = sent(m) + 2
    last = max(when.values())
    assert [x[0] for x in shape(book.series_as_of("cvd.segment_cvd", last, when))] == [5, 4]
    assert [x[0] for x in shape(book.series_as_of("volume.chart", last, when))] == [9]


def test_segments_and_days_are_separate():
    from faults import hostile
    bars = hostile(3, days=2, rate=0, realtime=1.0)[:320]
    bars[100].h += .01                                        # interrompe segmento e giorno
    book, when = book_of(wires(SOURCE, bars, XAG))
    last = max(when.values())
    seg, day = (book.series_as_of(k, last, when) for k in ("cvd.segment_cvd", "cvd.daily_cvd"))
    by_close = {a[0].close_ms: book._env(a[0])["cvd"] for a in book.events.values()}
    assert len(seg) >= 3 and all(len({by_close[t]["segment_id"] for t, _ in g.points}) == 1 for g in seg)
    assert len(day) == 2 and all(len({by_close[t]["day_key_ms"] for t, _ in g.points}) == 1 for g in day)


# ---- proprieta' generali --------------------------------------------------------------------------------------------
def mixture(source, rng, undated=.2):
    """Consegne con buchi, ritardi, copie, versioni diverse, epoche e coorti alterate, ricezioni ignote."""
    items = []
    for m in source:
        if rng.random() < .1:
            continue
        x = rng.random()
        base = patch(m, chart__futures_live_roll_epoch=1) if x < .06 else patch(m, configuration__fp_ticks=25) if x < .12 else m
        for v in [base] + [edit(m, "chart.volume", lambda v: v + 1)] * (rng.random() < .12) + [reissue(m, 40_000)] * (rng.random() < .15):
            items.append((v, None if rng.random() < undated else sent(v) + rng.choice((1, 50, 400_000, 1_500_000))))
    rng.shuffle(items)
    return items


def ledger(items):
    book = Ledger()
    for x in items:
        book.add(*x)
    return book


@pytest.mark.parametrize("seed", range(4))
def test_nothing_after_the_cutoff_matters(msgs, rolls, seed):
    """Con tutto il registro, o cancellando le consegne datate dopo il cutoff: stesso risultato. Anche rimescolando."""
    rng, seen = random.Random(seed), Counter()
    items = mixture(msgs[5:30] if seed % 2 else rolls[8:33], rng)
    full, closes = ledger(items), sorted({loads(m)["snapshot"]["bar_close_ms"] for m, _ in items})
    for _ in range(12):
        t = rng.choice(closes) + rng.randint(1, 1_600_000)
        kept = [x for x in items if x[1] is None or x[1] <= t]
        rng.shuffle(kept)
        past = ledger(kept)
        decisions = {e: min(t, a[0].close_ms + rng.choice((500, 500_000))) for e, a in full.events.items() if rng.random() < .8 and a[0].close_ms < t}
        for name in NAMES:
            for d in (None, decisions):
                a, b = flat(full.series_as_of(name, t, d)), flat(past.series_as_of(name, t, d))
                assert a == b
                seen.update(f"{r}|{c}" for _, r, c, _ in a)
    assert sum(k.endswith("True") for k in seen) >= 2


@pytest.mark.parametrize("seed", range(4))
def test_undated_deliveries_never_add_or_merge(msgs, rolls, seed):
    """Aggiungere consegne senza data puo' togliere punti o dividere. Mai ammettere, unire o cambiare un valore."""
    rng = random.Random(100 + seed)
    source = msgs[5:30] if seed % 2 else rolls[8:33]
    dated = mixture(source, rng, undated=0)
    extra = [(m, None) for m, _ in mixture(source, rng, undated=1)]
    a, b = ledger(dated), ledger(dated + extra)
    for t in (max(r for _, r in dated), sorted(r for _, r in dated)[len(dated) // 2]):
        for name in NAMES:
            x, y = a.series_as_of(name, t), b.series_as_of(name, t)
            home = {p: i for i, g in enumerate(x) for p in [(g.key, *q) for q in g.points]}
            for g in y:
                where = {home[(g.key, *p)] for p in g.points}    # KeyError: punto comparso dal nulla
                assert len(where) == 1


def test_interleaved_streams(msgs, rolls):
    book, when = book_of([m for p in zip(msgs[:12], rolls[:12]) for m in p])
    last = max(when.values())
    assert [len(g.points) for g in book.series_as_of("volume.chart", last, when)] == [12, 12]
