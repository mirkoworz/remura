"""Vocabolario della provenienza. Nessun calcolo.

Due dimensioni separate, che non si deducono l'una dall'altra:
  provenienza  come il valore e' arrivato: API_OBSERVED, EMULATED, DERIVED, MISSING
  significato  che cosa rappresenta: PROVIDER_REPORTED, DIRECTION_ESTIMATED, DERIVED_PROXY
La categoria (osservato, emulato, stimato, derivato, mancante) e' solo la lettura congiunta delle due.
"""
from __future__ import annotations

from dataclasses import dataclass, field

API_OBSERVED, EMULATED, DERIVED, MISSING = "API_OBSERVED", "EMULATED", "DERIVED", "MISSING"
PROVIDER_REPORTED, DIRECTION_ESTIMATED, DERIVED_PROXY = "PROVIDER_REPORTED", "DIRECTION_ESTIMATED", "DERIVED_PROXY"
# Esiste solo per poterlo rifiutare: nessuna fonte gestita qui porta una prova dell'aggressore.
VERIFIED_AGGRESSOR = "VERIFIED_AGGRESSOR"
RETRIEVALS = (API_OBSERVED, EMULATED, DERIVED, MISSING)
MEANINGS = (PROVIDER_REPORTED, DIRECTION_ESTIMATED, DERIVED_PROXY)

# Metodologie: mai fuse, mai sostituite l'una all'altra.
M_VOLUME = "VOLUME_PROVIDER"
M_DELTA = "TV_TA14_REQUEST_VOLUME_DELTA_M1"        # libreria fissata dal sorgente RC3.5, riga 8
M_CVD = "REMURA_CVD_D08_SEGMENT"
M_FOOTPRINT = "TV_REQUEST_FOOTPRINT"
M_EMULATED = "EMULATED_TV_RULE"
METHODS = (M_VOLUME, M_DELTA, M_CVD, M_FOOTPRINT, M_EMULATED)

TICK, BASE, QUOTE, UNKNOWN, NO_UNIT = "TICK_VOLUME", "BASE_VOLUME", "QUOTE_VOLUME", "UNKNOWN", "NOT_APPLICABLE"
DECLARED, INHERITED, NOT_CERTIFIED = "DECLARED_BY_CHART", "INHERITED_FROM_CHART", "NOT_CERTIFIED"

PRESENT, ZERO, PARTIAL, ABSENT = "PRESENTE", "ZERO", "PARZIALE", "ASSENTE"
ADMITTED, ABSTAIN, EXCLUDED = "AMMESSA", "ASTENSIONE", "ESCLUSA"
AVAILABLE, NOT_AVAILABLE, UNVERIFIED = "DISPONIBILE", "NON_DISPONIBILE", "NON_VERIFICATA"

