# REMURA 2.0 — Gruppo D — D.004B / FASE 009 — 28/12/2026, 20:01 CET
Proprietario: Mirko. Ramo dedicato `remura2/group-d-tv-engineering-20261228`; predecessore D.004 `880d169ee3be306b72342a9c185b679d6e5dfc9c`. Stato **HOLD**: verifica reale PASS, gate avversario FAIL; candidato FASE009 non integrato e non distribuito. VWAP D.003 rimane chiuso. EDGE-001, RC3.5, alert, webhook, collector, produzione e altri gruppi non modificati. Nessun costo nuovo, nessuna chiamata a Cloudflare/Oracle in questo step; quote complessive non rivalutate.

## Identità, test e perimetro
- ZIP Claude `remura-fase9.zip`: SHA256 `188155b46f0f40a4f4042210d96ac8b22f7f668d1d97cf075abba9a7dccf7989`; 115/115 voci manifest OK. Il riepilogo esterno coincide byte per byte con quello interno.
- Diff FASE008/009: core, lab, Pine, diagnostica, risultati, fixture preesistenti e test precedenti invariati byte per byte (esclusi cache Python generati). Fixture D004-AGGREGATI identica al checkpoint. Aggiunto solo modulo provenance, test, esempi, documentazione e packaging. EDGE-001 non è nel pacchetto.
- 93 nuovi casi + 2 controlli congelati rieseguiti: 95/95 PASS in 18,12 s, tramite harness locale che esegue le funzioni, parametrizzazioni, fixture, raises e capsys richiesti; pytest non è installato, quindi **non** dichiarare una nuova esecuzione pytest nativa. Nessuna ripetizione dei 618 test precedenti. I 34 mutation test dichiarati da Claude non sono stati replicati.

## Predizioni FASE009 vs dati reali
Tre CSV privati originali già archiviati, recuperati dalla Library privata; SHA256 corrispondenti alle campagne .161/.162/.163. Comando `python3 -m remura_provenance riepilogo CSV1 CSV2 CSV3 --atteso fixtures/d004/D004-AGGREGATI.json`: exit 0, tre COINCIDE, 26 messaggi, zero errori del parser; nessun FLAG_SMENTITO/CVD_STATO_INCOERENTE/OROLOGI_INCOERENTI nei motivi. Zero esiti AMMESSA perché ricevuta/decisione non sono attestate.

| Feature | Qualità AMMESSA (non esito point-in-time) |
|---|---:|
| volume chart, M1 rows e total | 15/26 ciascuna |
| delta native raw, intrabar, ratio | 15/26 ciascuna |
| CVD raw, trusted, segment | 10/26 ciascuna |
| CVD daily | 0/26 |
| CVD divergences | 5/26 |
| footprint total/buy/sell/delta/delta_pct/POC/VAH/VAL | 26/26 ciascuna |
| footprint rows, imbalances, stack | 25/26 ciascuna |

Le sei decisioni di policy di Claude sono accettabili nel perimetro dichiarato: conflitti escludono; mismatch volume M1/M5 impone astensione chart; footprint parziale non ammette stack/imbalance; totali footprint solo separati e unità non certificata; M1 rivedibile limite, nessun tempo arbitrario; orologi incoerenti astensione, senza rilassare tolleranze. Le prove sono controlli di coerenza, non aggressor ground truth, parità, redditività o edge.

