"""Messaggi, versioni, tempi e sequenze. Una scheda dipende SOLO da cio' che era arrivato entro la decisione.

Gli orari di ricezione e di decisione vanno forniti: non vengono mai dedotti dalla chiusura della barra o
dall'orologio di invio. Senza orari l'esito migliore possibile e' ASTENSIONE.
Una consegna senza orario puo' essere arrivata in qualunque momento: resta possibile, mai provata. Una
consegna con orario successivo alla decisione non cambia nulla di cio' che si sapeva prima.
"""
from __future__ import annotations

from bisect import bisect_left, insort
from collections import Counter, OrderedDict
from dataclasses import dataclass, field
import zlib

from remura_core import envelope_v3 as ev
from remura_core.parity import _stable_digest

from . import features as fx
from .model import (ADMITTED, API_OBSERVED, AVAILABLE, DERIVED_PROXY, DIRECTION_ESTIMATED, INHERITED, M_CVD, M_DELTA,
                    M_FOOTPRINT, M_VOLUME, NO_UNIT, NOT_AVAILABLE, NOT_CERTIFIED, PROVIDER_REPORTED, UNKNOWN, UNVERIFIED,
                    Feature)

SIDECAR = "remura.provenance.sidecar.v2"         # file derivato e locale: non e' un formato di trasporto
CONTRACT = {"chart.futures_current_contract", "chart.futures_expiration_ms"}
START, NEXT, LOST, RESTART, COHORT, ROLL, EPOCH, AMBIGUOUS = (
    "INIZIO", "CONTIGUA", "CONSEGNE_MANCANTI", "SCRIPT_RIPARTITO", "COORTE_DIVERSA", "CONTRATTO_DIVERSO",
    "EPOCA_ROLLOVER_DIVERSA", "PRECEDENTE_IN_CONFLITTO")
CUMULATIVE = ("cvd.segment_cvd", "cvd.daily_cvd")


@dataclass(slots=True)
class Arrival:
    seq: int
    event_id: str
    close_ms: int
    sha256: str
    stable: str                          # uguale fra riemissioni che cambiano solo l'orologio di invio
    receipt_ms: int | None
    raw: bytes | None                    # None: Pine ha dichiarato di non aver potuto inviare la barra
    sent_ms: int
    clocks: bool                         # chiusura, invio e ricezione (se nota) in ordine

    @property
    def attested(self) -> bool:
        return self.receipt_ms is not None and self.clocks

    @property
    def rank(self) -> tuple:
        """Prima le consegne provate, poi le piu' vecchie. Non dipende dall'ordine di registrazione."""
        return (not self.attested, self.raw is None, self.receipt_ms is None, self.receipt_ms or 0, self.sent_ms, self.sha256)

    @property
    def stream(self) -> str:
        p = self.event_id.split("|")
        return "|".join(p[:-3] + p[-2:])


@dataclass(slots=True)
class Card:
    """Scheda di una barra a un dato momento di decisione."""
    event_id: str
    close_ms: int
    receipt_ms: int | None
    decision_ms: int | None
    availability: str
    features: dict[str, Feature]
    source: dict = field(default_factory=dict)
    sequence: dict = field(default_factory=dict)
    footprint: dict = field(default_factory=dict)
    comparisons: dict = field(default_factory=dict)
    denied: dict = field(default_factory=dict)
    after: dict = field(default_factory=dict)        # fatti successivi alla decisione: non entrano negli esiti

    def to_dict(self, values=False) -> dict:
        return {"schema": SIDECAR, "event_id": self.event_id, "bar_close_ms": self.close_ms, "receipt_ms": self.receipt_ms,
                "decision_ms": self.decision_ms, "disponibilita": self.availability, "fonte": self.source,
                "sequenza": self.sequence, "completezza_footprint": self.footprint, "flag_smentiti": self.denied,
                "feature": {k: f.to_dict(values) for k, f in self.features.items()},
                "confronti_descrittivi": self.comparisons, "dopo_la_decisione": self.after}


