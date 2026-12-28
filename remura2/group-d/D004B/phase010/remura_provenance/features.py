"""Da un envelope GIA' VALIDATO alle singole feature. Nessun parser proprio.

Struttura, tipi, codec e conversione: remura_core.envelope_v3. Ricalcolo dei controlli dichiarati da
Pine: il motore congelato con la regola dei confronti osservata, una barra alla volta. Qui si decide
solo provenienza, unita' e ammissibilita'. Nessuna soglia nuova, nessun valore ricostruito.
"""
from __future__ import annotations

from remura_core import envelope_v3 as ev
from remura_core.compare_rule import ToleranceEngine
from remura_core.model import DELTA_EMULATED, DELTA_TV, Bar, Instrument

from .model import (API_OBSERVED, BASE, DECLARED, DERIVED, DERIVED_PROXY, DIRECTION_ESTIMATED, EMULATED, INHERITED, M_CVD,
                    M_DELTA, M_EMULATED, M_FOOTPRINT, M_VOLUME, NO_UNIT, NOT_CERTIFIED, PROVIDER_REPORTED, QUOTE, TICK,
                    UNKNOWN, Feature)

UNITS = {"tick": TICK, "base": BASE, "quote": QUOTE}
VOLUMES = ("volume.chart", "volume.m1_rows", "volume.m1_total")
DELTAS = ("delta.native_raw", "delta.intrabar", "delta.ratio")
CVDS = ("cvd.raw_delta", "cvd.trusted_delta", "cvd.segment_cvd", "cvd.daily_cvd", "cvd.divergences")
FP_TOTALS = ("footprint.total", "footprint.buy", "footprint.sell", "footprint.delta", "footprint.delta_pct")
FP_LEVELS = ("footprint.poc", "footprint.vah", "footprint.val")
FP_ROWS = ("footprint.rows", "footprint.buy_imbalances", "footprint.sell_imbalances", "footprint.buy_stack",
           "footprint.sell_stack")
FEATURES = VOLUMES + DELTAS + CVDS + FP_TOTALS + FP_LEVELS + FP_ROWS
DIVERGENCES = ("price_bull", "price_bear", "cvd_bull", "cvd_bear", "hidden_bull", "hidden_bear")
REPEAT = 12                                      # soglia della RC3.5, L105


def close(a, b) -> bool:
    """Tolleranza della RC3.5 e del checkpoint D.004. Non modificarla qui."""
    return abs(a - b) <= max(1e-6, max(abs(a), abs(b)) * 1e-6)


def same(a, b) -> bool:
    a, b = (None if x is None or x != x else x for x in (a, b))
    return a is b is None or (a is not None and b is not None and close(a, b))


def unit_of(volume_type) -> str:
    """Solo le tre etichette documentate, alla lettera. n/a, null e testi nuovi restano sconosciuti."""
    return UNITS.get(volume_type, UNKNOWN) if type(volume_type) is str else UNKNOWN


def recompute(env: dict):
    """(risultato del motore sulla sola barra, M1 utilizzabili). Lo stato fra barre non serve e non viene usato."""
    usable = env["m1"]["status"] not in ("SHAPE_MISMATCH", "COUNT_LIMIT")
    view = env if usable else {**env, "m1": {**env["m1"], "status": "EMPTY", "rows": []}}   # solo per leggere il footprint
    return ToleranceEngine(ev.instrument(env), ev.config(env)).update(ev.to_bar(view)), usable


