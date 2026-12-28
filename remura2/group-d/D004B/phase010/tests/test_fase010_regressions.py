"""FASE 010. Controesempi A1-A5 della revisione indipendente D.004B e loro varianti.

test_a1_..a5_   falliscono sulla FASE 009 e passano ora
test_ok_        protezioni contro il rimedio eccessivo: passano su entrambe
Messaggi SINTETICI, stessi generatori di test_data_provenance."""
from collections import Counter
import json
import random

import pytest

from faults import hostile
from provenance import open_scope, wires
from remura_core.envelope_v3 import digest, loads
from remura_provenance import FEATURES, Ledger, incompatibilities
from remura_provenance import features as fx
from test_data_provenance import book_of, card, clean, ladder, patch, verdicts, why
from test_differential import GC, SOURCE, XAG
from test_parity_adversarial import edit
from test_parity_provenance import futures

OTHERS = [k for k in FEATURES if not k.startswith("cvd.")]
EVENTS = dict(cvd_minCvdDiff=0.0, cvd_minPriceTicks=1)


@pytest.fixture(scope="module")
def msgs():
    bars = clean()
    for b in bars:
        b.footprint = ladder(b)
    return wires(SOURCE, bars, XAG)


def sent(text):
    return loads(text)["snapshot"]["sent_clock_ms"]


def cvd(text):
    return loads(text)["cvd"]


def after(old, new, receipt=100, decision=500, old_receipt=100):
    """Scheda di new; old e' la barra precedente, con la sua ricezione (None: ignota)."""
    book, t = Ledger(), sent(new)
    book.add(old, None if old_receipt is None else sent(old) + old_receipt)
    return book.assess(book.add(new, t + receipt), t + decision)


# ---- A1: cumulato del giorno ----------------------------------------------------------------------------
@pytest.mark.parametrize("step", [100_000, -100_000, 1])
def test_a1_daily_does_not_follow_the_previous_bar(msgs, step):
    c = after(msgs[39], edit(msgs[40], "cvd.daily_cvd", lambda v: v + step))
    assert c.features["cvd.daily_cvd"].verdict == "ESCLUSA" and "CVD_GIORNO_INCOERENTE" in why(c, "cvd.daily_cvd")
    assert verdicts(c, [k for k in FEATURES if k != "cvd.daily_cvd"]) == {"AMMESSA"}         # solo la feature sbagliata


def test_a1_first_bar_of_the_day_equals_its_delta(msgs):
    """Verificabile dal solo messaggio, senza precedente."""
    first = msgs[0]
    assert cvd(first)["day_valid"] and cvd(first)["segment_bars"] == 1 and card(first).features["cvd.daily_cvd"].verdict == "AMMESSA"
    c = card(edit(first, "cvd.daily_cvd", lambda v: v + 5))
    assert "CVD_GIORNO_INCOERENTE" in why(c, "cvd.daily_cvd") and verdicts(c, OTHERS) == {"AMMESSA"}


def broken_day():
    bars = clean(40)
    bars[20].h += .01                                    # invalida la barra 20: il giorno non puo' piu' tornare valido
    return wires(SOURCE, bars, XAG)


@pytest.mark.parametrize("alone", [True, False])
def test_a1_day_cannot_become_valid_again(alone):
    out = broken_day()
    assert not cvd(out[30])["day_valid"]
    back = patch(out[30], cvd__day_valid=True, cvd__daily_cvd=cvd(out[30])["segment_cvd"])
    c = card(back) if alone else after(out[29], back)
    assert "CVD_GIORNO_INCOERENTE" in why(c, "cvd.daily_cvd") and c.features["cvd.segment_cvd"].verdict == "AMMESSA"


def test_a1_day_cannot_be_lost_without_a_reason(msgs):
    c = card(patch(msgs[40], cvd__day_valid=False, cvd__daily_cvd=None))
    assert "CVD_GIORNO_INCOERENTE" in why(c, "cvd.daily_cvd")


def test_a1_validity_must_agree_with_the_previous_bar(msgs):
    c = after(patch(msgs[39], cvd__day_valid=False, cvd__daily_cvd=None), msgs[40])
    assert "CVD_GIORNO_INCOERENTE" in why(c, "cvd.daily_cvd") and c.features["cvd.segment_cvd"].verdict == "AMMESSA"


