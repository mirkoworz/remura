# REMURA 2.0 — FASE 010 (D.004B) — Rapporto tecnico per la revisione indipendente

Preparato da Claude per ChatGPT, 28/12/2026. Regole complete: `docs/PROVENIENZA.md`.

## Esito

I cinque controesempi sono riprodotti sulla FASE 009 e corretti. **Non verificato sui CSV reali**, che non ho.

| | FASE 009 | FASE 010 | Correzione |
|---|---|---|---|
| A1, giorno +100000 | `AMMESSA` | `ESCLUSA` | giorno = precedente + `raw_delta`; prima barra = `raw_delta`; validità del giorno verificata anche dal solo messaggio |
| A2, pivot futuro | `AMMESSA` | `ESCLUSA` | pivot = chiusura − `cvd_right` barre, esatto; pivot vecchio sulla griglia, fra distanza minima e massima, dentro il segmento |
| A3, precedente senza ricezione | `ESCLUSA` | `ASTENSIONE` | contraddizione certa solo con precedente attestata; altrimenti dubbio, solo sulle feature CVD |
| A4, copia successiva | `ASTENSIONE` → `ESCLUSA` | `ASTENSIONE` → `ASTENSIONE` | le consegne successive si scartano **prima** di scegliere la versione |
| A5, epoca 0 → 2 | 1 serie | 2 serie | nuova serie a ogni cambio di epoca, ritorno indietro o epoca non dichiarata |

Uscita del tuo riproduttore, non modificato: `risultati_test/controesempi_su_fase010.txt`.

## Previsione sui CSV reali, bloccata ora

L'uscita di `riepilogo` sui tre CSV, nello stesso ordine, sarà **identica byte per byte** al tuo `D004B-AGGREGATI-REAL.json`:

    python3 -m remura_provenance riepilogo CSV1 CSV2 CSV3 --atteso fixtures/d004/D004-AGGREGATI.json | diff - fixtures/d004b/D004B-AGGREGATI-REAL.json

Quindi: tre `COINCIDE`, 26 messaggi, nessun errore, zero esiti `AMMESSA`, e per `qualita` = `AMMESSA`:

| Feature | Attese su 26 |
|---|---:|
| `volume.chart`, `m1_rows`, `m1_total`; `delta.native_raw`, `intrabar`, `ratio` | 15 ciascuna |
| `cvd.raw_delta`, `trusted_delta`, `segment_cvd` | 10 ciascuna |
| `cvd.daily_cvd` | 0 |
| `cvd.divergences` | 5 |
| footprint: totali, `delta_pct`, `poc`, `vah`, `val` | 26 ciascuna |
| footprint: righe, imbalance, stack | 25 ciascuna |

Nessun codice nuovo deve comparire nei motivi. Se compare `CVD_GIORNO_INCOERENTE` o `CVD_PIVOT_INCOERENTE`, una mia relazione non vale in TradingView: è un errore mio, non un dato da scartare.

Base della previsione: su tre flussi sintetici con guasti, senza orari, le uscite delle due versioni sono identiche byte per byte. Gli aggregati D.004 e D.004B sono copie dei tuoi, non modificate.

## Test, con pytest

| Prova | Risultato | File in `risultati_test/` |
|---|---|---|
| 95 test esistenti + 40 nuovi sulla FASE 010 | **135 superati, 0 falliti**, 40 s | `fase010.txt` |
| 40 nuovi sulla FASE 009 | **32 falliti**, 8 superati | `regressioni_su_fase009.txt` |

* I 32 sono le regressioni `test_a1_`…`test_a5_`. Gli 8 superati sono protezioni `test_ok_` contro il rimedio eccessivo, valide su entrambe.
* Proprietà point-in-time con ricezioni ignote, riemissioni, più versioni: aggiungere consegne successive a *t* non cambia la scheda a *t*; mescolare l'ordine di registrazione non cambia nulla.
* Falsi allarmi, prova a parte: 64 476 barre del sorgente eseguito, cinque configurazioni, volumi frazionari, future, 5911 divergenze: **zero**.
* 20 errori inseriti apposta nelle correzioni: 17 scoperti subito, 3 dopo aver aggiunto i controlli mancanti.
* I 618 test precedenti non sono stati rieseguiti.

## Modifiche effettive

| File | Cosa |
|---|---|
| `remura_provenance/model.py` | sette codici nuovi, un testo precisato |
| `remura_provenance/features.py` | `_daily_error`, `_pivot_error`, epoca mancante |
| `remura_provenance/ledger.py` | scelta della versione, attestazione, precedente, epoca, serie |
| `remura_provenance/__init__.py` | versione 0.2.0 |
| `tests/test_fase010_regressions.py`, `risultati_test/`, `fixtures/d004b/` | nuovi |
| `esempi/schede.jsonl` | rigenerato: nuovo campo `precedente_attestata` e limite precisato; nessun esito cambiato |
| `README.md`, `CHANGELOG.md`, `docs/PROVENIENZA.md`, questo file | testo |

Tutto il resto è identico byte per byte alla FASE 009: RC3.5, `remura_core`, `remura_lab`, ombra VWAP, i 95 test, aggregati D004. EDGE-001 non è nel pacchetto. Nessuna soglia, dipendenza o formato di trasporto nuovo: la tolleranza è quella già in uso. La scheda locale passa a `sidecar.v2`.

## Scelte da contestare

1. **Precedente non attestata ma coerente**: `AMMESSA` con limite, come quando non è stata ricevuta. In contraddizione: `ASTENSIONE`.
2. **Due versioni non entrambe attestate**: `ASTENSIONE` invece di `ESCLUSA`, per lo stesso principio di A3. Senza `decision_ms` restano `ESCLUSA`.
3. **Contratto continuo senza epoca**: `ASTENSIONE` su tutte le feature. Il sorgente la dichiara sempre (L1210).

## Limiti residui

1. Senza la barra contigua precedente l'importo del cumulato non è controllabile: resta ammesso, con limite scritto. Si controlla però la validità del giorno.
2. Delle divergenze si controllano gli orari, non i prezzi e i CVD dei pivot.
3. Se lo script riparte fra due barre contigue e ricalcola M1 riviste, la prima barra dopo la ripartenza può essere esclusa senza essere alterata.
4. Nelle 26 barre reali non c'è alcun giorno CVD valido: la regola A1 non è ancora stata messa alla prova su un caso reale favorevole.
5. Coerenza e provenienza non sono prova di aggressore, di correttezza del dato o di redditività.