# ---- flag dichiarati contro dati dello stesso messaggio --------------------------------------
def _denied(env, r, usable) -> dict[str, list[str]]:
    """Campi dichiarati da Pine che i dati dello stesso messaggio smentiscono, per famiglia."""
    q, s, roll = env["delta_qa"], env["snapshot"], env["chart"]["futures_roll_observed_live"]
    shared, delta, fp = [], [], []

    def check(out, name, declared, ours):
        if declared != ours if type(ours) is bool else not same(declared, ours):
            out.append(name)

    if usable:
        ok = r["qa_m1OK"]
        check(shared, "m1_valid", q["m1_valid"], ok)
        check(shared, "m1_m5_ohlc_match", q["m1_m5_ohlc_match"], r["qa_ohlcMatch"])
        check(shared, "m1_m5_volume_match", q["m1_m5_volume_match"], r["qa_volumeMatch"])
        check(shared, "m1_total_volume", q["m1_total_volume"], r["qa_vol"] if ok else None)
        check(shared, "m1_minus_m5_volume", q["m1_minus_m5_volume"], r["qa_volDifference"])
        check(delta, "native_ohlc_ok", q["native_ohlc_ok"], r["qa_nativeOK"])
        check(delta, "bound_ok", q["bound_ok"], r["qa_boundOK"])
        check(delta, "valid", q["valid"], r["qa_ok"])
        check(delta, "science_eligible", q["science_eligible"],
              bool(r["qa_ok"] and r["qa_volumeMatch"] and not q["repeat_warning"] and not roll))
        check(delta, "delta_intrabar", s["delta_intrabar"], r["deltaBar"])
        check(delta, "delta_intrabar_ratio", s["delta_intrabar_ratio"],
              r["deltaBar"] / r["qa_vol"] if ok and r["qa_vol"] > 0 else None)
    elif q["m1_valid"] or q["valid"] or q["science_eligible"] or s["delta_intrabar"] is not None:
        shared.append("m1_valid")
    check(delta, "repeat_warning", q["repeat_warning"], q["repeat_count"] >= REPEAT)
    check(delta, "has_intrabar_delta", s["quality"]["has_intrabar_delta"], s["delta_intrabar"] is not None)

    f = s["footprint"]
    check(fp, "footprint_totals_consistent", q["footprint_totals_consistent"], r["fpTotalsOK"])
    check(fp, "delta_pct", f["delta_pct"], r["fpDeltaPct"])
    if ev.rows_complete(env):
        good = r["fpRowsConsistent"]
        for name, declared, ours in (
                ("footprint_rows_scanned", q["footprint_rows_scanned"], r["fpRowsScanned"]),
                ("footprint_rows_consistent", q["footprint_rows_consistent"], good),
                ("footprint_buy_sum", q["footprint_buy_sum"], r["fpRowsBuySum"]),
                ("footprint_sell_sum", q["footprint_sell_sum"], r["fpRowsSellSum"]),
                ("imb_buy_rows", f["imb_buy_rows"], r["fpBuyImb"]), ("imb_sell_rows", f["imb_sell_rows"], r["fpSellImb"]),
                ("footprint_buy_stack_max", q["footprint_buy_stack_max"], r["fpBuyStackMax"] if good else None),
                ("footprint_sell_stack_max", q["footprint_sell_stack_max"], r["fpSellStackMax"] if good else None)):
            check(fp, name, declared, ours)
    return {"m1": shared, "delta": delta, "footprint": fp}


# ---- volume, delta, CVD --------------------------------------------------------------------------
def _volume(env, unit, usable, denied) -> list[Feature]:
    q, v = env["delta_qa"], env["chart"]["volume"]
    flags = {"volume_type": env["chart"]["volume_type"], "m1_valid": q["m1_valid"],
             "m1_m5_volume_match": q["m1_m5_volume_match"], "m1_m5_ohlc_match": q["m1_m5_ohlc_match"]}
    chart = Feature("volume.chart", "chart.volume", v, API_OBSERVED, PROVIDER_REPORTED, M_VOLUME, unit, DECLARED, flags=flags)
    total = Feature("volume.m1_total", "delta_qa.m1_total_volume", q["m1_total_volume"], DERIVED, PROVIDER_REPORTED, M_VOLUME,
                    unit, INHERITED, flags=dict(flags))
    values = [r[6] for r in env["m1"]["rows"]] or None
    rows = Feature("volume.m1_rows", "m1.rows[].volume", values, API_OBSERVED, PROVIDER_REPORTED, M_VOLUME, unit, INHERITED,
                   flags={**flags, "status": env["m1"]["status"]})
    if v is not None and v < 0:
        chart.add("VALORE_NEGATIVO")
    if not (usable and q["m1_valid"]):
        chart.add("RICONCILIAZIONE_IMPOSSIBILE")
        for f in (rows, total):
            f.add("M1_ASSENTI_O_INCOMPLETE")
    else:
        if not q["m1_m5_volume_match"]:
            chart.add("VOLUME_M5_NON_CONFERMATO")
            rows.add("VOLUME_M1_M5_DISCORDE")
            total.add("VOLUME_M1_M5_DISCORDE")
        if not q["m1_m5_ohlc_match"]:
            rows.add("OHLC_M1_M5_DISCORDE")
            total.add("OHLC_M1_M5_DISCORDE")
    for f in (rows, total):
        f.add("M1_RIVEDIBILE_DOPO_CHIUSURA")
    for f in (chart, rows, total):
        if denied["m1"]:
            f.add("FLAG_SMENTITO")
        f.add(*(("UNITA_SCONOSCIUTA",) if unit == UNKNOWN else ("TICK_NON_E_VOLUME_SCAMBIATO",) if unit == TICK else ()))
    return [chart, rows, total]


