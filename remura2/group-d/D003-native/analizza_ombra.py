#!/usr/bin/env python3
"""Legge i Pine Logs di REMURA_OMBRA_VWAP_v2 (testo o CSV) e applica criteri_v2.json.

  python3 analizza_ombra.py "pine-logs-RM OMBRA v2.csv"

Uscita: 0 ACCETTATA, 1 RESPINTA, 2 INSUFFICIENTE (contesto o copertura), 3 LOG_NON_VALIDO (nessun giudizio).
Ogni barra del grafico deve appartenere a una sola classe: se i conti non tornano non c'e' giudizio.
Le prime tre barre di ogni periodo vengono ricalcolate con frazioni esatte, fuori da Pine: e' un controllo
separato e non certifica il resto del periodo.
ACCETTATA riguarda solo la correttezza numerica di W+ su questo storico. Non e' un'autorizzazione a
cambiare la RC3.5 e non dice nulla su rendimento o attivita' istituzionale. Solo libreria standard.
"""
from __future__ import annotations

import csv
from fractions import Fraction as F
import hashlib
import io
import json
import math
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
CRITERIA = HERE / "criteri_v2.json"
CRITERIA_SHA256 = "5cab547d0968d9872f490a3fef061755982ab45cb2e80354f89e94dd5481e5e0"
SCHEMA = "remura.ombra.vwap.v2"
TAG = "R310|VWAP|"
EPS = 2.0 ** -52
OUTSIDE = ("out_of_scope", "warmup")
EXCLUDED = ("invalid_period", "no_volume", "native_missing", "centred_missing", "negative_sigma")
CLASSES = (*OUTSIDE, *EXCLUDED, "compared")             # la posizione e' il numero di classe usato da Pine
EXC_CAP, ANO_CAP = 40, 20
COUNTS = ["observed", *CLASSES, "unclassified", "excluded", *"""exclusion_episodes exclusions_logged resets
zero_volume_bars zero_volume_compared first_bar_zero_volume bars one one_native_positive one_robust_positive flat
flat_native_positive flat_robust_positive flat_robust_nonzero ok missed robust_missing nd_with_z low_n_eff unexplained
centre_unexplained zone_a_b_different false_zones zone_flips zone_flips_unexplained second_bar second_bar_z3
check_below_tick anomalies_logged samples""".split()]
FLOATS = """max_ratio max_native_minus_robust max_native_sigma_one max_abs_z_one max_centre_ratio max_check_norm max_check_x1e12
max_centre_x1e12 max_centre_check_x1e12 max_z_a_b_x1e12""".split()
PARTS = [("one", "bars"), ("ok", "bars"), ("flat", "bars"), ("one_native_positive", "one"), ("one_robust_positive", "one"),
         ("flat_native_positive", "flat"), ("flat_robust_nonzero", "flat"), ("flat_robust_positive", "flat_robust_nonzero"),
         ("second_bar_z3", "second_bar"), ("second_bar", "ok"), ("zone_flips_unexplained", "zone_flips"),
         ("zone_flips", "ok"), ("false_zones", "bars"), ("unexplained", "bars"), ("samples", "resets"),
         ("first_bar_zero_volume", "resets"), ("low_n_eff", "ok"), ("missed", "bars"), ("centre_unexplained", "bars"),
         ("zone_a_b_different", "ok"), ("robust_missing", "bars"), ("nd_with_z", "bars"), ("check_below_tick", "bars"),
         ("zero_volume_compared", "bars"), ("exclusion_episodes", "excluded"), ("first_bar_zero_volume", "zero_volume_bars"),
         ("resets", "observed")]
HEAD = {"schema": str, "criteria": str, "symbol": str, "tf": str, "mintick": float, "calendar_input": str, "calendar": str,
        "standard": bool, "supported": bool, "first_time": int, "last_time": int, "chart_bars": int, "D": dict, "W": dict}
LABEL = {"D": "giorno", "W": "settimana"}


class Bad(ValueError):
    """Il log non permette alcun giudizio."""