@dataclass(slots=True)
class Group:
    """Serie causale: punti (chiusura, valore) unibili con cio' che era noto al cutoff."""
    key: tuple                           # simbolo, coorte, metodo, unita'
    reason: str                          # perche' inizia qui
    certain: bool                        # False: la divisione dipende da una consegna senza ricezione certa
    points: list[tuple] = field(default_factory=list)


def _ms(x, what):
    if x is not None and (type(x) is not int or x <= 0):
        raise ValueError(f"{what}: millisecondi interi positivi oppure assente")
    return x


class Ledger:
    def __init__(self, cache: int = 8):
        self.events: OrderedDict[str, list[Arrival]] = OrderedDict()
        self.streams: dict[str, list[tuple[int, str]]] = {}
        self.errors: list[dict] = []
        self.count = Counter()
        self._cache, self._size = OrderedDict(), cache

    # ---- ingresso --------------------------------------------------------------------------------------
    def add(self, line: str, receipt_ms: int | None = None) -> str | None:
        """Registra un messaggio. Restituisce event_id, oppure None se il validatore lo rifiuta."""
        _ms(receipt_ms, "receipt_ms")
        self.count["messaggi"] += 1
        text = ev.payload_text(line)
        sha = ev.digest(text)
        try:
            env = ev.loads(text)
            ev.config(env)
            s, fresh = env["snapshot"], env["snapshot"]["quality"]["freshness_ms"]
            eid, close, stable, raw = (s["event_id"], s["bar_close_ms"], _stable_digest(env),
                                       zlib.compress(text.encode("utf-8", "surrogatepass"), 1))
            sent, order = s["sent_clock_ms"], s["sent_clock_ms"] >= close and (fresh is None or fresh >= 0)
        except ev.PineSizeError as e:
            eid, close, stable, raw, sent, order = e.event_id, e.close_ms, e.code, None, e.close_ms, True
        except ev.EnvelopeError as e:
            self.count["non_validi"] += 1
            self.errors.append({"messaggio": self.count["messaggi"], "sha256": sha, "codice": e.code})
            return None
        a = Arrival(self.count["messaggi"], eid, close, sha, stable, receipt_ms, raw, sent,
                    order and (receipt_ms is None or receipt_ms >= sent))
        old = self.events.setdefault(eid, [])
        if not old:
            insort(self.streams.setdefault(a.stream, []), (close, eid))
        else:
            self.count["ripetizioni_identiche" if any(x.sha256 == sha for x in old) else
                       "riemissioni_solo_orologio" if any(x.stable == stable for x in old) else "versioni_diverse"] += 1
        old.append(a)
        return eid

    def _env(self, a: Arrival) -> dict:
        env = self._cache.pop(a.seq, None)
        if env is None:
            env = ev.loads(zlib.decompress(a.raw).decode("utf-8", "surrogatepass"))
        self._cache[a.seq] = env
        if len(self._cache) > self._size:
            self._cache.popitem(last=False)
        return env

    def _visible(self, eid, decision_ms) -> tuple[list[Arrival], int]:
        """Una consegna per ogni versione non esclusa alla decisione, e quante versioni arrivano certamente dopo.

        Prima si scartano le consegne successive, poi si sceglie: scegliere prima faceva sparire una consegna
        senza orario non appena ne arrivava un duplicato piu' tardi."""
        possible = [a for a in self.events[eid] if decision_ms is None or a.receipt_ms is None or a.receipt_ms <= decision_ms]
        best: dict[str, Arrival] = {}
        for a in sorted(possible, key=lambda a: a.rank):
            best.setdefault(a.stable, a)
        return list(best.values()), len({a.stable for a in self.events[eid]}) - len(best)

    # ---- sequenza ----------------------------------------------------------------------------------------
    def _previous(self, a: Arrival, decision_ms) -> list[Arrival]:
        """Versioni della barra precedente piu' vicina che poteva essere nota alla decisione."""
        chain = self.streams[a.stream]
        for i in range(bisect_left(chain, (a.close_ms, "")) - 1, -1, -1):
            seen, _ = self._visible(chain[i][1], decision_ms)
            if any(x.raw is not None for x in seen):
                return seen
        return []

    @staticmethod
    def _link(old, env) -> str:
        x, y = ev.run_identity(old), ev.run_identity(env)
        changed = {k for k in y if x[k] != y[k]}
        if changed:
            return ROLL if changed <= CONTRACT else COHORT
        step = env["chart"]["bar_index_runtime"] - old["chart"]["bar_index_runtime"]
        time = env["snapshot"]["bar_close_ms"] - old["snapshot"]["bar_close_ms"]
        # Un indice che cresce piu' del tempo trascorso rivela uno script ripartito con altra storia.
        if step <= 0 or step * env["clock"]["bar_duration_ms"] > time:
            return RESTART
        # Nessuna ipotesi su quale rollover sia avvenuto: basta che l'epoca non sia provatamente la stessa.
        p, c = (x["chart"]["futures_live_roll_epoch"] for x in (old, env))
        if p is not None and c is not None and c < p:
            return RESTART
        if p != c or (c is None and env["chart"]["futures_continuous"]):
            return EPOCH
        return NEXT if step == 1 else LOST

    @staticmethod
    def _segment_ok(old, env) -> bool:
        """Passaggio di segmento fra due barre contigue, L640-760 del sorgente."""
        p, c = old["cvd"], env["cvd"]
        if not c["complete"]:
            return c["segment_id"] == p["segment_id"]
        if not c["continuous"]:
            return c["segment_id"] == p["segment_id"] + 1
        gap = env["snapshot"]["bar_close_ms"] - old["snapshot"]["bar_close_ms"] != env["clock"]["bar_duration_ms"]
        if gap or not p["complete"] or c["segment_id"] != p["segment_id"] or c["segment_bars"] != p["segment_bars"] + 1 \
                or c["day_key_ms"] != p["day_key_ms"]:
            return False
        numbers = c["segment_cvd"], c["trusted_delta"]
        return None in numbers or fx.close(numbers[0], (p["segment_cvd"] or 0) + numbers[1])

    @staticmethod
    def _daily_ok(old, env) -> bool:
        """Cumulato del giorno fra due barre contigue, L667-675 e L772-774. Il singolo messaggio e' gia' controllato."""
        p, c = old["cvd"], env["cvd"]
        if not c["complete"] or None in (p["day_key_ms"], c["day_key_ms"]):
            return True
        if c["day_key_ms"] != p["day_key_ms"]:
            return c["day_key_ms"] > p["day_key_ms"]
        if not c["continuous"]:
            return not c["day_valid"]
        if c["day_valid"] != p["day_valid"]:
            return False
        numbers = c["daily_cvd"], p["daily_cvd"], c["raw_delta"]
        return None in numbers or fx.close(numbers[0], numbers[1] + numbers[2])

    def _against(self, before: list[Arrival], env, decision_ms) -> tuple[str, list[tuple]]:
        """Legame con la barra precedente e contraddizioni, separando quelle certe da quelle solo possibili."""
        if not before:
            return START, [(CUMULATIVE, "CVD_PRECEDENTE_NON_RICEVUTA")]
        olds = [self._env(x) for x in before if x.raw is not None]
        links = [self._link(x, env) for x in olds]
        link, found = links[0] if len(before) == 1 else AMBIGUOUS, []
        if link not in (NEXT, AMBIGUOUS):
            found.append((CUMULATIVE, "CVD_PRECEDENTE_NON_RICEVUTA"))
        elif len(before) > 1 or not before[0].attested:
            found.append((CUMULATIVE, "CVD_PRECEDENTE_NON_ATTESTATA"))
        # Senza decisione si giudica l'intero registro: la contraddizione fra due messaggi c'e' comunque.
        sure = len(before) == 1 and (before[0].attested or decision_ms is None)
        if links == [NEXT] * len(before):
            for ok, names, certain, maybe in (
                    (self._segment_ok, fx.CVDS, "CVD_SEGMENTO_INCOERENTE", "CVD_SEGMENTO_FORSE_INCOERENTE"),
                    (self._daily_ok, ("cvd.daily_cvd",), "CVD_GIORNO_INCOERENTE", "CVD_GIORNO_FORSE_INCOERENTE")):
                if not any(ok(x, env) for x in olds):
                    found.append((names, certain if sure else maybe))
        return link, found

    # ---- scheda --------------------------------------------------------------------------------------------
    def assess(self, event_id: str, decision_ms: int | None = None) -> Card:
        _ms(decision_ms, "decision_ms")
        seen, later = self._visible(event_id, decision_ms)
        a = seen[0] if seen else self.events[event_id][0]
        after = {"versioni_successive": later}
        # Il conflitto e' certo se due versioni erano provatamente arrivate, o se si giudica l'intero registro.
        clash = [] if len(seen) < 2 else ["VERSIONI_IN_CONFLITTO" if decision_ms is None or sum(x.attested for x in seen) > 1
                                          else "VERSIONI_FORSE_IN_CONFLITTO"]
        if not seen or a.raw is None:
            # Niente del contenuto futuro deve trapelare: solo il motivo.
            why = "BARRA_NON_INVIATA_DA_PINE" if seen else "NON_ANCORA_DISPONIBILE"
            out = {}
            for k in fx.FEATURES:
                out[k] = Feature(k, "", None, API_OBSERVED, _MEANING[k], _METHOD[k], *_UNIT[k])
                out[k].add(why, *clash, timing=True)
            return Card(event_id, a.close_ms, a.receipt_ms if seen else None, decision_ms, NOT_AVAILABLE, out, after=after)
        env = self._env(a)
        s, ch = env["snapshot"], env["chart"]
        out, denied = fx.assess(env)
        why, state = clash, AVAILABLE
        sent, close, fresh = s["sent_clock_ms"], s["bar_close_ms"], s["quality"]["freshness_ms"]
        if not a.clocks:
            why.append("OROLOGI_INCOERENTI")
        if decision_ms is None or any(x.receipt_ms is None for x in seen):
            why.append("ORARI_NON_FORNITI")
        if why:
            state = UNVERIFIED
        if decision_ms is not None and decision_ms < close:
            why.append("DECISIONE_PRIMA_DELLA_CHIUSURA")
            state = NOT_AVAILABLE
        if sent - close >= env["clock"]["bar_duration_ms"]:
            why.append("EMISSIONE_TARDIVA")
        before = self._previous(a, decision_ms)
        link, found = self._against(before, env, decision_ms)
        for f in out.values():
            f.add(*why, timing=True)
        for names, code in found:
            for k in names:
                out[k].add(code, timing=True)
        identity = ev.run_identity(env)
        source = {"payload_sha256": a.sha256, "simbolo": s["symbol"], "provider": s["feed"], "timeframe": s["timeframe"],
                  "indicatore": s["indicator"], "versione": s["version"], "profilo": s["profile"],
                  "libreria_delta": "TradingView/ta/14", "volume_type": ch["volume_type"], "tipo_strumento": ch["instrument_type"],
                  "contratto": ch["futures_current_contract"], "coorte": ev.digest(repr(sorted(identity.items(), key=lambda x: x[0])))[:16],
                  "sent_clock_ms": sent, "ritardo_emissione_ms": sent - close,
                  "scarto_freshness_ms": None if fresh is None else fresh - (sent - close)}
        prev_close = before[0].close_ms if before else None
        sequence = {"legame": link, "precedente_close_ms": prev_close,
                    "precedente_attestata": len(before) == 1 and before[0].attested if before else None, "bar_index_runtime": ch["bar_index_runtime"],
                    "salto_ms": None if not before else close - prev_close - env["clock"]["bar_duration_ms"],
                    "rollover_osservato": ch["futures_roll_observed_live"], "epoca_rollover": ch["futures_live_roll_epoch"],
                    "segmento_cvd": env["cvd"]["segment_id"], "giorno_cvd_ms": env["cvd"]["day_key_ms"]}
        return Card(event_id, close, a.receipt_ms, decision_ms, state, out, source, sequence, fx.completeness(env),
                    fx.comparisons(env), {k: v for k, v in denied.items() if v}, after)

    # ---- serie causali ------------------------------------------------------------------------------------------
    def _chain_link(self, before: list[Arrival], env) -> str:
        if not before:
            return START
        return AMBIGUOUS if len(before) > 1 else self._link(self._env(before[0]), env)

    def series_as_of(self, name: str, as_of_ms: int, decisions: dict[str, int] | None = None) -> list[Group]:
        """Serie note all'istante as_of_ms. L'UNICA adatta a segnali e prove storiche.

        Punti e divisioni dipendono solo da consegne non successive al cutoff, anche per le barre senza decisione.
        Una consegna senza ricezione certa puo' solo togliere: un punto in meno o una divisione in piu', con
        certain=False. Non ammette, non unisce e non riempie un buco.

        decisions None: ogni barra e' giudicata al cutoff. Altrimenti sono punti solo le barre elencate, ciascuna
        giudicata alla propria decisione, che non puo' superare il cutoff; le altre servono solo a dividere. Un cutoff
        comune non equivale a decisioni diverse: per ripercorrere la storia richiamare la funzione a ogni decisione."""
        if name not in fx.FEATURES:
            raise KeyError(name)
        if _ms(as_of_ms, "as_of_ms") is None:
            raise ValueError("as_of_ms: obbligatorio")
        for d in (decisions or {}).values():
            if _ms(d, "decisione") is None or d > as_of_ms:
                raise ValueError("decisione assente o successiva al cutoff")
        allowed = {NEXT} if name in CUMULATIVE else {NEXT, LOST}
        mark = {"cvd.segment_cvd": "segment_id", "cvd.daily_cvd": "day_key_ms"}.get(name)
        out: list[Group] = []
        for chain in self.streams.values():
            proven, possible, tail, doubt, group = [], [], None, None, None
            for close, eid in chain:
                visible, _ = self._visible(eid, as_of_ms)
                seen = [a for a in visible if a.raw is not None]
                if not seen:
                    continue
                # D005A audit A7: un avviso di mancato invio non e' un valore, ma resta
                # una versione in conflitto con un WIRE della stessa barra. Non perderlo
                # nei legami. Solo una consegna con payload attestato puo' avanzare proven.
                env, sure = self._env(seen[0]), [a for a in visible if a.attested]
                roll = env["chart"]["futures_roll_observed_live"]
                link = ROLL if roll else self._chain_link(possible, env)
                possible = visible
                if link not in allowed:
                    doubt = doubt or link
                if not any(a.raw is not None for a in sure):
                    continue
                link = ROLL if roll else self._chain_link(proven, env)
                here = env["cvd"][mark] if mark else None
                if link in allowed and here != tail:
                    link = "SEGMENTO_O_GIORNO_DIVERSO"
                if link not in allowed or doubt:
                    group = [link if link not in allowed else doubt, link not in allowed, None]
                proven, tail, doubt = sure, here, None
                decision = as_of_ms if decisions is None else decisions.get(eid)
                if decision is None:
                    continue
                c = self.assess(eid, decision)
                f = c.features[name]
                if f.verdict == ADMITTED:
                    if group[2] is None:
                        group[2] = Group((c.source["simbolo"], c.source["coorte"], f.method, f.unit), *group[:2])
                        out.append(group[2])
                    group[2].points.append((close, f.value))
        return out

    # ---- serie retrospettive ------------------------------------------------------------------------------------
    def series(self, name: str, decisions: dict[str, int], verdicts=(ADMITTED,)) -> dict[tuple, list[tuple]]:
        """RETROSPETTIVA: le divisioni usano l'intero registro, anche consegne successive alle decisioni.

        Per analisi a posteriori. NON per segnali, prove storiche o EDGE: usare series_as_of.
        Restituisce i punti (chiusura, valore) ammessi, gia' divisi in serie che non vanno unite.
        Nuova serie a ogni cambio di coorte, contratto o epoca di rollover, a ogni ripartenza e dopo una barra in
        conflitto. Per i valori cumulati anche a ogni segmento, giorno, consegna mancante o precedente non attestata.
        I buchi restano buchi. Il legame e' controllato sia con cio' che era noto, sia con la barra vicina nel registro."""
        if name not in fx.FEATURES:
            raise KeyError(name)
        out: dict[tuple, list[tuple]] = {}
        for stream, chain in self.streams.items():
            n, last = 0, None
            for close, eid in chain:
                c = self.assess(eid, decisions.get(eid))
                if not c.source:
                    continue
                env, f = self._env(self._visible(eid, decisions.get(eid))[0][0]), c.features[name]
                links = {c.sequence["legame"]} | ({self._link(last, env)} if last else set())
                last = env
                n += not links <= {NEXT, LOST} or c.sequence["rollover_osservato"] or \
                    (name in CUMULATIVE and (LOST in links or not c.sequence["precedente_attestata"]))
                if f.verdict in verdicts:
                    tail = {"cvd.segment_cvd": c.sequence["segmento_cvd"], "cvd.daily_cvd": c.sequence["giorno_cvd_ms"]}.get(name)
                    key = (c.source["simbolo"], c.source["coorte"], f.method, f.unit, n, tail)
                    out.setdefault(key, []).append((close, f.value))
        return out

    series_retrospective = series                # stesso comportamento, nome esplicito