def _delta(env, unit, usable, denied) -> list[Feature]:
    q, s = env["delta_qa"], env["snapshot"]
    flags = {k: q[k] for k in ("valid", "science_eligible", "reason", "native_ohlc_ok", "bound_ok", "repeat_count",
                               "repeat_warning", "lookback_ready")}
    out = [Feature("delta.native_raw", "delta_qa.native_close_raw", q["native_close_raw"], API_OBSERVED,
                   DIRECTION_ESTIMATED, M_DELTA, unit, INHERITED, flags=flags),
           Feature("delta.intrabar", "snapshot.delta_intrabar", s["delta_intrabar"], API_OBSERVED,
                   DIRECTION_ESTIMATED, M_DELTA, unit, INHERITED, flags=dict(flags)),
           Feature("delta.ratio", "snapshot.delta_intrabar_ratio", s["delta_intrabar_ratio"], DERIVED, DERIVED_PROXY,
                   M_DELTA, flags=dict(flags))]
    why = []
    if not (usable and q["m1_valid"]):
        why.append("M1_ASSENTI_O_INCOMPLETE")
    else:
        why += ["OHLC_M1_M5_DISCORDE"] * (not q["m1_m5_ohlc_match"]) + ["VOLUME_M1_M5_DISCORDE"] * (not q["m1_m5_volume_match"])
    why += ["DELTA_RIPETUTO"] * q["repeat_warning"]
    why += ["DELTA_QA_NON_VALIDA"] if not q["valid"] else [] if q["science_eligible"] else ["SCIENCE_NON_AMMESSA"]
    why += ["FLAG_SMENTITO"] * bool(denied["m1"] or denied["delta"])
    for f in out:
        f.add(*why, "AGGRESSORE_NON_VERIFICATO", "M1_RIVEDIBILE_DOPO_CHIUSURA")
        if f.unit == UNKNOWN:
            f.add("UNITA_SCONOSCIUTA")
        if f.unit == TICK:
            f.add("TICK_NON_E_VOLUME_SCAMBIATO")
    if out[2].value is None and q["m1_total_volume"] == 0:
        out[2].add("DENOMINATORE_ZERO")
    return out


def _cvd_contradiction(env) -> bool:
    """Relazioni sempre vere nel sorgente, L640-866, dentro un solo messaggio."""
    c, warm = env["cvd"], env["configuration"]["cvd_warmup"]
    done, cont, bars = c["complete"], c["continuous"], c["segment_bars"]
    found = [c[k] for k in DIVERGENCES]
    rules = (done == (c["raw_delta"] is not None),
             (cont is None) == (not done),
             (cont is True) == (c["trusted_delta"] is not None),
             c["trusted_delta"] is None or c["trusted_delta"] == c["raw_delta"],
             (bars >= 1) if done else bars == 0,
             not done or (bars >= 2) == (cont is True),
             (c["segment_cvd"] is not None) == (done and bars >= 2),
             (c["daily_cvd"] is not None) == (done and c["day_valid"]),
             done == (env["cvd_quality"]["reason"] == "OK"),
             c["eligible"] == bool(done and cont and bars >= warm),
             not any(found) or c["eligible"],
             (c["pivot_close_ms"] is not None) == (c["price_bull"] or c["price_bear"] or c["hidden_bull"] or c["hidden_bear"]),
             not c["cvd_bull"] or c["price_bull"], not c["cvd_bear"] or c["price_bear"])
    return not all(rules)