def test_a1_unattested_previous_bar_is_not_proof(msgs):
    bad = edit(msgs[40], "cvd.daily_cvd", lambda v: v + 100_000)
    c = after(msgs[39], bad, old_receipt=None)
    assert c.features["cvd.daily_cvd"].verdict == "ASTENSIONE" and "CVD_GIORNO_FORSE_INCOERENTE" in why(c, "cvd.daily_cvd")


def test_ok_daily_without_previous_bar_is_unverified_not_wrong(msgs):
    c = card(edit(msgs[40], "cvd.daily_cvd", lambda v: v + 100_000))
    assert "CVD_PRECEDENTE_NON_RICEVUTA" in why(c, "cvd.daily_cvd") and "CVD_GIORNO_INCOERENTE" not in why(c, "cvd.daily_cvd")


# ---- A2: orari dei pivot --------------------------------------------------------------------------------------
def test_a2_reviewer_case(msgs):
    s = loads(msgs[40])["snapshot"]
    c = after(msgs[39], patch(msgs[40], cvd__price_bull=True, cvd__cvd_bull=True, cvd__pivot_close_ms=s["bar_close_ms"] + 300_000))
    assert c.features["cvd.divergences"].verdict == "ESCLUSA" and "CVD_PIVOT_INCOERENTE" in why(c, "cvd.divergences")
    assert verdicts(c, [k for k in FEATURES if k != "cvd.divergences"]) == {"AMMESSA"}


@pytest.fixture(scope="module")
def events():
    """(messaggio, 'low' o 'high') con una divergenza vera."""
    out = []
    for m in wires(SOURCE, hostile(3, days=3, rate=0, realtime=1.0), XAG, EVENTS):
        q = loads(m)["cvd_quality"]
        sides = [k for k in ("low", "high") if q[k + "_old_close_ms"] is not None]
        if len(sides) == 1:
            out.append((m, sides[0]))
    assert len(out) > 10
    return out


@pytest.mark.parametrize("bars", [1, -1, 2, 5, -200])
def test_a2_confirmation_distance_is_exact(events, bars):
    for m, _ in events[:4]:
        assert card(m).features["cvd.divergences"].verdict == "AMMESSA"
        c = card(edit(m, "cvd.pivot_close_ms", lambda v: v + bars * 300_000))
        assert "CVD_PIVOT_INCOERENTE" in why(c, "cvd.divergences") and verdicts(c, fx.VOLUMES + fx.DELTAS + fx.CVDS[:3]) == {"AMMESSA"}


def test_a2_old_pivot(events):
    """Il pivot vecchio deve stare sulla griglia, alla giusta distanza e dentro lo stesso segmento."""
    for m, side in events[:6]:
        env = loads(m)
        pivot, k, n = env["cvd"]["pivot_close_ms"], env["configuration"], env["cvd"]["segment_bars"]
        path = f"cvd_quality.{side}_old_close_ms"
        for value in (None, pivot, pivot + 300_000, pivot - (k["cvd_min_distance"] - 1) * 300_000,
                      pivot - (k["cvd_max_distance"] + 1) * 300_000, pivot - (n - k["cvd_right"] - k["cvd_warmup"] + 1) * 300_000):
            assert "CVD_PIVOT_INCOERENTE" in why(card(edit(m, path, lambda _: value)), "cvd.divergences"), value
        assert "CVD_PIVOT_INCOERENTE" in why(card(edit(m, path, lambda v: v - 1)), "cvd.divergences")            # fuori griglia
        other = f"cvd_quality.{'high' if side == 'low' else 'low'}_old_close_ms"
        assert "CVD_PIVOT_INCOERENTE" in why(card(edit(m, other, lambda _: pivot - 1_500_000)), "cvd.divergences")


# ---- A3: precedente non attestata ----------------------------------------------------------------------------------
def shifted(text):
    return edit(text, "cvd.segment_cvd", lambda v: v + 10_000)