def incompatibilities(a: Card, fa: str, b: Card, fb: str) -> list[str]:
    """Perche' due valori non appartengono alla stessa serie. Vuoto: stessa natura, non stessa verita'."""
    x, y, out = a.features[fa], b.features[fb], []
    if not a.source or not b.source:
        return ["FONTE_NON_DISPONIBILE"]
    for k in ("simbolo", "provider", "versione", "profilo", "contratto", "volume_type", "coorte"):
        if a.source[k] != b.source[k]:
            out.append(k.upper())
    if a.sequence["epoca_rollover"] != b.sequence["epoca_rollover"] or "EPOCA_ROLLOVER_SCONOSCIUTA" in x.reasons + y.reasons:
        out.append("EPOCA_ROLLOVER")
    out += [n for n, p, q in (("METODO", x.method, y.method), ("PROVENIENZA", x.retrieval, y.retrieval),
                              ("SIGNIFICATO", x.meaning, y.meaning), ("UNITA", x.unit, y.unit)) if p != q]
    if UNKNOWN in (x.unit, y.unit) and fa != fb:
        out.append("UNITA_SCONOSCIUTA")
    if fa == fb == "cvd.segment_cvd" and a.sequence["segmento_cvd"] != b.sequence["segmento_cvd"]:
        out.append("SEGMENTO")
    if fa == fb == "cvd.daily_cvd" and a.sequence["giorno_cvd_ms"] != b.sequence["giorno_cvd_ms"]:
        out.append("GIORNO")
    return out


