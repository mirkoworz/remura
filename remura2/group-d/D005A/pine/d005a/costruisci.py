#!/usr/bin/env python3
"""Costruisce il candidato D005A dalla RC3.5 congelata con sostituzioni elencate, e ne prova la reversibilita'.

  python3 pine/d005a/costruisci.py            scrive candidato, diff e bench nativo
  python3 pine/d005a/costruisci.py --verifica  controlla che i file su disco siano questi e che il ritorno dia la RC3.5
Ogni testo da sostituire deve comparire una sola volta. Solo libreria standard.
"""
import difflib
import hashlib
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
SOURCE = HERE.parents[1] / "fixtures" / "REMURA_v1.0.0-rc3.5.txt"
SHA = "60cf8eeb6ea2a0d080800eb5c300e507c95403c6cc247313435d3c092cc08283"
CANDIDATE, DIFF, BENCH = HERE / "REMURA_QA_D005A.pine", HERE / "modifiche.diff", HERE / "REMURA_BENCH_D005A.pine"

ROW = '"[" + a + "," + b + "," + c + "," + d + "," + e + "," + f + "," + str.tostring(bi) + "," + str.tostring(si) + "]"'
TOKENS = "abcdef"
READS = {"a": "down_price", "b": "up_price", "c": "buy_volume", "d": "sell_volume", "e": "delta", "f": "total_volume",
         "bi": "has_buy_imbalance", "si": "has_sell_imbalance"}

# L'ottimizzazione, un solo principio per il ciclo di serializzazione: ogni token si misura una volta, ogni stringa si
# costruisce solo se viene usata. Le due parti sono separate per poterne misurare e annullare gli effetti.
PREFIX = [
    ("    str.length(a) >= n and str.length(b) >= n and str.substring(a, 0, n) == str.substring(b, 0, n)\n",
     "    str.substring(a, 0, n) == str.substring(b, 0, n)\n"),
    ("    " + "".join(f"tvCodecSamePrefix(a,b,{n}) ? {n} : " for n in (16, 12, 8, 6, 4)) + "0\n",
     "    // D005A: lunghezze lette una volta. Il chiamato non le controlla piu': qui m >= n viene sempre prima.\n"
     "    int m = math.min(str.length(a), str.length(b))\n"
     "    " + "".join(f"m >= {n} and tvCodecSamePrefix(a,b,{n}) ? {n} : " for n in (16, 12, 8, 6, 4)) + "0\n"),
]
LAZY_ROW = [
    ("            array<string> legacyRows = array.new_string()\n            array<string> streamRows",
     "            array<string> streamRows"),
    (f"                string raw = {ROW}\n",
     "                // D005A: il testo della riga serve solo alle righe REF; la codifica legacy ne usa la lunghezza.\n"
     f"                string raw = tvQaLogMode ? {ROW} : \"\"\n"),
    ("                bool tokenBound = " + " and ".join(f"str.length({x}) > 0 and str.length({x}) <= 64" for x in TOKENS) + "\n",
     "".join(f"                int len{x.upper()} = str.length({x})\n" for x in TOKENS)
     + "                bool tokenBound = " + " and ".join(f"len{x.upper()} > 0 and len{x.upper()} <= 64" for x in TOKENS) + "\n"),
    ("                    int oldAdded = str.length(raw) + (tvLegacyN == 0 ? 0 : 1)\n",
     "                    // Lunghezza esatta della riga: 6 token, 2 parentesi, 7 virgole, true = 4 e false = 5.\n"
     "                    int rawChars = tvQaLogMode ? str.length(raw) : " + " + ".join("len" + x.upper() for x in TOKENS)
     + " + 9 + (bi ? 4 : 5) + (si ? 4 : 5)\n"
     "                    int oldAdded = rawChars + (tvLegacyN == 0 ? 0 : 1)\n"),
    ("                        array.push(legacyRows,raw)\n                        tvLegacyUsed += oldAdded\n",
     "                        tvLegacyUsed += oldAdded\n"),
    ("            else if tvLegacyN > 0\n",
     "            else if tvLegacyN > 0\n"
     "                // D005A: la codifica legacy vince. Solo ora si costruisce il suo testo, dalle stesse righe.\n"
     "                array<string> legacyRows = array.new_string()\n"
     "                for i = 0 to tvLegacyN - 1\n"
     "                    volume_row fr = array.get(fpDiagRows,i)\n"
     + "".join(f"                    string {x} = tvNum(fr.{READS[x]}())\n" for x in TOKENS)
     + "".join(f"                    bool {x} = fr.{READS[x]}()\n" for x in ("bi", "si"))
     + f"                    array.push(legacyRows,{ROW})\n"),
]
OPTIMIZATION = PREFIX + LAZY_ROW
# L'isolamento: titolo diverso e nessuna via verso il webhook. Non tocca calcoli ne' messaggio.
ISOLATION = [
    ("// REMURA v1.0.0-rc3.5 CODEC1 CANDIDATE",
     "// REMURA QA D005A: CANDIDATO DI LABORATORIO derivato dalla RC3.5, che resta invariata. Webhook e alert ASSENTI.\n"
     "// Unica differenza di calcolo: la riga legacy del footprint viene misurata, e costruita solo se serve.\n"
     "// Il messaggio dichiara ancora 1.0.0-rc3.5: deve essere identico byte per byte. Non distribuire.\n"
     "// REMURA v1.0.0-rc3.5 CODEC1 CANDIDATE"),
    ('indicator("REMURA MULTIMARKET v1.0.0-rc3.5 | 23/12/2026 11:28 CET"', 'indicator("REMURA QA D005A | candidato, webhook assente"'),
    ('bool telemetryEnabled = input.bool(false, "RC3.5 WEBHOOK — NON ABILITARE prima del via libera")\n',
     "bool telemetryEnabled = false // D005A: webhook non attivabile\n"),
    ("    else if telemetryEnabled and tvLiveCodecScope\n        alert(envelope, alert.freq_once_per_bar_close)", "    // D005A: nessun alert()"),
]