def _daily_error(env) -> bool:
    """Giorno valido, L667-775: osservato dall'apertura senza interruzioni. Quindi il segmento e' nato con il giorno."""
    c, s = env["cvd"], env["snapshot"]
    whole = c["complete"] and c["day_key_ms"] is not None and \
        c["segment_bars"] * env["clock"]["bar_duration_ms"] == s["bar_close_ms"] - c["day_key_ms"]
    first = whole and c["segment_bars"] == 1             # prima barra del giorno: il cumulato e' il suo delta
    return c["day_valid"] != whole or (first and not same(c["daily_cvd"], c["raw_delta"]))


def _pivot_error(env) -> bool:
    """Orari dei pivot, L782-866. In un segmento le barre sono contigue: le distanze sono esatte, non soglie."""
    c, q, k, dur = env["cvd"], env["cvd_quality"], env["configuration"], env["clock"]["bar_duration_ms"]
    pivot = c["pivot_close_ms"]
    if pivot is not None and pivot != env["snapshot"]["bar_close_ms"] - k["cvd_right"] * dur:
        return True
    for hit, old in ((c["price_bull"] or c["hidden_bull"], q["low_old_close_ms"]),
                     (c["price_bear"] or c["hidden_bear"], q["high_old_close_ms"])):
        if hit != (old is not None) or (hit and pivot is None):
            return True
        if hit:
            gap, rest = divmod(pivot - old, dur)
            before = c["segment_bars"] - k["cvd_right"] - gap        # posizione del pivot vecchio nel segmento
            if rest or not k["cvd_min_distance"] <= gap <= k["cvd_max_distance"] or before < max(k["cvd_warmup"], k["cvd_left"] + 1):
                return True
    return False


def _cvd(env, unit, r, usable, denied) -> list[Feature]:
    c, cq = env["cvd"], env["cvd_quality"]
    flags = {**{k: c[k] for k in ("complete", "continuous", "day_valid", "eligible", "segment_id", "segment_bars", "day_key_ms")},
             "reason": cq["reason"]}

    def make(name, value, u=unit):
        return Feature("cvd." + name, "cvd." + name, value, DERIVED, DERIVED_PROXY, M_CVD, u,
                       NO_UNIT if u == NO_UNIT else INHERITED, flags=dict(flags))
    raw, trusted = make("raw_delta", c["raw_delta"]), make("trusted_delta", c["trusted_delta"])
    segment, daily = make("segment_cvd", c["segment_cvd"]), make("daily_cvd", c["daily_cvd"])
    # Non valutata e "nessuna divergenza" sono due cose diverse: nel primo caso il valore manca.
    div = make("divergences", [k for k in DIVERGENCES if c[k]] if c["eligible"] and cq["config_valid"] else None, NO_UNIT)
    div.path = "cvd." + "|".join(DIVERGENCES)
    # Il pivot appartiene al passato, ma si conosce solo alla chiusura della barra di conferma.
    div.flags.update(pivot_close_ms=c["pivot_close_ms"], noto_dal_ms=env["snapshot"]["bar_close_ms"])
    out = [raw, trusted, segment, daily, div]
    if c["continuous"] is not True and c["complete"]:
        for f in (raw, trusted, segment):
            f.add("CVD_PRIMO_DELTA_DI_SEGMENTO")
    if not c["day_valid"]:
        daily.add("CVD_GIORNO_NON_VALIDO")
    if _daily_error(env):
        daily.add("CVD_GIORNO_INCOERENTE")
    if _pivot_error(env):
        div.add("CVD_PIVOT_INCOERENTE")
    if not c["eligible"]:
        div.add("CVD_DIVERGENZA_NON_VALUTATA")
        if segment.value is not None:
            segment.add("CVD_SEGMENTO_IN_AVVIO")
    if not cq["config_valid"]:
        div.add("CVD_CONFIGURAZIONE_NON_VALIDA")
    segment.add("CVD_SOLO_NEL_SEGMENTO")
    daily.add("CVD_SOLO_NEL_GIORNO")
    common = ["CVD_BARRA_INCOMPLETA"] * (not c["complete"])
    common += ["M1_ASSENTI_O_INCOMPLETE"] * (not (usable and env["delta_qa"]["m1_valid"]))
    common += ["CVD_STATO_INCOERENTE"] * _cvd_contradiction(env)
    common += ["FLAG_SMENTITO"] * bool(denied["m1"])
    # Con la prima M1 senza direzione il valore dipende dalla barra precedente: qui non e' ricalcolabile.
    ours = r["cvd_rawDelta5m"]
    if usable and c["complete"] and ours == ours and not same(ours, c["raw_delta"]):
        common.append("CVD_NON_RIPRODOTTO")
    # Barra che il motore scarta per i suoi stessi dati, ma dichiarata completa.
    if usable and c["complete"] and not (r["qa_m1OK"] and r["qa_ohlcMatch"] and r["qa_volumeMatch"] and r["qa_vol"] > 0):
        common.append("CVD_NON_RIPRODOTTO")
    for f in out:
        f.add(*common, "PROXY_DERIVATO", "AGGRESSORE_NON_VERIFICATO", "M1_RIVEDIBILE_DOPO_CHIUSURA")
        if f.unit == UNKNOWN:
            f.add("UNITA_SCONOSCIUTA")
        if f.unit == TICK:
            f.add("TICK_NON_E_VOLUME_SCAMBIATO")
    return out


