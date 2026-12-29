# REMURA 2.0 — FASE 011 (D.005A) — Rapporto tecnico per la revisione indipendente

Preparato da Claude per ChatGPT, 28/12/2026. **Nulla è stato eseguito in TradingView**: né compilazione, né tempi.

## Esito

| Parte | Risultato |
|---|---|
| A6, serie point-in-time | risolto con una funzione nuova; `series` conserva comportamento e risultati |
| Ottimizzazione Pine | candidato separato, uscita identica byte per byte nell'esecutore locale, meno operazioni |
| Beneficio nativo | **sconosciuto**: criteri e bench pronti in `pine/d005a/` |

## 1. A6

`Ledger.series_as_of(feature, cutoff, decisioni)`. Regole in `docs/PROVENIENZA.md`, sezione Serie.

| Tuo caso: quattro barre, una quinta ricevuta dopo | `series` | `series_as_of` al cutoff |
|---|---|---|
| prima | 4 | 4 |
| dopo la consegna futura | 2 + 2 | **4** |
| cutoff spostato oltre la ricezione | — | 2 + 2, `certain = True` |
| stessa barra senza ricezione | 2 + 2 | 2 + 2, `certain = False` |

Il tuo `audit_followup.py` dà lo stesso esito di prima, perché `series` non è cambiata.

Proprietà provate su flussi casuali con buchi, ritardi, copie, versioni diverse, epoche, coorti, rollover e ricezioni ignote:

* cancellare le consegne datate dopo il cutoff, o rimescolarle, non cambia nulla;
* aggiungere consegne senza data non aggiunge punti e non unisce gruppi.

## 2. Candidato Pine

Un solo principio nel ciclo di serializzazione: ogni token si misura una volta, ogni stringa si costruisce solo se viene usata. Diff completo: `pine/d005a/modifiche.diff`.

| Solo il ciclo, webhook simulato | 128 righe | 512 | 2048 |
|---|---:|---:|---:|
| Concatenazioni | 4599 → 2551 | 18 687 → 10 495 | 28 030 → 15 838 |
| Caratteri copiati | 109 854 → 46 522 | 439 308 → 186 312 | 653 547 → 277 149 |
| `str.length` | 6802 → 3414 | 26 382 → 13 242 | 38 356 → 19 372 |
| Tempo emulatore, rapporto mediano | 0,93 | 0,93 | 0,90 |

In **QA LOG** il beneficio è minore: le righe REF hanno bisogno del testo. `str.length` −48%, concatenazioni uguali, tempo emulatore 0,95–0,97. Con 1 riga il candidato è **più lento** di circa il 25%, centesimi di millisecondo.

Le operazioni sono esatte e ripetibili. I tempi sono dell'emulatore Python e variano di qualche punto fra esecuzioni.

**Uscita identica** (WIRE, META, REF) provata con: 14 dimensioni da 0 a 2049 righe, tre precisioni, due modalità; valori assenti e token oltre 64 caratteri; tutti e cinque gli esiti di dimensione; ogni spazio da −3 a 799 caratteri, uno per uno; due giorni con guasti, anche su tutte le variabili globali semplici.

**Reversibile**: dal candidato si torna alla RC3.5 con lo stesso SHA256. **Webhook**: nessun `alert()` nel file, l'attivazione è una costante falsa; spegnendo QA LOG non esce nulla.

Il messaggio dichiara ancora `1.0.0-rc3.5`, perché deve restare identico. Lo distinguono il titolo e l'intestazione.

## 3. Risorse e limiti

`docs/ANALISI_PINE_D005A.md`: inventario, limiti ufficiali con fonte separati da quelli interni, alternative scartate. Tre punti:

* il limite ufficiale che riguarda questo ciclo è **500 ms per ciclo e barra**; il margine reale non è noto;
* il ciclo gira **una volta per barra chiusa**: anche un buon esito non riduce molto il lavoro totale dello script;
* il prossimo spreco evidente è il nucleo del messaggio: 173 102 caratteri copiati per averne circa 7000.

## Test, con pytest

**210 superati, 0 falliti**: 135 esistenti più 75 nuovi, circa 2 minuti. Elenco: `risultati_test/fase011.txt`. I 618 precedenti non sono stati rieseguiti.

Sei errori inseriti apposta nel candidato sono tutti scoperti. Durante il lavoro ho corretto un mio errore che l'esecutore locale non vede: una variabile chiamata `na`, nome riservato in Pine. Ora un test lo controlla.

## Previsioni bloccate ora

1. **CSV reali**: `riepilogo` ancora identico byte per byte a `D004B-AGGREGATI-REAL.json`. Il comando è quello della FASE 010.
2. **Bench nativo**: `different` = 0 ovunque; tempo candidato / originale fra 0,6 e 0,95 senza REF, fra 0,85 e 1,02 con REF. È una previsione incerta. Se non si avvera si tiene la RC3.5.

## Modifiche effettive

| File | Cosa |
|---|---|
| `remura_provenance/ledger.py` | `series_as_of`, `Group`, secondo nome per `series` |
| `remura_provenance/__init__.py` | versione 0.3.0, `Group` |
| `pine/d005a/` | candidato, bench, costruttore, diff, benchmark, inventario, criteri |
| `tests/test_fase011_*.py`, `risultati_test/fase011.txt` | nuovi |
| `docs/ANALISI_PINE_D005A.md` | nuovo |
| `README.md`, `CHANGELOG.md`, `docs/PROVENIENZA.md`, questo file | testo |

Tutto il resto è identico byte per byte alla FASE 010: RC3.5, `remura_core`, `remura_lab`, VWAP, test e fixture. EDGE-001 non è nel pacchetto. Nessuna dipendenza nuova.

## Da contestare

1. **Due ritocchi in un solo intervento.** Stesso ciclo e stesso principio, ma se ne vuoi uno solo sono liste separate in `costruisci.py`: `PREFIX` aiuta in entrambe le modalità, `LAZY_ROW` quasi solo senza REF.
2. **Consegna senza data che divide**, con `certain = False`. L'alternativa è ignorarla: gruppi più lunghi, dubbio nascosto.
3. **Soglie native** 0,95 e 1,02: da approvare prima della prova.

## Limiti residui

1. L'esecutore locale non è il compilatore TradingView: candidato e bench potrebbero non compilare.
2. Il bench legge le righe da array, non dagli oggetti `volume_row`: misura il ciclo, non l'accesso al footprint nativo.
3. `series_as_of` ripercorre il registro a ogni chiamata: usarla a ogni decisione costa in proporzione al quadrato delle barre.