def apply(text, changes, back=False):
    for old, new in reversed(changes) if back else changes:
        if back:
            old, new = new, old
        if text.count(old) != 1:
            raise ValueError(f"{text.count(old)} occorrenze di {old[:60]!r}")
        text = text.replace(old, new)
    return text


def source() -> str:
    raw = SOURCE.read_bytes()
    if hashlib.sha256(raw).hexdigest() != SHA:
        raise ValueError("la RC3.5 non e' quella congelata")
    return raw.decode("utf-8").replace("\r\n", "\n")


def optimized() -> str:
    """RC3.5 con la sola ottimizzazione. Serve ai confronti, anche sul percorso webhook simulato."""
    return apply(source(), OPTIMIZATION)


def candidate() -> str:
    return apply(optimized(), ISOLATION)


def diff() -> str:
    return "".join(difflib.unified_diff(source().splitlines(True), candidate().splitlines(True), "RC3.5", "D005A", n=2))


# ---- bench nativo: gli stessi cicli, estratti dai due sorgenti ------------------------------------------------------
def _loop(text, name) -> str:
    a, b = text.index("    int fpSentCount = 0\n"), text.index("            bool legacyOpen = ")
    c = text.index("            fpRowsStatus := fpSentCount == fpCount")
    head = text[a:b]
    head = head[:head.index("    if hasFootprint and scienceDetailRows")]
    head = re.sub(r"    int fpBudget = .*\n", "", head)
    body = re.sub("^    ", "", text[b:c], flags=re.M)
    for k, v in READS.items():
        body = body.replace(f"fr.{v}()", f"array.get(b{k.upper()},i)")
    body = re.sub(r" *volume_row fr = .*\n", "", body)
    out = head + '    string fpRowsJson = "null"\n    if fpCount > 0\n' + body
    out = re.sub(r"\bfpBudget\b", "limit", out)
    out = re.sub(r"\btvQaLogMode\b", "wantRefs", out)
    return (f"{name}(int fpCount, int limit, bool wantRefs) =>\n{out}"
            "    [tvLegacyN, tvLegacyUsed, tvStreamN, tvStreamUsed, fpSentCount, tvSelected, fpRowsJson, tvSourceRows]\n")