def _unique(pairs):
    out = dict(pairs)
    if len(out) != len(pairs):
        raise Bad("chiave ripetuta nel JSON")
    return out


def _constant(x):
    raise Bad(f"valore {x} nel JSON")


def messages(text: str) -> dict[str, list[dict]]:
    if '""schema""' in text:
        cells = [c for row in csv.reader(io.StringIO(text)) for c in row if TAG in c]
    else:
        cells = [x[x.index(TAG):] for x in text.splitlines() if TAG in x]
    out = {"RST": [], "EXC": [], "ANO": [], "SUM": []}
    for c in cells:
        kind, _, raw = c[c.index(TAG) + len(TAG):].strip().partition("|")
        if kind not in out:
            raise Bad(f"tipo di riga sconosciuto: {kind[:10]}")
        try:
            row = json.loads(raw, parse_constant=_constant, object_pairs_hook=_unique)
        except json.JSONDecodeError as e:
            raise Bad(f"JSON in una riga {kind}: {e}") from None
        if type(row) is not dict:
            raise Bad(f"riga {kind}: atteso un oggetto")
        out[kind].append(row)
    if len(out["SUM"]) != 1:
        raise Bad(f"atteso un solo riepilogo, trovati {len(out['SUM'])}: esportare una sola esecuzione")
    return out


def is_num(x) -> bool:
    return type(x) in (int, float) and math.isfinite(x)


def criteria() -> tuple[dict, str]:
    raw = CRITERIA.read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    if sha != CRITERIA_SHA256:
        raise Bad("criteri_v2.json modificato: l'impronta non e' quella fissata")
    return json.loads(raw), sha


def reconcile(T: str, d: dict, chart_bars: int) -> None:
    """Ogni barra in una sola classe, nessuna persa. Le uguaglianze confrontano contatori calcolati in punti diversi."""
    equal = [("barre osservate", d["observed"], "barre del grafico", chart_bars),
             ("barre non classificate", d["unclassified"], "attese", 0),
             ("somma delle classi", sum(d[c] for c in CLASSES), "barre osservate", d["observed"]),
             ("escluse", d["excluded"], "somma delle cause", sum(d[c] for c in EXCLUDED)),
             ("confrontate per classe", d["compared"], "confronti eseguiti", d["bars"]),
             ("one + flat + ok + missed", d["one"] + d["flat"] + d["ok"] + d["missed"], "confronti eseguiti", d["bars"]),
             ("righe di esclusione", d["exclusions_logged"], "attese", min(EXC_CAP, d["exclusion_episodes"]))]
    for a, x, b, y in equal:
        if x != y:
            raise Bad(f"{T}: contatori incoerenti, {a} {x}, {b} {y}")
    for a, b in PARTS:
        if d[a] > d[b]:
            raise Bad(f"{T}: contatori incoerenti, {a} maggiore di {b}")
    if d["no_volume"] + d["zero_volume_compared"] > d["zero_volume_bars"]:
        raise Bad(f"{T}: contatori incoerenti, barre a volume zero")
    if d["exclusion_episodes"] < sum(d[c] > 0 for c in EXCLUDED) or d["anomalies_logged"] > ANO_CAP:
        raise Bad(f"{T}: contatori incoerenti, serie di esclusione o anomalie")