def _nature():
    """Natura dichiarata di ogni feature, letta da un solo punto: serve quando il contenuto non e' disponibile."""
    method = {**dict.fromkeys(fx.VOLUMES, M_VOLUME), **dict.fromkeys(fx.DELTAS, M_DELTA), **dict.fromkeys(fx.CVDS, M_CVD),
              **dict.fromkeys(fx.FP_TOTALS + fx.FP_LEVELS + fx.FP_ROWS, M_FOOTPRINT)}
    meaning = {k: DERIVED_PROXY for k in fx.FEATURES}
    meaning.update(dict.fromkeys((*fx.VOLUMES, "footprint.total"), PROVIDER_REPORTED))
    meaning.update(dict.fromkeys((*fx.DELTAS[:2], "footprint.buy", "footprint.sell", "footprint.delta", "footprint.rows"),
                                 DIRECTION_ESTIMATED))
    amount = {"footprint.total", "footprint.buy", "footprint.sell", "footprint.delta", "footprint.rows"}
    plain = {"delta.ratio", "cvd.divergences", *fx.FP_LEVELS, "footprint.delta_pct", *fx.FP_ROWS[1:]}
    unit = {k: (UNKNOWN, NOT_CERTIFIED) if k in amount else (NO_UNIT, NO_UNIT) if k in plain else (UNKNOWN, INHERITED)
            for k in fx.FEATURES}
    return method, meaning, unit


_METHOD, _MEANING, _UNIT = _nature()