def test_a3_unknown_receipt_gives_doubt_not_certainty(msgs):
    c = after(shifted(msgs[39]), msgs[40], old_receipt=None)
    assert c.features["cvd.segment_cvd"].verdict == "ASTENSIONE" and "CVD_SEGMENTO_FORSE_INCOERENTE" in why(c, "cvd.segment_cvd")
    assert c.sequence["precedente_attestata"] is False and verdicts(c, OTHERS) == {"AMMESSA"}


def test_a3_consistent_but_unattested_is_declared(msgs):
    c = after(msgs[39], msgs[40], old_receipt=None)
    assert "CVD_PRECEDENTE_NON_ATTESTATA" in why(c, "cvd.segment_cvd") and c.features["cvd.segment_cvd"].verdict == "AMMESSA"
    c = after(msgs[39], msgs[40])
    assert c.sequence["precedente_attestata"] is True and "CVD_PRECEDENTE_NON_ATTESTATA" not in why(c, "cvd.segment_cvd")


def test_a3_previous_bar_with_impossible_clocks(msgs):
    c = after(shifted(msgs[39]), msgs[40], old_receipt=-50)                   # ricevuta prima dell'invio
    assert c.features["cvd.segment_cvd"].verdict == "ASTENSIONE" and c.sequence["precedente_attestata"] is False


def test_a3_previous_bar_in_conflict(msgs):
    def judge(*versions):
        book, t = Ledger(), sent(msgs[40])
        for i, v in enumerate(versions):
            book.add(v, sent(msgs[39]) + 100 + i)
        return book.assess(book.add(msgs[40], t + 100), t + 500)
    c = judge(msgs[39], shifted(msgs[39]))                                    # una delle due torna: solo un limite
    assert c.sequence["legame"] == "PRECEDENTE_IN_CONFLITTO" and "CVD_PRECEDENTE_NON_ATTESTATA" in why(c, "cvd.segment_cvd")
    assert c.features["cvd.segment_cvd"].verdict == "AMMESSA"
    c = judge(shifted(msgs[39]), shifted(shifted(msgs[39])))                  # nessuna torna: dubbio, non certezza
    assert c.features["cvd.segment_cvd"].verdict == "ASTENSIONE" and verdicts(c, OTHERS) == {"AMMESSA"}


def test_a3_cumulative_series_do_not_cross_an_undated_bar(msgs):
    book, when = Ledger(), {}
    for i, m in enumerate(msgs[10:20]):
        when[book.add(m, None if i == 5 else sent(m) + 1)] = sent(m) + 2
    assert [len(v) for v in book.series("cvd.segment_cvd", when).values()] == [5, 4]
    assert [len(v) for v in book.series("volume.chart", when).values()] == [9]


def test_ok_attested_contradiction_still_excludes(msgs):
    c = after(shifted(msgs[39]), msgs[40])
    assert c.features["cvd.segment_cvd"].verdict == "ESCLUSA" and "CVD_SEGMENTO_INCOERENTE" in why(c, "cvd.segment_cvd")


def test_ok_previous_bar_from_the_future_is_ignored(msgs):
    c = after(shifted(msgs[39]), msgs[40], old_receipt=900_000)
    assert c.sequence["legame"] == "INIZIO" and c.features["cvd.segment_cvd"].verdict == "AMMESSA"


# ---- A4: invarianza rispetto alle consegne successive -------------------------------------------------------------------
def frozen(book, eid, t):
    x = book.assess(eid, t).to_dict(True)
    x.pop("dopo_la_decisione")
    return json.dumps(x, default=str)


def reissue(text, ms):
    """Stesso contenuto, orologio di invio diverso."""
    return edit(edit(text, "snapshot.sent_clock_ms", lambda v: v + ms), "snapshot.quality.freshness_ms", lambda v: v + ms)


@pytest.mark.parametrize("late", [lambda m: m, lambda m: reissue(m, 90_000)])
def test_a4_later_copy_cannot_date_an_unknown_delivery(msgs, late):
    m, book = msgs[40], Ledger()
    t = sent(m)
    eid = book.add(m, None)
    before = frozen(book, eid, t + 500)
    book.add(late(m), t + 100_000)
    assert frozen(book, eid, t + 500) == before and book.assess(eid, t + 500).availability == "NON_VERIFICATA"
    c = book.assess(eid, t + 100_000)                                         # la copia datata prova la disponibilita' da qui
    assert c.availability == "DISPONIBILE" and c.receipt_ms == t + 100_000 and c.features["volume.chart"].verdict == "AMMESSA"