def validate(m) -> dict:
    s = m["SUM"][0]
    if s.get("schema") != SCHEMA:
        raise Bad(f"schema {s.get('schema')!r}: serve un log di REMURA_OMBRA_VWAP_v2")
    if set(s) != set(HEAD):
        raise Bad("riepilogo: campi mancanti o in piu'")
    for k, t in HEAD.items():
        if not (is_num(s[k]) and s[k] > 0 if t is float else type(s[k]) is t):
            raise Bad(f"riepilogo: tipo di {k}")
    if s["criteria"] != CRITERIA_SHA256:
        raise Bad("lo script ha dichiarato criteri diversi")
    if not s["first_time"] < s["last_time"]:
        raise Bad("riepilogo: intervallo temporale")
    for T in "DW":
        d = s[T]
        if set(d) != {*COUNTS, *FLOATS} or not all(type(d[k]) is int and d[k] >= 0 for k in COUNTS) \
                or not all(is_num(d[k]) and d[k] >= 0 for k in FLOATS):
            raise Bad(f"riepilogo {T}: campi o tipi")
        reconcile(T, d, s["chart_bars"])
        for kind, k in (("RST", "samples"), ("EXC", "exclusions_logged"), ("ANO", "anomalies_logged")):
            got = [x for x in m[kind] if x.get("T") == T]
            if len(got) != d[k] or len({x["t"] for x in got}) != len(got):
                raise Bad(f"{T}: {len(got)} righe {kind}, dichiarate {d[k]}. Il log e' incompleto o contiene piu' esecuzioni")
        named = [CLASSES[x["class"]] for x in m["EXC"] if x.get("T") == T and x["class"] in range(2, 7)]
        if len(named) != d["exclusions_logged"] or any(named.count(c) > d[c] for c in EXCLUDED) \
                or (d["exclusion_episodes"] <= EXC_CAP and any(d[c] and c not in named for c in EXCLUDED)):
            raise Bad(f"{T}: righe EXC e contatori delle classi non concordano")
    for x in (*m["RST"], *m["EXC"], *m["ANO"]):
        if x.get("T") not in ("D", "W") or type(x["t"]) is not int or not s["first_time"] <= x["t"] <= s["last_time"]:
            raise Bad("riga con periodo o istante fuori dallo storico")
    for x in m["RST"]:
        if set(x) != {"T", "t", "bars"} or len(x["bars"]) != 3:
            raise Bad("campione di un periodo non valido")
        for b in x["bars"]:
            if len(b) != 10 or not all(is_num(v) for v in b[:3]) or not all(v is None or is_num(v) for v in b[3:8]) \
                    or type(b[8]) is not int or type(b[9]) is not int or b[9] not in range(8) or b[9] == 1:
                raise Bad("campione di un periodo: campi o tipi")
            if b[9] > 2 and (b[3] is None or b[3] < 0):
                raise Bad("campione: barra dichiarata valida senza volume")
    return s


def raw_sigma(q, pv, vol) -> float:
    """Momenti grezzi e upper - vwap, come si legge da ta.vwap."""
    w = pv / vol
    return w + math.sqrt(max(q / vol - w * w, 0.0)) - w


