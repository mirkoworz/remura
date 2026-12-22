# REMURA 2.0 — R2-NEW.141 — Parità EURUSD: isolamento discrepanza Footprint
22 dicembre 2026, 09:34 CET (clock Oracle). Gruppo B.
Predecessore .140 b0537a80149a734eabbfd33d54a209fb0c44ef4d; contesto rev158.
Comparator .137 invariato SHA256 3dbc8caff83d7ba471f3b6050e39098f612cbe0d4b7af42837e761094c8a68fa.

## Evidenze
Due CSV .137 log-only FX:EURUSD M5 regular profile-1. RC3.3: 30 frammenti, 5 chiusure CET 08:25/30/35/40/45; RC3.4: 18 frammenti, 3 chiusure 08:20/25/30. Pacchetti integri, solo due chiusure comuni, non presumere il valore input massimo effettivamente impostato. Entrambe science eligible e lookback true, CVD day partial.
SHA256 CSV RC3.3 3d8752d888ab270a1e729405b2656792fc67330b7b2de7d68404ef450aaca6bb
SHA256 CSV RC3.4 a93350bb92c2c9b1604fa2b17d68ae03cddc50027a6f31a56bf15a1638aca9a2
SHA256 messaggi normalizzati RC3.3 38619dd60fe4294b82d6bc88ea697b027add99833b8c7fed8e6f1f2016dfa74b
SHA256 messaggi normalizzati RC3.4 fe989d4016b7bb8ca9edb20ebb6773beaeb1c90a0a1c80ca8046e2ac74d857ce
Report privato Oracle /srv/remura2/private/tv-rc34-parity-141-local.json
SHA256 988e315dff7e9da7708e8e8191e86447912774eba64f1d92440c007ac79fa5cc

## Esito e classificazione
Comparator expected=3: MISMATCH, 2 coppie comuni contigue, 1 full quality MATCH 08:25; 08:30 MISMATCH 8 campi, tutti dipendenti dal volume sell nativo FP in una riga di prezzo. M1, OHLC, configurazione normalizzata, delta intrabar, livelli, VWAP, CVD e ogni altro campo scientifico coincidono. In RC3.4 il volume FP è inferiore di 2 unità al grafico; RC3.3 coincide con volume grafico. Totali/righi FP internamente consistenti in entrambi, ma quel controllo non confronta FP total con chart volume. Verifica sorgenti QA .137 pinned: blocco request.footprint, accesso nativo buy/sell/delta/total e formula percentuale esattamente identici; RC3.4 modifica gating scan FP, non formule né granularità. Differenza osservata nei valori nativi e nella singola riga; timing emissione 6 ms differente nella barra mismatch non prova causalità. Non attribuire a bug algoritmico, non assumere feed fault certo, non correggere né imputare volume. Classificare come RAW_FOOTPRINT_INPUT_DIFFERENCE osservata, causa specifica non isolata; aggiungere in futuro diagnostica separata FP-vs-chart residual senza assumere che fonti semanticamente diverse debbano sempre coincidere. Nessuna modifica al comparator o soglia. .139+.140+.141 cumulativo: 7/8 MATCH totali, 3 full quality MATCH (2+1 non contigui), 4 partial MATCH, 1 FP input mismatch; non sommare per soddisfare gate delle almeno 3 contigue full quality. Non certificato storico/repaint/49 feed/trasporto.

## Decisione e prossima operazione .142 — Alto
Ridurre interventi manuali: su entrambe le QA confermare massimo barre per sessione=12, stessa configurazione e stato LOOKBACK OK, avviare sincronizzati prima di una chiusura M5. Raccogliere almeno 6 chiusure comuni (circa 30-35 minuti), esportare entrambi i CSV senza refresh. Comparator invariato, verificare intero run e identificare eventuale sottosequenza di almeno 3 full-quality contigue; non omettere/disconoscere mismatch. Se input FP persistono differenti, prima di ulteriori ripetizioni isolare con controlli same-version chart-vs-chart e/o classificazione deterministica comparatore per dominio; non mutare payload scientifici, non ridurre soglia e non promuovere. XAG, classi feed/49, runtime alert/consegna pending; aggiornamento A/C: 7/8 parità osservata, 3 full non contigui, un mismatch input FP, gate incompleto. 
Nessuna variazione al codice produttivo, alert, DB, collector, Worker, timer, pagine Control Center, quote Cloudflare o spese aggiuntive; RC3.3 attiva, RC3.4 telemetria produzione OFF, .136 dual stage non installato. Report privato, niente payload dei provider su Git. Roadmap intera invariata.
