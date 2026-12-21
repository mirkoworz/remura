# REMURA 2.0 — R2-NEW.139 — Parità diagnostica RC3.3/RC3.4
21 dicembre 2026, 23:07 CET (orario osservato durante collaudo). Gruppo B.
Predecessore .138: 9d9ad8b68dbce08df5535bdb06ee6b74887ca90c.
Comparator stage .137, commit a2419d0ae03c190ffcc11fea719f20029bc6ed1a, senza modifiche.

## Evidenza ricevuta
Due CSV log-only separati, stessa configurazione FX:EURUSD M5 regular profile-1, eseguiti in due schede TradingView. RC3.3: chiusure CET 22:45/50/55; RC3.4: 22:40/45/50; ciascuno 18 frammenti, 3 pacchetti integri.
SHA256 CSV RC3.3 4c0357aeff2b84fb18b9068dd2e7865cd00a65baf42c33d79a141b8eab449a41
SHA256 CSV RC3.4 559cd4898cc9c846f98527c9cde9fcfba32a1d84a6b7273ee2861ad11b132172
SHA256 messaggi normalizzati RC3.3 7b1ac3bd7491e548ecd33b6ddda309317b662e78c856912545488c2f97a8bcd3
SHA256 messaggi normalizzati RC3.4 9bb35e07cf099a9ef2572901d07e2cab0a1326ce25cef2492fb77e74cb6ffe36

## Risultato verificato
Comparator canonico eseguito su Oracle: full run INCOMPLETE (2/3 coppie, una non appaiabile per lato). Sottoinsieme esatto 2 chiusure contigue: EQUAL_OBSERVED_FULL, 2/2 MATCH, 0 differenze scientifiche ciascuna, M1 e footprint detail identici; science eligible e lookback true, M1 e FP completi, VWAP D/W coverage true, CVD day valid false in entrambi. La normalizzazione esclude metadati di versione/runtime/temporizzazione secondo il comparator .137; non è un confronto byte-identico. Parità osservata solo su due barre, non certificazione storica, universo49, repainting o consegna alert.
Controprova stessa versione: RC3.3 archivio webhook vs RC3.3 log locale sulle medesime chiusure: MISMATCH 66/97 campi, 0 coppie full quality; prima barra M1 identico ma footprint differente, seconda barra anche ultimo M1 differente e archivio M1/M5 OHLC INCOERENTE (science false). Prime quattro M1 identiche in entrambe, archivio lookback false entrambe; log locale lookback true. Evidenza diretta di input/stato diversi tra contesti anche a parità di release. Timing/contesto resta ipotesi causale, non prova del meccanismo specifico. Nessuna evidenza di regressione scientifica RC3.4 sulle barre con input corrispondenti. Report privato Oracle /srv/remura2/private/tv-rc34-parity-139-local.json SHA256 09c4726d775a066f6e3a3719c59589960d258c93111b18c6ac8b2a94ab375c5c (non pubblicare payload provider).

## Decisione e prossima operazione
Non abbassare il gate .137: manca la terza chiusura comune. Step .140 Alto: acquisire su configurazione identica almeno 3 chiusure contigue comuni in unico trial, preferire una cattura diagnostica da 4-5 barre per tollerare sfasamento di avvio (solo impostazione log-only se disponibile; altrimenti avvio prima della stessa chiusura), senza aggiornare pagina durante cattura. Confrontare con comparator .137; conservare anche la controprova .139. Solo dopo verificare ulteriori feed, XAG e universo49, runtime alert/consegna e cause differenze chart/archivio. Non riaprire controlli precedenti già conclusi. Nessun fallback/imputazione. RC3.3 produzione invariata, RC3.4 produzione telemetria OFF, .136 dual stage non installato. Nessuna modifica a collector, DB, Worker o alert; nessun costo aggiuntivo. A/C: stato parità osservata 2/2, gate incompleto; non promuovere RC3.4. Roadmap A/B/C invariata; nessuna modifica alle pagine del Control Center.