def recompute(m, crit) -> dict:
    """W+ e nativa contro il valore esatto, barra per barra, sui campioni. W+ si controlla anche senza nativa."""
    lim = crit["ricalcolo_esatto"]
    out = {T: {"barre": 0, "barre_non_valide": 0, "native_assenti_o_negative": 0, "W_assenti": 0, "sigma_W_errate": 0,
               "centri_W_errati": 0, "conteggi_errati": 0, "native_oltre_il_limite": 0,
               "errore_massimo_sigma_W": 0.0, "errore_massimo_sigma_nativa": 0.0, "medie_native_identiche": 0,
               "nativa_positiva_con_dispersione_nulla": 0,
               "forma_nativa": {"(v*p)*p": 0, "v*(p*p)": 0, "distinguibili": 0}, "primo_errore": None} for T in "DW"}
    for x in m["RST"]:
        o, W, A, B, n, ref, pv, vol, q1, q2 = out[x["T"]], F(0), F(0), F(0), 0, None, 0.0, 0.0, 0.0, 0.0
        for i, (h, l, c, v, vN, sN, cR, sR, count, cls) in enumerate(x["bars"]):
            if cls in (0, 2):                         # da qui in poi il periodo e' escluso, come nella RC3.5
                if any(b[9] not in (0, 2) for b in x["bars"][i:]):
                    raise Bad("campione: periodo invalido che torna valido senza azzeramento")
                o["barre_non_valide"] += 3 - i
                break
            p = (h + l + c) / 3                       # hlc3 di Pine, in doppia precisione
            pv, vol, q1, q2 = pv + p * v, vol + v, q1 + v * p * p, q2 + v * (p * p)
            if v > 0:
                ref = p if ref is None else ref
                n += 1
                W, A, B = W + F(v), A + F(v) * F(p), B + F(v) * F(p) ** 2
            if (cls == 3) != (n == 0) or (n and (cls == 4) != (vN is None or sN is None)) \
                    or (cls == 7 and sN < 0):
                raise Bad("campione: classe della barra in contrasto con i suoi valori")
            wrong = None
            if count != n or (not n and sR is not None):
                o["conteggi_errati"] += 1
                wrong = "conteggio"
            if n:
                o["barre"] += 1
                var = B / W - (A / W) ** 2
                sigma, centre = math.sqrt(float(var)), A / W
                if cR is None or sR is None:
                    o["W_assenti"] += 1
                    wrong = "W+ assente"
                else:
                    e = abs(sR - sigma)
                    o["errore_massimo_sigma_W"] = max(o["errore_massimo_sigma_W"], e)
                    if e > lim["sigma_assoluto"] + lim["sigma_relativo"] * sigma or (var == 0 and sR != 0):
                        o["sigma_W_errate"] += 1
                        wrong = "sigma W+"
                    if abs(F(cR) - centre) > lim["centro_assoluto_in_passi_del_prezzo"] * F(math.ulp(p)):
                        o["centri_W_errati"] += 1
                        wrong = "centro W+"
                if vN is None or sN is None or sN < 0:
                    o["native_assenti_o_negative"] += 1
                else:
                    vb = 2 * EPS * (n + 4) * p * p
                    if abs(sN - sigma) > vb / max(sN + sigma, math.sqrt(vb)) + 4 * EPS * p:
                        o["native_oltre_il_limite"] += 1
                        wrong = "sigma nativa"
                    o["errore_massimo_sigma_nativa"] = max(o["errore_massimo_sigma_nativa"], abs(sN - sigma))
                    o["medie_native_identiche"] += vN == pv / vol
                    o["nativa_positiva_con_dispersione_nulla"] += var == 0 and sN > 1e-10
                    # Solo informazione: quale ordine dei prodotti riproduce la sigma nativa?
                    a, b = (raw_sigma(q, pv, vol) for q in (q1, q2))
                    if a != b:
                        o["forma_nativa"]["distinguibili"] += 1
                        o["forma_nativa"]["(v*p)*p"] += abs(a - sN) < 1e-15
                        o["forma_nativa"]["v*(p*p)"] += abs(b - sN) < 1e-15
            if wrong and o["primo_errore"] is None:
                o["primo_errore"] = {"inizio_periodo_ms": x["t"], "osservazioni": n, "cosa": wrong}
    return out


def coverage(d) -> dict:
    eligible = d["observed"] - sum(d[c] for c in OUTSIDE)
    return {"osservate": d["observed"], **{c: d[c] for c in OUTSIDE}, "ammissibili": eligible,
            **{c: d[c] for c in EXCLUDED}, "escluse": d["excluded"], "confrontate": d["compared"],
            "quota_escluse": d["excluded"] / eligible if eligible else 1.0}


