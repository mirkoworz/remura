# Provenienza e ammissibilità: `remura_provenance`

Per ogni barra ricevuta e per ogni singola feature dice: da dove viene, che cosa misura, in quale unità, se era disponibile al momento della decisione e se è ammissibile. **Non dice se la feature predice qualcosa, né se il suo calcolo è corretto**: la correttezza è compito del verificatore di parità, il valore predittivo non è esaminato.

Offline, sola libreria standard. Il parser è `remura_core.envelope_v3`; i controlli dichiarati da Pine vengono ricalcolati con il motore congelato e la regola dei confronti osservata. Il messaggio non viene modificato.

## Due dimensioni

| Provenienza | Significato | Categoria |
|---|---|---|
| `API_OBSERVED` | `PROVIDER_REPORTED` | OSSERVATO |
| `API_OBSERVED` | `DIRECTION_ESTIMATED` | STIMATO |
| `EMULATED` | `DIRECTION_ESTIMATED` | EMULATO |
| `DERIVED`, oppure `API_OBSERVED` con `DERIVED_PROXY` | | DERIVATO |
| `MISSING` | | MANCANTE |

`VERIFIED_AGGRESSOR` esiste solo per essere rifiutato: usarlo genera `ClaimError`.

## Feature

| Metodo | Feature | Categoria | Unità |
|---|---|---|---|
| `VOLUME_PROVIDER` | `volume.chart`, `volume.m1_rows` | osservato | da `chart.volume_type` |
| | `volume.m1_total` | derivato | come sopra |
| `TV_TA14_REQUEST_VOLUME_DELTA_M1` | `delta.native_raw`, `delta.intrabar` | stimato | ereditata dal grafico |
| | `delta.ratio` | derivato | nessuna |
| `REMURA_CVD_D08_SEGMENT` | `cvd.raw_delta`, `trusted_delta`, `segment_cvd`, `daily_cvd` | derivato | ereditata dal grafico |
| | `cvd.divergences` | derivato | nessuna |
| `TV_REQUEST_FOOTPRINT` | `footprint.total` | osservato | **sconosciuta**, non certificata |
| | `footprint.buy`, `sell`, `delta`, `rows` | stimato | **sconosciuta**, non certificata |
| | `footprint.delta_pct`, `poc`, `vah`, `val`, `*_imbalances`, `*_stack` | derivato | nessuna |
| `EMULATED_TV_RULE` | `delta.emulated`, solo da `assess_bar` | emulato | dichiarata da chi chiama |

`tick`, `base`, `quote` valgono alla lettera. `n/a`, `null`, `Tick` o testi nuovi sono `UNKNOWN`: astensione per volume, delta e CVD. L'etichetta originale resta nella scheda.

## Esiti

| Esito | Quando |
|---|---|
| `AMMESSA` | nessun impedimento. I `limiti` restano scritti |
| `ASTENSIONE` | manca un'informazione per decidere: orari, unità, fonte |
| `ESCLUSA` | c'è un motivo contro: valore assente, dati discordi, barra non ancora arrivata |

`qualita` guarda solo il dato; `esito` aggiunge tempo, versioni e sequenza. Tutti i codici, con gravità e spiegazione, sono in `REASONS` (`remura_provenance/model.py`).

Regole meno ovvie:

* **Zero non è assente.** `stato_valore`: `PRESENTE`, `ZERO`, `PARZIALE`, `ASSENTE`.
* `delta_qa.valid` non basta: serve `science_eligible`. E `science_eligible` non basta: se i dati dello stesso messaggio lo smentiscono, `FLAG_SMENTITO`.
* Somma M1 diversa dal volume M5: M1, delta e CVD esclusi; `volume.chart` in astensione, perché non si sa quale dei due sia definitivo.
* Divergenza `false` con segmento non idoneo significa **non valutata**: il valore manca.
* Una divergenza si conosce alla chiusura della barra di conferma (`noto_dal_ms`), non al pivot. Dentro un segmento le barre sono contigue, quindi gli orari sono esatti: `pivot_close_ms` = chiusura − `cvd_right` barre; pivot vecchio sulla stessa griglia, fra `cvd_min_distance` e `cvd_max_distance` barre prima, dentro il segmento e dopo il suo avvio. Altrimenti `CVD_PIVOT_INCOERENTE`.
* Un giorno CVD è valido solo se il segmento è nato alla sua apertura: `segment_bars` × 5 minuti = chiusura − `day_key_ms`. Sulla prima barra il cumulato è `raw_delta`; sulle successive è il precedente più `raw_delta`, con la tolleranza della RC3.5. Altrimenti `CVD_GIORNO_INCOERENTE`, solo per `cvd.daily_cvd`.

## Tempo e versioni

`receipt_ms` e `decision_ms` vanno forniti. **Non vengono mai dedotti** da chiusura o `sent_clock_ms`. Senza, l'esito migliore è `ASTENSIONE`.

Una scheda dipende solo da ciò che era arrivato entro la decisione. Una revisione successiva non cambia la scheda precedente: compare solo in `dopo_la_decisione`. Una riemissione che cambia solo l'orologio non è una versione nuova. L'ordine di registrazione non conta.

