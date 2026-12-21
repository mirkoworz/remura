# REMURA 2.0 — R2-NEW.140 — Parità diagnostica EURUSD, secondo trial
21 dicembre 2026, 23:41 CET (clock Oracle). Gruppo B.
Predecessore .139: 2e3e2164879bdc372a5bf6d80a5eb64bbbb24b28, contesto rev157.
Comparator .137 invariato SHA256 3dbc8caff83d7ba471f3b6050e39098f612cbe0d4b7af42837e761094c8a68fa.

## Evidenze
Dopo impostazione QA LOG massimo 5 (istruzioni proprietario; valore effettivo non nel payload), due nuovi CSV separati FX:EURUSD M5 regular profile-1. Ognuno 23 frammenti, quattro chiusure contigue e comuni 23:25/30/35/40 CET. Nessun frammento o pacchetto mancante fra le quattro osservate. Il quinto pacchetto non è stato ricevuto, ma il confronto sulle quattro chiusure è completo.
SHA256 CSV RC3.3 c9174fad94efee8a3d46e7045832949e67ffe4d8bbc64a6bc1b54ef79ed89f73
SHA256 CSV RC3.4 faf53bd8fab4170fbcffb218821fcb5725d03072f01aa88f6fb3e905f25df4b0
SHA256 messaggi normalizzati RC3.3 0a5b426a3ef1d075a5381f387344be7399c42b4c2ef398d5e83436556f121959
SHA256 messaggi normalizzati RC3.4 9929eade66d6e97e67f48199845e030b8b42e1660da3d4423ee2e72d63e69f9b
Report privato Oracle /srv/remura2/private/tv-rc34-parity-140-local.json
SHA256 9ddc783c41f14aeb0a2c792016ec827d7833b39a828cba7ee08c15b75ce56a9d

## Esito reale
Comparator canonico expected=4: EQUAL_OBSERVED_PARTIAL; 4/4 MATCH, zero differenze dei campi scientifici normalizzati ciascuna, M1 e FP detail esatti, QA science eligible true, M1/FP completi, VWAP D/W coverage true, lookback_ready false tutte e quattro per entrambe. mean_abs_previous null; CVD day valid false; CVD segmenti 4-7, una barra invalida nel giorno per entrambe. Rollover ancoraggio NY17 avvenuto alle 23:00 CET, evidenziato dal timestamp nel payload. Pine .137 richiede 30 M5 precedenti tutte science eligible e contigue + barra corrente valida, quindi almeno 150 min di storia continua; il rollover in sé non azzera necessariamente quel lookback. La barra invalida del giorno e/o un gap sono coerenti con il mancato warmup; i pacchetti non isolano esattamente ogni barra antecedente. Nessuna evidenza di difetto di release. Alcuni calcoli/segnali non testati attivi, parità nulla non equivale a certificazione.
Cumulativo .139+.140: 6/6 MATCH, 2/6 full quality nel trial precedente, 4/6 partial nel nuovo. Non combinare i due trial non contigui per superare gate .137 delle 3 barre consecutive full quality. Soglia temporale comune acquisita; gate qualità non superato.
## Decisione
Non ripetere test di stasera a vuoto. .141 Alto: in sessione ordinaria, FX:EURUSD M5 regular con entrambe QA log-only, attendere QA LOOKBACK PRONTO = 1 (pannello LOOKBACK OK) su entrambe, poi avviare una sola cattura sincronizzata da 5, o fino a 12 se necessario, assicurandosi che il primo nuovo log sia successivo all'avvio. Almeno 3 comuni consecutive full quality; se warmup non pronto non continuare a consumare catture, lasciare il tempo alla storia valida. Comparatore e soglie invariati. In caso di successo procedere con classi feed, XAG/universo49 e trasporto/contesto chart vs archivio. CVD day partial non va imputato. A/C: 6/6 parità osservata, solo 2 full, certificazione incompleta; preservare roadmap e checkpoint.
Nessuna variazione al codice produttivo, alert, DB, collector, Worker, timer, pagine Control Center, quote Cloudflare o spese; RC3.3 attiva, RC3.4 telemetria produzione OFF, .136 dual stage non installato. Report privato, niente payload dei provider su Git.