## Nuovi controesempi indipendenti (sintetici)
Riproduzione in `adversarial_d004b.py` con generatori già nel candidato. Baseline `msgs[39:41]` contigua e daily CVD ammessa. Non si aggiungono prezzi di mercato a Claude.
1. **A1 falso positivo daily CVD.** Modificare soltanto `cvd.daily_cvd` di +100000 alla barra 40, predecessore noto e contiguo. Esito attuale AMMESSA. `_segment_ok` controlla il cumulato di segmento, non il cumulato daily. Fonte Pine L667–675, L772–774: sul giorno valido daily = precedente daily + raw_delta; prima barra valida del giorno daily = raw_delta; un day_valid vero dopo invalidazione nello stesso giorno è incoerente. Verificare anche senza predecessore: distinguere non verificabile da incoerente (no nuova soglia, usare tolleranza esistente). Non dichiarare continuità verificata senza evidenza. Bloccare la feature incoerente, senza contaminare indipendenti.
2. **A2 falso positivo divergenza futura.** `price_bull=True`, `cvd_bull=True`, `pivot_close_ms=bar_close_ms+300000` sulla barra 40, lasciando resto invariato. Esito attuale AMMESSA. Pine L821/1185 usa time_close[right] e segmento continuo: pivot necessariamente passato, distanza di conferma coerente con right e durata del segmento; verificare vincolo dimostrabile, calendario/gap dove pertinenti, senza confondere pivot con decisione e senza inventare disponibilità.
3. **A3 predecessore non attestato.** Precedente con receipt=None e segment_cvd alterato +10000; corrente intatta con receipt noto e decisione successiva. Esito attuale CONTIGUA, ESCLUSA per CVD_SEGMENTO_INCOERENTE. `_previous` usa una consegna con orario ignoto come prova certa. Separare ordine temporale noto da unknown; non trasformare una possibile contraddizione in una certezza. Conservare limiti o astensione quando manca prova, e tenere separate le feature indipendenti. Test anche predecessore con orologi incoerenti, conflitto e arrivo futuro.
4. **A4 revisione retroattiva receipt ignoto.** Stesso payload esatto: prima ricezione None; scheda al tempo t+500 NON_VERIFICATA/ASTENSIONE; aggiungere duplicato ricevuto t+100000, poi ricalcolare t+500: NON_DISPONIBILE/ESCLUSA. `_visible` sovrascrive l'evento con receipt ignoto con una consegna successiva certa. Vietato dedurre che la prima consegna fosse futura. Conservare l'incertezza e invarianti point-in-time; solo evidenza temporalmente attestata disponibile alla decisione può cambiare ciò che è verificabile. Regressione anche per riemissioni solo orologio, ordini invertiti e più versioni.
5. **A5 fusione epoche rollover.** Future continuo sintetico, due rollover non consegnati, il contratto torna ipoteticamente A, epoca da 0 a 2. Stessa coorte, 10 volumi ammessi; `series` produce 1 serie invece di almeno 2. `incompatibilities` rileva epoca differente, `series` la ignora. Spezzare anche per cambio epoca (incluso decremento/restart e valore non attestato in una coorte che lo richiede), senza ipotizzare quale rollover si sia verificato. Non è un evento di mercato osservato, è un test del contratto difensivo.

## FASE 010 — incarico correttivo mirato a Claude
Allegati: `remura-fase9.zip` originale e `REMURA-D004B-FASE010-HANDOFF-20261228.zip` con checkpoint e riproduttore sintetico. Usare Sonnet, ragionamento esteso quando disponibile, senza Opus salvo nuova complicazione. Correggere A1–A5 esclusivamente in `remura_provenance` e nuovi test/docs; creare test di regressione che falliscano v1 e passino candidato. Testare invarianti punto nel tempo **con ricezioni ignote**; separare dati provati da dati dichiarati; esiti conservativi e granulari. Nessun cambio a Pine, RC3.5, core/legacy, VWAP, EDGE-001, formati wire, soglie, produzione, alert, webhook; non rilanciare 618 vecchi test. Mantenere 95 casi esistenti, e verificare nuova suite con pytest nativo su ambiente Claude. Restituire ZIP `remura-fase10.zip`, `RIEPILOGO_REVISIONE.md`, manifest SHA256, test pass/fail, diff reale, limiti residui, previsione degli aggregati reali bloccata prima del nuovo log. Dati reali restano a ChatGPT: non allegare CSV. Non cambiare aspettative D004 per far passare il candidato. ChatGPT Alto al contro-audit, Medio solo per passaggi operativi dopo PASS.