def bench(new=None) -> str:
    base, new = source(), new or candidate()
    a, b = new.index("tvNum(float x) =>"), new.index("tvQuote(string x) =>")

    def codec(text, tag):
        """tvCodecSamePrefix, tvCodecPrefix e tvCodecCell di quella versione, con nome proprio."""
        return re.sub(r"\b(tvCodecSamePrefix|tvCodecPrefix|tvCodecCell)\b", rf"\1{tag}",
                      text[text.index("tvCodecSamePrefix("):text.index("bool hasSignal = isPeak or")]).rstrip() + "\n"

    def loop(text, name, tag):
        return codec(text, tag) + _loop(text, name).replace("tvCodecCell(", f"tvCodecCell{tag}(")
    c, d = new.index("tvCodecDigit(int n) =>"), new.index("tvCodecSamePrefix(")
    fields = ["legacyN", "legacyUsed", "streamN", "streamUsed", "sent", "selected", "text", "refs"]
    call = lambda who: "[" + ", ".join(who + x for x in fields) + "]"                          # noqa: E731
    same = " and ".join(f"o{x} == n{x}" for x in fields[:7])

    def branch(first, second):
        return "".join(f"        {call(who)} = {fn}(rowsN, budget, refRows)\n" for who, fn in (first, second)) + \
            f"        same := {same} and sameRows(orefs, nrefs)\n        sent := nsent\n        picked := nselected\n        chars := str.length(ntext)\n"
    old, cand = ("o", "serOriginale"), ("n", "serCandidata")
    return f'''//@version=6
// REMURA BENCH D005A — generato da costruisci.py, non modificare a mano.
// Confronta il ciclo di serializzazione della RC3.5 con quello del candidato, sulle stesse righe INVENTATE.
// Nessuna request, alert, webhook, ordine o dato di mercato. Gira sulle prime barre di un grafico qualsiasi.
// Uso: Editor Pine, Profiler attivo. Tempo = riga serOriginale contro riga serCandidata, sommando i due rami.
indicator("REMURA BENCH D005A | serializzazione", overlay=false)
int rowsN = input.int(512, "Righe footprint", options=[0, 1, 128, 512, 1024, 2048])
int budget = input.int(28500, "Caratteri disponibili", minval=0, maxval=36000)
bool refRows = input.bool(false, "Costruisci anche le righe REF (come QA LOG)")
int reps = input.int(100, "Ripetizioni (barre)", minval=2, maxval=1000)
int run = input.int(1, "Numero della prova (cambiarlo per ripetere)", minval=1, maxval=100)

{new[a:b].rstrip()}

{new[c:d].rstrip()}

var array<float> bA = array.new_float()
var array<float> bB = array.new_float()
var array<float> bC = array.new_float()
var array<float> bD = array.new_float()
var array<float> bE = array.new_float()
var array<float> bF = array.new_float()
var array<bool> bBI = array.new_bool()
var array<bool> bSI = array.new_bool()
if barstate.isfirst and rowsN > 0
    int seed = 20261228
    for i = 0 to rowsN - 1
        seed := (seed * 48271) % 2147483647
        int buy = seed % 9000
        seed := (seed * 48271) % 2147483647
        int sell = seed % 9000
        seed := (seed * 48271) % 2147483647
        array.push(bA, (300000 + i) / 100.0)
        array.push(bB, (300001 + i) / 100.0)
        array.push(bC, buy / 100.0)
        array.push(bD, sell / 100.0)
        array.push(bE, (buy - sell) / 100.0)
        array.push(bF, (buy + sell) / 100.0)
        array.push(bBI, seed % 10 == 0)
        array.push(bSI, seed % 10 == 1)

// === CICLO RC3.5 ===
{loop(base, "serOriginale", "Old")}
// === CICLO CANDIDATO ===
{loop(new, "serCandidata", "New")}
sameRows(array<string> a, array<string> b) =>
    bool ok = array.size(a) == array.size(b)
    if ok and array.size(a) > 0
        for i = 0 to array.size(a) - 1
            if array.get(a, i) != array.get(b, i)
                ok := false
                break
    ok

var int different = 0
if bar_index < reps
    bool same = true
    int sent = 0
    int chars = 0
    string picked = ""
    // Ordine alternato: nessuno dei due cicli trova sempre la memoria gia' pronta.
    if bar_index % 2 == 0
{branch(old, cand)}    else
{branch(cand, old)}    different += same ? 0 : 1
    if bar_index == reps - 1
        log.info("{{0}}", "D005A|BENCH|{{\\"run\\":" + tvInt(run) + ",\\"rows\\":" + tvInt(rowsN) + ",\\"budget\\":" + tvInt(budget) + ",\\"ref\\":" + str.tostring(refRows) + ",\\"reps\\":" + tvInt(reps) + ",\\"different\\":" + tvInt(different) + ",\\"sent\\":" + tvInt(sent) + ",\\"selected\\":\\"" + picked + "\\",\\"chars\\":" + tvInt(chars) + "}}")
plot(different, "Confronti diversi (deve restare 0)")
'''


def files() -> dict:
    crlf = lambda s: s.replace("\n", "\r\n").encode("utf-8")                                  # noqa: E731
    return {CANDIDATE: crlf(candidate()), DIFF: diff().encode("utf-8"), BENCH: bench().encode("utf-8")}


def revert(text: str) -> str:
    """Dal candidato alla RC3.5, con le stesse sostituzioni al contrario."""
    return apply(apply(text, ISOLATION, back=True), OPTIMIZATION, back=True)


def main(argv) -> int:
    if argv == ["--verifica"]:
        bad = [p.name for p, raw in files().items() if not p.exists() or p.read_bytes() != raw]
        back = revert(CANDIDATE.read_bytes().decode("utf-8").replace("\r\n", "\n")).replace("\n", "\r\n").encode("utf-8")
        same = hashlib.sha256(back).hexdigest() == SHA
        print(f"file diversi da quelli generati: {bad or 'nessuno'}; ritorno alla RC3.5: {'identico' if same else 'DIVERSO'}")
        return 0 if same and not bad else 1
    for p, raw in files().items():
        p.write_bytes(raw)
        print(hashlib.sha256(raw).hexdigest(), p.name)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