# ---- footprint -----------------------------------------------------------------------------------
def completeness(env: dict) -> dict:
    """Completezza del PAYLOAD, non del mercato. Le righe mancanti si contano, non si stimano."""
    d = env["footprint_detail"]
    whole = d["status"] == "COMPLETE_ARRAY"
    return {"stato": d["status"], "righe_totali": d["total_rows"], "righe_trasmesse": d["sent_rows"],
            "righe_mancanti": d["total_rows"] - d["sent_rows"], "completo": whole,
            "scansione_dichiarata_da_pine": env["delta_qa"]["footprint_rows_scanned"]}


def _level_error(env, rows, whole) -> bool:
    f, b, half = env["snapshot"]["footprint"], env["footprint_bounds"], env["chart"]["mintick"] * 0.5
    near = lambda x, y: x is not None and y is not None and abs(x - y) <= half                     # noqa: E731
    lo, hi = b["poc_low"], b["poc_high"]
    if f["poc"] is not None and (lo is None or hi is None or not near(f["poc"], (lo + hi) / 2)):
        return True
    if any(f[k] is not None and not near(f[k], b[e]) for k, e in (("vah", "vah_high"), ("val", "val_low"))):
        return True
    known = [f[k] for k in ("val", "poc", "vah") if f[k] is not None]
    if any(a > z + half for a, z in zip(known, known[1:])):
        return True
    return whole and any(b[k + "_low"] is not None and not any(near(x.lo, b[k + "_low"]) and near(x.hi, b[k + "_high"])
                                                               for x in rows) for k in ("poc", "vah", "val"))