LIMIT, HOLD, BLOCK = "LIMITE", "ASTIENE", "ESCLUDE"
REASONS = {
    # valore
    "VALORE_ASSENTE": (BLOCK, "nessun valore: non e' zero"),
    "VALORE_NEGATIVO": (BLOCK, "volume negativo"),
    "DENOMINATORE_ZERO": (BLOCK, "rapporto non definito: volume totale zero"),
    # tempo
    "NON_ANCORA_DISPONIBILE": (BLOCK, "nessuna versione ricevuta entro la decisione"),
    "DECISIONE_PRIMA_DELLA_CHIUSURA": (BLOCK, "la barra non era chiusa al momento della decisione"),
    "ORARI_NON_FORNITI": (HOLD, "ricezione o decisione non dichiarate: non vengono dedotte da chiusura o orologio di invio"),
    "OROLOGI_INCOERENTI": (HOLD, "chiusura, invio e ricezione non sono in ordine"),
    "EMISSIONE_TARDIVA": (LIMIT, "inviata dopo la chiusura della barra successiva"),
    # identita'
    "VERSIONI_IN_CONFLITTO": (BLOCK, "stessa barra ricevuta con contenuti diversi"),
    "VERSIONI_FORSE_IN_CONFLITTO": (HOLD, "contenuti diversi, ma non e' provato che fossero gia' arrivati entrambi"),
    "BARRA_NON_INVIATA_DA_PINE": (BLOCK, "Pine ha dichiarato di non aver potuto inviare la barra"),
    "FONTE_NON_ATTESTATA": (HOLD, "valore senza envelope RC3.5: fornitore, versione e contratto non attestati"),
    "PROVIDER_INCOERENTE": (HOLD, "feed diverso dal prefisso del simbolo"),
    "SIMBOLO_NON_STANDARD": (HOLD, "simbolo del grafico diverso dal simbolo standard"),
    "ROLLOVER_OSSERVATO": (BLOCK, "cambio di contratto osservato su questa barra"),
    "CONTRATTO_SCONOSCIUTO": (HOLD, "future senza contratto corrente"),
    "EPOCA_ROLLOVER_SCONOSCIUTA": (HOLD, "contratto continuo senza epoca di rollover: il sorgente la dichiara sempre"),
    "STORIA_ROLLOVER_NON_VERIFICATA": (LIMIT, "contratto continuo: i cambi passati non sono verificati"),
    # unita' e significato
    "UNITA_SCONOSCIUTA": (HOLD, "tipo di volume non dichiarato o non riconosciuto"),
    "UNITA_FOOTPRINT_NON_CERTIFICATA": (LIMIT, "unita' e timeframe interno del footprint non dichiarati dall'API"),
    "TICK_NON_E_VOLUME_SCAMBIATO": (LIMIT, "conta aggiornamenti di prezzo, non lotti, contratti o denaro"),
    "AGGRESSORE_NON_VERIFICATO": (LIMIT, "direzione stimata dal prezzo, non dal lato che ha aggredito"),
    "PROXY_DERIVATO": (LIMIT, "elaborazione di una stima, non un'osservazione di mercato"),
    "M1_RIVEDIBILE_DOPO_CHIUSURA": (LIMIT, "R2-NEW.163: 3 barre su 8 con la quinta M1 rivista 60-70 s dopo la chiusura"),
    "EMULATO_NON_TRADINGVIEW": (LIMIT, "regola riprodotta in Python: non sostituisce il delta nativo"),
    # volume e M1
    "M1_ASSENTI_O_INCOMPLETE": (BLOCK, "le cinque M1 non sono tutte presenti e valide"),
    "RICONCILIAZIONE_IMPOSSIBILE": (HOLD, "M1 non valide: volume M5 non controllabile"),
    "VOLUME_M1_M5_DISCORDE": (BLOCK, "somma M1 diversa dal volume M5"),
    "VOLUME_M5_NON_CONFERMATO": (HOLD, "somma M1 diversa dal volume M5: non si sa quale sia definitivo"),
    "OHLC_M1_M5_DISCORDE": (BLOCK, "prezzi M1 e M5 non coincidono"),
    "FLAG_SMENTITO": (BLOCK, "flag o totale dichiarato diverso da quello ricalcolato sugli stessi dati"),
    # delta
    "DELTA_QA_NON_VALIDA": (BLOCK, "delta_qa.valid falso"),
    "SCIENCE_NON_AMMESSA": (BLOCK, "delta_qa.valid vero ma science_eligible falso"),
    "DELTA_RIPETUTO": (BLOCK, "stesso delta per almeno 12 barre"),
    # CVD
    "CVD_BARRA_INCOMPLETA": (BLOCK, "cvd.complete falso"),
    "CVD_PRIMO_DELTA_DI_SEGMENTO": (BLOCK, "primo delta dopo un'interruzione: spareggio incerto"),
    "CVD_GIORNO_NON_VALIDO": (BLOCK, "giorno non osservato per intero: finestra parziale, non un guasto"),
    "CVD_DIVERGENZA_NON_VALUTATA": (BLOCK, "segmento non idoneo: false significa non valutata, non assente"),
    "CVD_CONFIGURAZIONE_NON_VALIDA": (BLOCK, "distanze fra pivot incompatibili"),
    "CVD_STATO_INCOERENTE": (BLOCK, "campi CVD in contraddizione fra loro"),
    "CVD_NON_RIPRODOTTO": (BLOCK, "raw_delta diverso da quello ricalcolato sulle stesse M1"),
    "CVD_SEGMENTO_INCOERENTE": (BLOCK, "passaggio di segmento impossibile rispetto alla barra precedente"),
    "CVD_SEGMENTO_FORSE_INCOERENTE": (HOLD, "passaggio di segmento impossibile, ma la barra precedente non e' attestata"),
    "CVD_GIORNO_INCOERENTE": (BLOCK, "cumulato o validita' del giorno impossibili per il sorgente"),
    "CVD_GIORNO_FORSE_INCOERENTE": (HOLD, "cumulato del giorno impossibile, ma la barra precedente non e' attestata"),
    "CVD_PIVOT_INCOERENTE": (BLOCK, "orari dei pivot impossibili per distanza di conferma, separazione o durata del segmento"),
    "CVD_SEGMENTO_IN_AVVIO": (LIMIT, "segmento piu' corto dell'avvio configurato"),
    "CVD_SOLO_NEL_SEGMENTO": (LIMIT, "valore cumulato: confrontabile solo nello stesso segmento"),
    "CVD_SOLO_NEL_GIORNO": (LIMIT, "valore cumulato: confrontabile solo nello stesso giorno"),
    "CVD_PRECEDENTE_NON_RICEVUTA": (LIMIT, "barra contigua precedente non ricevuta: continuita' dichiarata solo da Pine"),
    "CVD_PRECEDENTE_NON_ATTESTATA": (LIMIT, "barra precedente senza ricezione certa o in conflitto: continuita' non verificata"),
    # footprint
    "FP_NON_DISPONIBILE": (BLOCK, "request.footprint senza dati"),
    "FP_TOTALI_INCOERENTI": (BLOCK, "buy + sell o buy - sell non tornano con total e delta"),
    "FP_RIGHE_INCOERENTI": (BLOCK, "righe sovrapposte, non valide o con somme diverse dai totali"),
    "FP_TOTALI_NON_CONFERMATI": (HOLD, "righe incoerenti con i totali: non si sa quale sia corretto"),
    "FP_RIGHE_PARZIALI": (BLOCK, "elenco tagliato: nessuna riga viene ricostruita"),
    "FP_RIGHE_NON_TRASMESSE": (BLOCK, "righe non esportate"),
    "FP_SENZA_RIGHE": (BLOCK, "footprint presente ma senza righe"),
    "FP_RIGHE_NON_CONTROLLABILI": (LIMIT, "totale o livello nativo non controllabile sulle righe trasmesse"),
    "FP_PREFISSO_OLTRE_IL_TOTALE": (BLOCK, "le righe ricevute superano gia' i totali"),
    "FP_LIVELLI_INCOERENTI": (BLOCK, "POC, VAH e VAL fuori ordine, fuori dalle righe o diversi dai loro limiti"),
}
_RANK = {LIMIT: 0, HOLD: 1, BLOCK: 2}