def judge(m) -> dict:
    """Ordine: LOG_NON_VALIDO (eccezione Bad), contesto, RESPINTA, copertura, ACCETTATA. Vedi criteri_v2.json, 'esiti'."""
    crit, sha = criteria()
    s = validate(m)
    alien = [f"contesto: {k} = {s[k]!r}, richiesto {v!r}" for k, v in crit["contesto_richiesto"].items()
             if type(s[k]) is not type(v) or s[k] != v]
    fail, native_side, few = [], [], []
    exact, cover = recompute(m, crit), crit["copertura"]

    def wrong(T, key, text):
        fail.append(f"{T}: {text}")
        native_side.append(key in crit["confronto_con_la_nativa"])

    for T in "DW":
        d, c = s[T], coverage(s[T])
        if d["resets"] < cover["azzeramenti_minimi"][T]:
            few.append(f"{T}: {d['resets']} azzeramenti, richiesti {cover['azzeramenti_minimi'][T]}")
        if d["compared"] < cover["barre_minime"][T]:
            few.append(f"{T}: {d['compared']} barre confrontate, richieste {cover['barre_minime'][T]}")
        if F(d["excluded"]) > F(str(cover["quota_massima_barre_escluse"])) * c["ammissibili"]:
            few.append(f"{T}: {d['excluded']} barre escluse su {c['ammissibili']} ammissibili "
                       f"({c['quota_escluse']:.2%}), massimo {cover['quota_massima_barre_escluse']:.0%}")
        if d["warmup"] > cover["warm_up_massimo"][T]:
            few.append(f"{T}: warm-up di {d['warmup']} barre, piu' di un periodo intero: azzeramento mancato")
        if d["samples"] < d["resets"] - 1:            # l'ultimo periodo puo' avere meno di tre barre
            few.append(f"{T}: {d['samples']} campioni su {d['resets']} periodi")
        few += [f"{T}: {k} = {d[k]} ({why})" for k, why in crit["anomalie_di_copertura_ammesse_zero"].items() if d[k]]
        for k, why in crit["devono_essere_zero"].items():
            if d[k]:
                wrong(T, k, f"{k} = {d[k]} ({why})")
        for k, v in crit["limiti"].items():
            if d[k] > v:
                wrong(T, k, f"{k} = {d[k]:.3g}, limite {v:g}")
        for k in ("W_assenti", "sigma_W_errate", "centri_W_errati", "conteggi_errati", "native_oltre_il_limite"):
            if exact[T][k]:
                wrong(T, k, f"ricalcolo esatto, {k} = {exact[T][k]}")
    verdict = "INSUFFICIENTE" if alien else "RESPINTA" if fail else "INSUFFICIENTE" if few else "ACCETTATA"
    nature = None if verdict != "RESPINTA" else \
        "solo confronto con la nativa: non prova un errore di W+" if all(native_side) else "calcolo di W+ o suo controllo"
    native = {}
    for T in "DW":
        d = s[T]
        seen = d["one_native_positive"] or d["flat_native_positive"]
        native[LABEL[T]] = {
            "anomalia_nativa": "OSSERVATA" if seen else "NON_OSSERVATA (non significa che non esista)",
            **{k: d[k] for k in crit["solo_informazione"]}, "su_prime_barre": d["one"], "su_seconde_barre": d["second_bar"]}
    return {"esito": verdict, "motivi": alien or fail + few, "natura_del_rifiuto": nature,
            "contesto_ammesso": not alien, "osservazioni_senza_valore_di_giudizio": fail + few if alien else [],
            "copertura": {LABEL[T]: coverage(s[T]) for T in "DW"},
            "contesto": {k: s[k] for k in HEAD if k not in "DW"}, "criteri_sha256": sha,
            "comportamento_nativo": native, "ricalcolo_esatto": {LABEL[T]: exact[T] for T in "DW"},
            "scarti": {LABEL[T]: {k: s[T][k] for k in FLOATS} for T in "DW"},
            "anomalie": m["ANO"][:10], "esclusioni": [{**x, "class": CLASSES[x["class"]]} for x in m["EXC"][:10]],
            "avvertenza": "Correttezza numerica di W+ su questo storico. Non autorizza modifiche alla RC3.5."}


def main(argv) -> int:
    if len(argv) != 1:
        print(__doc__)
        return 3
    try:
        rep = judge(messages(pathlib.Path(argv[0]).read_text(encoding="utf-8-sig")))
    except Exception as e:                            # qualunque sorpresa e' "nessun giudizio", mai un esito
        print(json.dumps({"esito": "LOG_NON_VALIDO", "motivo": f"{type(e).__name__}: {e}"}, ensure_ascii=False))
        return 3
    print(json.dumps(rep, ensure_ascii=False, indent=1))
    return {"ACCETTATA": 0, "RESPINTA": 1, "INSUFFICIENTE": 2}[rep["esito"]]


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