def _footprint(env, r, denied) -> list[Feature]:
    f, q, comp = env["snapshot"]["footprint"], env["delta_qa"], completeness(env)
    status, whole = comp["stato"], comp["completo"]
    partial = status.startswith("PARTIAL")
    rows = ev.footprint_rows(env["footprint_detail"])
    flags = {"available": f["available"], "totals_consistent": q["footprint_totals_consistent"],
             "rows_scanned": q["footprint_rows_scanned"], "rows_consistent": q["footprint_rows_consistent"],
             "status": status, "total_rows": comp["righe_totali"], "sent_rows": comp["righe_trasmesse"]}

    def make(name, path, value, retrieval, meaning, amount=False, **kw):
        return Feature("footprint." + name, path, value, retrieval, meaning, M_FOOTPRINT, UNKNOWN if amount else NO_UNIT,
                       NOT_CERTIFIED if amount else NO_UNIT, flags=dict(flags), **kw)
    p = "snapshot.footprint."
    totals = [make("total", p + "total", f["total"], API_OBSERVED, PROVIDER_REPORTED, True),
              make("buy", p + "buy", f["buy"], API_OBSERVED, DIRECTION_ESTIMATED, True),
              make("sell", p + "sell", f["sell"], API_OBSERVED, DIRECTION_ESTIMATED, True),
              make("delta", p + "delta", f["delta"], API_OBSERVED, DIRECTION_ESTIMATED, True),
              make("delta_pct", p + "delta_pct", f["delta_pct"], DERIVED, DERIVED_PROXY)]
    levels = [make(k, p + k, f[k], DERIVED if k == "poc" else API_OBSERVED, DERIVED_PROXY) for k in ("poc", "vah", "val")]
    ladder = [make("rows", "footprint_detail.rows", rows if whole else None, API_OBSERVED, DIRECTION_ESTIMATED, True,
                   partial=partial),
              make("buy_imbalances", p + "imb_buy_rows", f["imb_buy_rows"], DERIVED, DERIVED_PROXY),
              make("sell_imbalances", p + "imb_sell_rows", f["imb_sell_rows"], DERIVED, DERIVED_PROXY),
              make("buy_stack", "delta_qa.footprint_buy_stack_max", q["footprint_buy_stack_max"], DERIVED, DERIVED_PROXY),
              make("sell_stack", "delta_qa.footprint_sell_stack_max", q["footprint_sell_stack_max"], DERIVED, DERIVED_PROXY)]
    out = totals + levels + ladder

    def add(features, *codes):
        for x in features:
            x.add(*codes)
    if not f["available"]:
        add(out, "FP_NON_DISPONIBILE")
    else:
        if not q["footprint_totals_consistent"]:
            add(out, "FP_TOTALI_INCOERENTI")
        elif f["total"] == 0:
            totals[4].add("DENOMINATORE_ZERO")
        if q["footprint_rows_scanned"] and not q["footprint_rows_consistent"]:
            add(levels + ladder, "FP_RIGHE_INCOERENTI")
            add(totals, "FP_TOTALI_NON_CONFERMATI")
        if not whole:
            add(ladder, "FP_RIGHE_PARZIALI" if partial else "FP_SENZA_RIGHE" if status == "EMPTY" else "FP_RIGHE_NON_TRASMESSE")
            add(totals + levels, "FP_RIGHE_NON_CONTROLLABILI")
        # Le righe ricevute sono un prefisso: possono smentire i totali, mai completarli.
        if partial and any(t is not None and sum(v for v in (getattr(x, k) for x in rows) if v == v) >
                           t + max(1e-6, abs(t) * 1e-6) for k, t in (("buy", f["buy"]), ("sell", f["sell"]))):
            add(out, "FP_PREFISSO_OLTRE_IL_TOTALE")
        if _level_error(env, rows, whole):
            add(levels, "FP_LIVELLI_INCOERENTI")
    if denied["footprint"]:
        add(out, "FLAG_SMENTITO")
    add(totals[:4] + ladder[:1], "UNITA_FOOTPRINT_NON_CERTIFICATA")
    add(totals[1:] + ladder, "AGGRESSORE_NON_VERIFICATO")
    add(levels + ladder[1:] + totals[4:], "PROXY_DERIVATO")
    return out