## Roadmap
D.003 VWAP nativo PASS precedente. D.004 completato: inventario provenance e confronto descrittivo. D.004B FASE009 HOLD fino alla correzione FASE010. D.005 ottimizzazione Pine e payload; D.006 Effort/Result/divergenze/assorbimento; D.007 nuova architettura modulare; D.008 proposte scientifiche al Gruppo A. Nessuna claim commerciale o di redditività.

## Riproduttore sintetico indipendente

```python
"""D.004B independent synthetic counterexamples. Run beside extracted remura-fase9/ or pass its path."""
import pathlib, sys, types
root = pathlib.Path(sys.argv[1]) if len(sys.argv)>1 else pathlib.Path(__file__).resolve().parent/'remura-fase9'
sys.path[:0] = [str(root.resolve()), str((root/'tests').resolve())]
try:
    import pytest
except ImportError:  # only decorators needed to import the synthetic generators
    p = types.ModuleType('pytest')
    p.fixture = lambda *a, **kw: lambda f: f
    p.mark = types.SimpleNamespace(parametrize=lambda *a, **kw: lambda f: f)
    sys.modules['pytest'] = p
from test_data_provenance import clean, ladder, wires, SOURCE, XAG, card, patch, why, book_of
from test_parity_provenance import futures
from remura_core.envelope_v3 import loads
from remura_provenance import Ledger
bars = clean()
for b in bars: b.footprint = ladder(b)
m = wires(SOURCE, bars, XAG)
x, old = m[40], m[39]
s = loads(x)['snapshot']; t = s['sent_clock_ms']
baseline = card(x, before=[old])
assert baseline.features['cvd.daily_cvd'].verdict == 'AMMESSA'
assert baseline.sequence['legame'] == 'CONTIGUA'
# A1: known prior day cumulative, alter only current daily_cvd.
b = card(patch(x, cvd__daily_cvd=baseline.features['cvd.daily_cvd'].value+100000), before=[old])
print('A1', b.features['cvd.daily_cvd'].verdict, sorted(why(b,'cvd.daily_cvd')))
# A2: coherent flags but an impossible pivot in the future.
b = card(patch(x, cvd__price_bull=True, cvd__cvd_bull=True, cvd__pivot_close_ms=s['bar_close_ms']+300000), before=[old])
print('A2', b.features['cvd.divergences'].verdict, sorted(why(b,'cvd.divergences')))
# A3: previous message with unknown receipt cannot establish a definite contradiction.
book = Ledger(); book.add(patch(old, cvd__segment_cvd=loads(old)['cvd']['segment_cvd']+10000), None)
eid = book.add(x,t+100); c = book.assess(eid,t+500)
print('A3', c.sequence['legame'], c.features['cvd.segment_cvd'].verdict, sorted(why(c,'cvd.segment_cvd')))
# A4: a later identical re-delivery cannot date the original unknown delivery.
book = Ledger(); eid = book.add(x,None); before = book.assess(eid,t+500)
book.add(x,t+100000); after = book.assess(eid,t+500)
print('A4', before.availability, after.availability, before.features['volume.chart'].verdict, after.features['volume.chart'].verdict)
# A5: two missed observed rolls: hypothetical return to the same contract with epoch 2.
fm = futures(simple=False,switch=(20,40),n=55)
select = fm[15:20]+[patch(z,chart__futures_current_contract=loads(fm[19])['chart']['futures_current_contract']) for z in fm[41:46]]
select = [patch(z,chart__volume_type='base') for z in select]
book,when = book_of(select); cs=[book.assess(e,when[e]) for e in when]
print('A5', [(c.source['contratto'],c.sequence['epoca_rollover'],c.sequence['legame'],c.features['volume.chart'].verdict) for c in cs],len(book.series('volume.chart',when)))

```