def test_a4_registration_order_does_not_matter(msgs):
    m, rng = msgs[40], random.Random(4)
    t = sent(m)
    undated = [m, reissue(m, 700)]                                            # nessuna data: vince l'invio piu' vecchio, non il primo registrato
    for texts in (undated, undated[::-1]):
        book = Ledger()
        for x in texts:
            eid = book.add(x)
        assert book.assess(eid, t + 5000).source["payload_sha256"] == digest(m)
    other = edit(m, "chart.volume", lambda v: v + 1)
    items = [(m, None), (m, t + 100_000), (reissue(m, 700), t + 50_000), (reissue(m, 900), None), (other, None), (other, t + 200_000)]
    seen = {k: set() for k in (300, 60_000, 150_000, 300_000)}
    for _ in range(12):
        rng.shuffle(items)
        book = Ledger()
        for x in items:
            eid = book.add(*x)
        for k in seen:
            seen[k].add(frozen(book, eid, t + k))
    assert {k: len(v) for k, v in seen.items()} == dict.fromkeys(seen, 1)


def test_a4_undated_second_version_is_a_possible_conflict(msgs):
    m, book = msgs[40], Ledger()
    t = sent(m)
    eid = book.add(m, t + 100)
    book.add(edit(m, "chart.volume", lambda v: v + 1), None)
    c = book.assess(eid, t + 500)
    assert c.source["payload_sha256"] == digest(m) and verdicts(c, FEATURES) == {"ASTENSIONE"}
    assert "VERSIONI_FORSE_IN_CONFLITTO" in why(c, "volume.chart")
    book.add(edit(m, "chart.volume", lambda v: v + 1), t + 400)               # ora e' provato che c'erano entrambe
    assert verdicts(book.assess(eid, t + 500), FEATURES) == {"ESCLUSA"}
    assert verdicts(book.assess(eid, t + 300), FEATURES) == {"ASTENSIONE"}


def test_a4_every_card_ignores_later_deliveries(msgs):
    """Proprieta' generale, anche con ricezioni ignote: aggiungere consegne successive a t non cambia la scheda a t."""
    rng, items = random.Random(10), []
    for m in msgs[10:36]:
        for v in [m] + [edit(m, "chart.volume", lambda v: v + 1)] * (rng.random() < .25) + [reissue(m, 40_000)] * (rng.random() < .4) \
                + [m] * (rng.random() < .5):
            items.append((v, None if rng.random() < .35 else sent(v) + rng.choice((50, 400_000, 900_000))))
    rng.shuffle(items)
    full = Ledger()
    for x in items:
        full.add(*x)
    states = Counter()
    for eid, arrivals in full.events.items():
        for _ in range(4):
            t = arrivals[0].close_ms + rng.randint(1, 1_300_000)
            past = Ledger()
            for x, r in items:
                if r is None or r <= t:
                    past.add(x, r)
            state = full.assess(eid, t).availability
            states[state] += 1
            if eid in past.events:
                assert frozen(full, eid, t) == frozen(past, eid, t)
            else:
                assert state == "NON_DISPONIBILE"
    assert min(states[k] for k in ("DISPONIBILE", "NON_VERIFICATA", "NON_DISPONIBILE")) >= 5


# ---- A5: epoche di rollover --------------------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def rolls():
    """Due rollover alle barre 20 e 40, tipo di volume riconosciuto."""
    return [patch(m, chart__volume_type="base") for m in futures(simple=False, switch=(20, 40), n=55)]


def hidden(rolls, epochs):
    """Cinque barre prima, cinque dopo: stesso contratto, epoche date per la seconda meta'."""
    name = loads(rolls[19])["chart"]["futures_current_contract"]
    return rolls[15:20] + [patch(m, chart__futures_current_contract=name, chart__futures_live_roll_epoch=epochs) for m in rolls[41:46]]