# ---- insieme ----------------------------------------------------------------------------------------
def assess(env: dict) -> tuple[dict[str, Feature], dict[str, list[str]]]:
    """Feature e flag smentiti di un envelope restituito da envelope_v3.loads. Nulla su tempi e sequenza."""
    r, usable = recompute(env)
    denied, unit = _denied(env, r, usable), unit_of(env["chart"]["volume_type"])
    out = {f.name: f for f in (*_volume(env, unit, usable, denied), *_delta(env, unit, usable, denied),
                               *_cvd(env, unit, r, usable, denied), *_footprint(env, r, denied))}
    s, ch = env["snapshot"], env["chart"]
    shared = ["ROLLOVER_OSSERVATO"] * ch["futures_roll_observed_live"]
    shared += ["PROVIDER_INCOERENTE"] * (s["symbol"].partition(":")[0] != s["feed"])
    shared += ["SIMBOLO_NON_STANDARD"] * (ch["ticker_standard"] != s["symbol"])
    if ch["instrument_type"] == "futures":
        shared += ["CONTRATTO_SCONOSCIUTO"] * (not ch["futures_current_contract"])
        shared += ["STORIA_ROLLOVER_NON_VERIFICATA"] * ch["futures_continuous"]
    shared += ["EPOCA_ROLLOVER_SCONOSCIUTA"] * (ch["futures_continuous"] and ch["futures_live_roll_epoch"] is None)
    for f in out.values():
        f.add(*shared)
    return out, denied


def assess_bar(bar: Bar, inst: Instrument, volume_type=None) -> dict[str, Feature]:
    """Barra costruita fuori da TradingView, per esempio da M1 in CSV con delta emulato.

    Senza envelope nessuno attesta la fonte: al massimo ASTENSIONE. Il delta emulato ha un nome proprio e
    non riempie mai quello nativo."""
    unit, num = unit_of(volume_type), lambda x: None if x is None or x != x else x                   # noqa: E731
    out = [Feature("volume.chart", "Bar.v", num(bar.v), API_OBSERVED, PROVIDER_REPORTED, M_VOLUME, unit, DECLARED),
           Feature("delta.native_raw", "Bar.d_close", num(bar.d_close) if bar.delta_source == DELTA_TV else None,
                   API_OBSERVED, DIRECTION_ESTIMATED, M_DELTA, unit, INHERITED),
           Feature("delta.emulated", "Bar.d_close", num(bar.d_close) if bar.delta_source == DELTA_EMULATED else None,
                   EMULATED, DIRECTION_ESTIMATED, M_EMULATED, unit, INHERITED)]
    for f in out:
        f.flags["delta_source"] = bar.delta_source
        f.add("FONTE_NON_ATTESTATA", *(["UNITA_SCONOSCIUTA"] if unit == UNKNOWN else []))
        if unit == TICK:
            f.add("TICK_NON_E_VOLUME_SCAMBIATO")
    if out[0].value is not None and out[0].value < 0:
        out[0].add("VALORE_NEGATIVO")
    out[1].add("AGGRESSORE_NON_VERIFICATO")
    out[2].add("AGGRESSORE_NON_VERIFICATO", "EMULATO_NON_TRADINGVIEW")
    return {f.name: f for f in out}


def _sign(x) -> int:
    return (x > 0) - (x < 0)


def comparisons(env: dict) -> dict[str, dict]:
    """Confronti fra metodi, SOLO descrittivi. Condizioni e tolleranza del checkpoint D.004."""
    s, q = env["snapshot"], env["delta_qa"]
    f, science = s["footprint"], q["science_eligible"]
    out = {}
    for name, a, b, gate, common in (
            ("volume.chart|footprint.total", env["chart"]["volume"], f["total"], True, "stesso fornitore, unita' footprint non certificata"),
            ("delta.intrabar|footprint.delta", s["delta_intrabar"], f["delta"], science, "stesso fornitore, metodi diversi"),
            ("delta.intrabar|cvd.trusted_delta", s["delta_intrabar"], env["cvd"]["trusted_delta"], science,
             "stesse M1 e regola quasi uguale: l'accordo non e' una conferma indipendente")):
        pair = gate and a is not None and b is not None
        out[name] = {"confrontabile": pair, "uguali": close(a, b) if pair else None,
                     "segno": None if not pair or name.startswith("volume") else
                     "UGUALE" if _sign(a) == _sign(b) else "OPPOSTO" if a * b < 0 else "UNO_ZERO",
                     "valore_di_prova": "NESSUNO", "fonte_comune": common}
    return out
