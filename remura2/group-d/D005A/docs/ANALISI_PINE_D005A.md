# Risorse del sorgente RC3.5 e candidato D005A

Numeri ripetibili: `python3 pine/d005a/inventario.py`, `python3 pine/d005a/benchmark.py`. "Operazioni" = contate nell'esecutore locale. **Nessuna misura di TradingView.**

## Dove va il lavoro

| Barra | Concatenazioni | Caratteri copiati | `str.length` | Lettura |
|---|---:|---:|---:|---|
| storica | 10 | 285 | 0 | la serializzazione non c'è: qui pesano richieste e calcoli |
| chiusa in tempo reale, 0 righe | 792 | 173 102 | 7 | solo il nucleo del messaggio, circa 7000 caratteri |
| chiusa in tempo reale, 400 righe | 15 322 | 624 413 | 21 337 | il ciclo delle righe è il 95% delle concatenazioni |

| Risorsa | RC3.5 | Osservazione |
|---|---|---|
| Richieste | 1 `request.security_lower_tf` M1 (L67, 7 serie), 1 `request.footprint` (L260), 1 delta nella libreria (L64) | il CVD riusa le stesse M1. Nessun duplicato eliminabile: la libreria chiede le M1 per conto suo |
| Array e mappe | 14 `array.new_*`, 1 mappa | mappa e array di riga nascono e muoiono nella barra. Nessuna crescita fra barre |
| Cicli | 12 | due proporzionali alle righe: scansione L306, serializzazione L1416. Gli altri hanno pochi giri o girano solo in QA |
| Scansione footprint | L281–331 | già limitata alle barre che la usano. Con pannelli accesi gira **a ogni aggiornamento** dell'ultima barra; con `collectorMode` acceso no |
| Pannelli | 148 celle scritte nel testo | solo sull'ultima barra; spenti da `collectorMode` |
| Messaggio | nucleo 33%, righe 67% (26 messaggi reali, dato ChatGPT) | circa 37 caratteri per riga trasmessa |

## Che cosa cambia nel candidato

Un solo principio nel ciclo di serializzazione: **ogni token si misura una volta, ogni stringa si costruisce solo se viene usata.** `pine/d005a/modifiche.diff`.

1. `tvCodecPrefix` legge le due lunghezze una volta invece che a ogni prova.
2. La riga nella codifica legacy, che quasi sempre perde, viene misurata con una somma. Il testo si costruisce solo per le righe REF o quando la codifica legacy vince.

Invariati: scelta della codifica, righe, ordine, limiti, META, REF, WIRE.

| 512 righe, solo il ciclo | QA LOG | Webhook simulato |
|---|---:|---:|
| Concatenazioni | 18 687 → 18 687 | 18 687 → 10 495 (−44%) |
| Caratteri copiati | 439 308 → 439 308 | 439 308 → 186 312 (−58%) |
| Caratteri trattenuti in array | 72 522 → 45 605 (−37%) | 45 605 → 18 688 (−59%) |
| `str.length` | 26 382 → 13 754 (−48%) | 26 382 → 13 242 (−50%) |
| `str.tostring` | 4608 → 4608 | 4608 → 3584 (−22%) |
| Tempo **emulatore**, mediana | −5% | −7% |

Tutte le dimensioni: `pine/d005a/benchmark.json`. Oltre circa 785 righe con questi dati lo spazio finisce, quindi 1024 e 2048 righe costano uguale.

**Costo noto.** Con pochissime righe (fino a 12 nelle prove) vince la codifica legacy e il candidato le rilegge: con 1 riga il ciclo costa circa il 25% in più, nell'ordine di centesimi di millisecondo nell'emulatore.

## Limiti ufficiali e limiti REMURA

Consultati il 28/12/2026.

| Limite ufficiale TradingView | Valore | RC3.5 e candidato |
|---|---|---|
| Durata di un ciclo su una barra [1] | 500 ms | è il limite che il ciclo delle righe può toccare. Margine nativo **non misurato** |
| Tempo totale dello script [1] | dipende dal piano | non misurato |
| Chiamate `request.*()` uniche [1] | 40, 64 con Ultimate | 2 esplicite più quelle della libreria |
| `request.footprint()` [1] | 1 per script, Premium o Ultimate | 1: nessuno spazio per una seconda |
| Barre intrabar [1] | 100 000 fino a Premium | 5 M1 per barra: circa 20 000 barre M5, cioè tutto lo storico Premium (20 000). Deduzione: le prime barre oltre questa soglia restano senza M1 |
| Elementi di tupla nelle richieste [1] | 127 | 7 esplicite |
| Plot [1] | 64 | 47 chiamate; alcune possono contare più di una |
| Token compilati [1] | 100 256 | non misurabili qui; il candidato aggiunge 16 righe |
| Elementi per collezione, coppie per mappa [1] | 100 000, 50 000 | al massimo 2048 righe e 12 288 token |
| Testo [2] | 40 960 caratteri | al massimo 36 000 più il prefisso del log |
| Messaggio di `alert()` [3] | 40 960 caratteri | al massimo 36 000 |
| Frequenza alert [4] | 15 in 3 minuti | 1 ogni 5 minuti per grafico |
| Pine Logs storici mostrati [5] | 10 000 | log solo in tempo reale |

| Limite interno REMURA, modificabile solo cambiando il contratto | Valore |
|---|---|
| Messaggio, riserva | 36 000 caratteri, 512 |
| Righe scandite o esaminate | 2048 |
| Token | 64 caratteri |
| Blocco di righe REF | 28 000 caratteri |
| Righe M1 trasmesse | 16 |

Tra 36 000 e 40 960 restano 4960 caratteri, circa 130 righe. L'unico messaggio reale tagliato ne ha perse 110. Usarli cambierebbe il contratto con il ricevitore: **non proposto qui**, solo segnalato.

[1] https://www.tradingview.com/pine-script-docs/writing/limitations/ · [2] https://www.tradingview.com/pine-script-docs/concepts/strings/ · [3] https://www.tradingview.com/support/solutions/43000773947-alert-name-and-message-size-limits/ · [4] https://www.tradingview.com/support/solutions/43000690939-alert-was-triggered-too-often-and-stopped/ · [5] https://www.tradingview.com/pine-script-docs/writing/debugging/

## Valutate e non fatte

* **Nucleo del messaggio** costruito aggiungendo pezzi alla stessa stringa: 173 102 caratteri copiati per averne 7000. Prossimo candidato naturale; tocca molte righe, quindi un intervento a parte.
* **Una sola passata** per scansione e serializzazione: la serializzazione ha bisogno dei risultati della scansione per calcolare lo spazio. Rischio alto, guadagno incerto.
* **Scansione a ogni aggiornamento con i pannelli accesi**: è l'unico lavoro ripetuto molte volte per barra. Si evita già oggi con `collectorMode`. Diradarla cambierebbe ciò che il pannello mostra.
* **Meno righe, storia o decimali**: escluso, sarebbe un miglioramento finto.