Una consegna è **attestata** se ha un orario di ricezione e chiusura, invio e ricezione sono in ordine. Una consegna senza orario è possibile in qualunque momento, mai provata; una copia arrivata dopo la decisione non le dà una data.

| Situazione alla decisione | Codice | Esito |
|---|---|---|
| due versioni diverse, entrambe attestate | `VERSIONI_IN_CONFLITTO` | esclusa |
| due versioni diverse, non entrambe attestate | `VERSIONI_FORSE_IN_CONFLITTO` | astensione |
| barra precedente attestata e in contraddizione | `CVD_SEGMENTO_INCOERENTE`, `CVD_GIORNO_INCOERENTE` | esclusa |
| barra precedente non attestata, o in conflitto, e in contraddizione | `CVD_SEGMENTO_FORSE_INCOERENTE`, `CVD_GIORNO_FORSE_INCOERENTE` | astensione |
| barra precedente non attestata ma coerente | `CVD_PRECEDENTE_NON_ATTESTATA` | limite |
| barra contigua precedente non ricevuta | `CVD_PRECEDENTE_NON_RICEVUTA` | limite |

Le contraddizioni con la barra precedente toccano solo le feature CVD. Senza `decision_ms` si giudica l'intero registro: conflitti e contraddizioni sono certi, perché i messaggi ci sono entrambi.

## Footprint

`COMPLETE_ARRAY` è completezza del **messaggio**, non del mercato. Le righe mancanti si contano e basta. Con un elenco parziale:

| Feature | Esito |
|---|---|
| righe, conteggi di imbalance, stack | escluse, anche se Pine li ha calcolati su tutte le righe: qui non sono controllabili |
| totali, POC, VAH, VAL nativi | ammessi, con limite `FP_RIGHE_NON_CONTROLLABILI` |

Le righe ricevute possono smentire i totali, mai completarli.

## Serie

`Ledger.series(feature, decisioni)` restituisce solo punti ammessi, già divisi. Si spezza a ogni cambio di coorte, contratto o **epoca di rollover**, ripartenza dello script, rollover, barra in conflitto. I valori cumulati anche a ogni segmento, giorno, consegna mancante o precedente non attestata. Un contratto continuo senza epoca dichiarata si astiene e non viene mai unito alle barre vicine. `incompatibilities(a, x, b, y)` elenca perché due valori non vanno uniti.

I confronti fra metodi (`confronti_descrittivi`) usano condizioni e tolleranza del checkpoint D.004, hanno sempre `valore_di_prova: NESSUNO` e non influenzano alcun esito. Delta nativo e CVD leggono le stesse M1: il loro accordo non è una conferma indipendente.

## Uso

    python3 -m remura_provenance schede FILE... [--orari ORARI.jsonl] [--valori]
    python3 -m remura_provenance riepilogo FILE... [--orari ORARI.jsonl] [--atteso D004-AGGREGATI.json]

Orari, una riga per messaggio: `{"sha256": "…", "receipt_ms": …, "decision_ms": …}`. `sha256` è quello del testo dell'envelope senza `R160|WIRE|`; se lo stesso messaggio è arrivato più volte, indicare la prima ricezione.

| Uscita | `schede` | `riepilogo` |
|---|---|---|
| 0 | tutto leggibile, nessun conflitto | idem, e coincide con l'atteso |
| 1 | messaggi non validi o in conflitto | idem, oppure diverso dall'atteso |
| 2 | — | file non presente fra gli attesi |
| 3 | file o orari illeggibili | idem |

Senza `--valori` le schede non contengono valori di mercato, solo il percorso del campo. `riepilogo` contiene solo conteggi. La scheda è un file locale derivato, **non un formato di trasporto**.

    from remura_provenance import Ledger
    registro = Ledger()
    eid = registro.add(testo, receipt_ms=...)
    scheda = registro.assess(eid, decision_ms=...)
    scheda.features["delta.intrabar"].verdict

## Limiti

* Senza la barra contigua precedente, l'importo di `daily_cvd` e `segment_cvd` non è controllabile: resta ammesso, con il limite scritto.
* Delle divergenze si controllano gli orari, non i prezzi e i CVD dei pivot.
* Se lo script riparte fra due barre contigue e ricalcola M1 riviste, i cumulati possono non raccordarsi: la prima barra dopo la ripartenza viene esclusa anche se non è alterata.
* Unità di M1, delta e CVD ereditata dal grafico: stesso simbolo, ma l'envelope non la dichiara separatamente.
* `TradingView/ta/14` viene dal sorgente RC3.5, non dal messaggio.
* Una ripartenza dello script con indice per caso consecutivo non è riconoscibile, se non dal segmento CVD.
* La quinta M1 rivista dopo la chiusura (R2-NEW.163) è un limite dichiarato, non un'esclusione: il valore era quello noto in quel momento.
* Un orologio del ricevitore in ritardo su TradingView dà `OROLOGI_INCOERENTI` e astensione: serve NTP.
* cTrader, sforzo/risultato, livelli e VWAP non sono trattati.