class ClaimError(ValueError):
    """Qualcuno ha chiesto di dichiarare verificato cio' che non lo e'."""


def outcome(reasons) -> str:
    return (ADMITTED, ABSTAIN, EXCLUDED)[max((_RANK[REASONS[r][0]] for r in reasons), default=0)]


@dataclass(slots=True)
class Feature:
    name: str
    path: str                            # campo dell'envelope: il valore resta li'
    value: object
    retrieval: str
    meaning: str
    method: str
    unit: str = NO_UNIT
    unit_basis: str = NO_UNIT
    reasons: list = field(default_factory=list)      # sul dato in se'
    timing: list = field(default_factory=list)       # su tempo, versioni e sequenza
    flags: dict = field(default_factory=dict)        # flag originali, mai corretti
    partial: bool = False

    def __post_init__(self):
        if self.meaning == VERIFIED_AGGRESSOR:
            raise ClaimError(f"{self.name}: nessuna prova dell'aggressore in queste fonti")
        if self.retrieval not in RETRIEVALS or self.meaning not in MEANINGS or self.method not in METHODS:
            raise ValueError(f"{self.name}: vocabolario")
        if self.value is None and not self.partial:
            self.retrieval = MISSING
            self.add("VALORE_ASSENTE")

    def add(self, *codes, timing=False):
        for c in codes:
            REASONS[c]                               # codice sconosciuto: errore subito
            if c not in self.reasons and c not in self.timing:
                (self.timing if timing else self.reasons).append(c)

    @property
    def state(self) -> str:
        if self.partial:
            return PARTIAL
        if self.value is None:
            return ABSENT
        return ZERO if type(self.value) in (int, float) and self.value == 0 else PRESENT

    @property
    def category(self) -> str:
        if self.retrieval == MISSING:
            return "MANCANTE"
        if self.retrieval == EMULATED:
            return "EMULATO"
        if self.retrieval == DERIVED:
            return "DERIVATO"
        return {PROVIDER_REPORTED: "OSSERVATO", DIRECTION_ESTIMATED: "STIMATO", DERIVED_PROXY: "DERIVATO"}[self.meaning]

    @property
    def quality(self) -> str:
        """Idoneita' del dato, senza considerare quando era disponibile."""
        return outcome(self.reasons)

    @property
    def verdict(self) -> str:
        return outcome(self.reasons + self.timing)

    def to_dict(self, values=False) -> dict:
        codes = self.reasons + self.timing
        out = {"percorso": self.path, "categoria": self.category, "provenienza": self.retrieval,
               "significato": self.meaning, "metodo": self.method, "unita": self.unit, "base_unita": self.unit_basis,
               "stato_valore": self.state, "qualita": self.quality, "esito": self.verdict,
               "motivi": [c for c in codes if REASONS[c][0] != LIMIT], "limiti": [c for c in codes if REASONS[c][0] == LIMIT],
               "flag_originali": self.flags}
        return {**out, "valore": self.value} if values else out