@pytest.mark.parametrize("names", ["volume.chart", "footprint.total", "delta.intrabar"])
def test_a5_same_contract_other_epoch(rolls, names):
    book, when = book_of(hidden(rolls, 2))
    cards = [book.assess(e, when[e]) for e in when]
    assert len({c.source["coorte"] for c in cards}) == 1 and cards[5].sequence["legame"] == "EPOCA_ROLLOVER_DIVERSA"
    if names != "footprint.total":
        assert [len(v) for v in book.series(names, when).values()] == [5, 5]
    assert incompatibilities(cards[0], names, cards[7], names) == ["EPOCA_ROLLOVER"]


def test_a5_epoch_going_back_is_a_restart(rolls):
    out = [patch(m, chart__futures_live_roll_epoch=3) for m in rolls[10:14]] + rolls[14:18]
    book, when = book_of(out)
    assert [book.assess(e, when[e]).sequence["legame"] for e in when][4] == "SCRIPT_RIPARTITO"
    assert [len(v) for v in book.series("volume.chart", when).values()] == [4, 4]


def test_a5_unknown_epoch_is_never_merged(rolls):
    out = [patch(m, chart__futures_live_roll_epoch=None) for m in rolls[10:14]] + rolls[14:18]
    book, when = book_of(out)
    a, b = (book.assess(e, when[e]) for e in list(when)[:2])
    assert a.features["volume.chart"].verdict == "ASTENSIONE" and "EPOCA_ROLLOVER_SCONOSCIUTA" in why(a, "volume.chart")
    assert "EPOCA_ROLLOVER" in incompatibilities(a, "volume.chart", b, "volume.chart")
    assert [len(v) for v in book.series("volume.chart", when).values()] == [4]
    assert [len(v) for v in book.series("volume.chart", when, ("AMMESSA", "ASTENSIONE")).values()] == [1, 1, 1, 1, 4]


def test_a5_neighbour_unseen_at_decision_time_still_splits(rolls):
    """La barra di mezzo e' arrivata tardi: il legame noto allora la salta, la serie no."""
    out = rolls[15:17] + [patch(rolls[17], chart__futures_live_roll_epoch=1)] + rolls[18:20]
    book, when = Ledger(), {}
    for i, m in enumerate(out):
        late = 2_000_000 if i == 2 else 1
        when[book.add(m, sent(m) + late)] = sent(m) + late + 1
    assert [len(v) for v in book.series("volume.chart", when).values()] == [2, 1, 2]


def test_ok_no_epoch_needed_outside_continuous_futures(msgs):
    book, when = book_of(msgs[:20])
    assert loads(msgs[0])["chart"]["futures_live_roll_epoch"] is None
    assert [len(v) for v in book.series("volume.chart", when).values()] == [20]


# ---- nessun rimedio eccessivo ---------------------------------------------------------------------------------------------------
CASES = [(XAG, {}, dict(rate=.05)), (XAG, EVENTS, dict(rate=.01)),
         (XAG, dict(EVENTS, cvd_leftBars=7, cvd_rightBars=3, cvd_warmupBars=6, cvd_maxDistance=20), dict(rate=0, vscale=.0137)),
         (GC, dict(EVENTS, cvd_leftBars=1, cvd_rightBars=1, cvd_warmupBars=6, cvd_minDistance=1), dict(rate=.02, contracts=True, tick=.1, sigma=.5))]


@pytest.mark.parametrize("inst,inputs,data", CASES)
def test_ok_the_source_never_breaks_the_new_rules(inst, inputs, data):
    """Sorgente eseguito con guasti, configurazioni, volumi frazionari e future: nessun falso allarme."""
    book, seen = Ledger(), Counter()
    for m in wires(open_scope(SOURCE), hostile(4, days=4, realtime=1.0, **data), inst, inputs, per_bar_contract=inst is GC):
        c = book.assess(book.add(m, sent(m) + 1), sent(m) + 2)
        for k in fx.CVDS:
            seen.update(c.features[k].reasons + c.features[k].timing)
        seen["giorni"] += c.features["cvd.daily_cvd"].value is not None
        seen["eventi"] += bool(c.features["cvd.divergences"].value)
    assert not [k for k in seen if "INCOERENTE" in k or k == "EPOCA_ROLLOVER_SCONOSCIUTA"]
    assert seen["giorni"] > 30 and (seen["eventi"] > 20 or not inputs)
