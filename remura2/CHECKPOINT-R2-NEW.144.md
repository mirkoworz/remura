# REMURA 2.0 — R2-NEW.144 — Censimento QA archive 49 e campione raw per strato
22 dicembre 2026, 11:50 CET (clock Oracle; metadata snapshot 2026-12-22T10:50:29.806668+00:00). Gruppo B.
Predecessore .143 f460d9444288b15f1b6c9ceec93888adab9ca82d; contesto rev161.

## Implementazione e collaudo
/srv/remura2/stage-r2-new-144/ (Git remura2/stage-r2-new-144/):
- audit_tv_quality_144.py SHA256 ba14a7bdc8e21ba822f19e3ca724f6a133a31cc9d589c2bd4790173435bd0097
- test_audit_tv_quality_144.py SHA256 26d2e920d8e7461f372ae0f99e32587b451935677390816f185e40e87a75b2ff
Nuovo audit standalone read-only sullo storage view .129 e archivio compact reale .130, path /srv/remura2/private/tv-v3-production-real.sqlite; niente modifiche runtime. Census metadata limit25000 da primo burst 49 21/12 11:35 CET, exact symbol/session/profile/release/config, solo RC3.3, prelievo deterministico 32 per strato distribuiti lungo timeline, cap2000. Lettura raw SHA e metadati immutabili verificati; batch max4 con soft budget .10s, transazioni brevi perché SQLite journal DELETE. 9/9 test PASS, real audit 7.426s, max read scope osservato 135.446ms, non garanzia hard deadline; 388 scope. Report privato /srv/remura2/private/tv-quality-audit-144.json SHA256 0441690af42e94fb9ad4bd5006c2da5eb9383ef1a2f0bd24bce63c31bc9eacf2; manifesto digest dei campioni, nessun payload provider pubblicato.

## Censimento esatto dell'intervallo
13538 pacchetti RC3.3 archiviati 49 exact feed symbols/49 logici attesi; 6647 (49.1%) science_claim true, 6891 (50.9%) false, 0 unknown/conflitti; 13420 FP COMPLETE_ARRAY, 118 PARTIAL_SIZE_LIMIT (OANDA XAU108/XAG10). Censimento dei ricevuti, NON prova della percentuale consegnata o copertura di sessione. Lag mediane feed future _DL ~600–605s, non ritardo coda; mediana sent→received 2955ms complessiva. Session/config separati, slot nominali nelle discontinuità NON mancanti certificati.
Esempi (science_claim true / totale, non certificazione matematica END-TO-END):
- FOREXCOM:GER40: 0/279, 0%; ultimo close 2026-12-22T10:45:00.000Z.
- TVC:DXY: 0/270, 0%; ultimo close 2026-12-22T10:45:00.000Z.
- TVC:VIX: 0/159, 0%; ultimo close 2026-12-22T10:45:00.000Z.
- OANDA:XAUUSD: 43/279, 15.4%; ultimo close 2026-12-22T10:45:00.000Z.
- OANDA:NAS100USD: 130/279, 46.6%; ultimo close 2026-12-22T10:45:00.000Z.
- CME_MINI_DL:ES1!: 146/277, 52.7%; ultimo close 2026-12-22T10:35:00.000Z.
- FX:EURUSD: 164/292, 56.2%; ultimo close 2026-12-22T10:50:00.000Z.
- OANDA:XAGUSD: 7/10, 70%; ultimo close 2026-12-21T11:20:00.000Z.
- OANDA:US30USD: 201/279, 72%; ultimo close 2026-12-22T10:45:00.000Z.
- CME_MINI_DL:NQ1!: 202/277, 72.9%; ultimo close 2026-12-22T10:35:00.000Z.
- FX:AUDUSD: 237/291, 81.4%; ultimo close 2026-12-22T10:45:00.000Z.
## Campione raw 1546 (49 strata, 48x32 + XAG10)
777 science eligible, 1488 M1 complete, 901 OHLC reconciled, 862 volume reconciled, 849 native delta valid, 30 lookback ready (1.94%, 23 simboli con almeno uno; campione non random), CVD day valid3 (0.19%), continuous428, eligible44; VWAP day coverage629/week369. QA reason 777 OK, 587 M1/M5 OHLC INCOERENTE, 72 VOLUME M1/M5 NON RICONCILIATO, 58 M1 ASSENTI/INCOMPLETI, 52 VOLUME/LIMITE DELTA. FP available/totals/rows internally consistent1546/1546, detail complete1527/1546. FP numeric total vs chart volume: 1162 equal, 364 inferiori, 20 superiori; 136 science eligible con differenza numerica. Relazione diagnostica, non prova fonti equivalenti né nuovo gate. Tutti conteggi raw riferiti al campione deterministico, non stimatori probabilistici.
Targeted read-only su stessi digest: GER40/DXY/VIX 32 ciascuno, 96/96 chart volume=0 e FP total=0, 0 native bound OK; M1 total zero 31/32 GER40 (1 null), 32/32 DXY, 22/32 VIX (10 null). Questi feed sono candidati PRICE_ONLY/CONTEXT, non inutili o da rimuovere; conferma semantica provider necessaria, non alterare delta con zeri fittizi. XAG 10/10 PARTIAL_SIZE_LIMIT, nonzero volume, payload35631–35680B, native total rows395–1000, sent326–372, ultimo 21/12 12:20 CET; interruzione distinta da QA, causa NON provata. Va tracciata source/alert/transport/collector, senza attribuire automaticamente alla dimensione.
Post-audit live 14550 totali storici, 0 conflitti, timer waiting/active, ultimo service successful exit0, disk free 46.329GB decimali, MemAvailable454860KiB. Nessuna prova nuova di billing account; nessuna chiamata provider aggiuntiva, spesa/deploy/DB writes/alert/collector/Worker/timer/Control Center invariati, RC3.3 attiva, RC3.4 telemetry OFF, dual .136 non installato.

## Decisione .145 — Alto
Dividere flussi e qualità per componente, conservare raw: PRICE/CONTEXT vs DELTA/CVD/ER/FOOTPRINT/VWAP con gate specifici e provenienza, nessun fake data. Priorità operativa XAG stale: diagnosi read-only del percorso esistente (Edge/D1 e log disponibili, collector, alert/provider senza spesa né reset); verificare causa prima di cambiare payload. Poi progettare con A replay deterministico da snapshot immutabile e classi stato osservato/validato/provvisorio, preflight di costi e collaudo separato; non abbassare lookback o imputare dati, cTrader indipendente per verifica prezzo/contesto, non per sostituire automaticamente volume FP. Gruppo C: esporre qualità/coprertura separata per dominio, non semaforo unico; usare report privato/aggregati autorizzati, nessuna modifica ramo C in questo step. Precedenti .139–.143 restano gate incompleto; non ripetere catture manuali EURUSD. XAG/futures/49, storico/repaint/trasporto, restante roadmap A/B/C conservata. Nessun segnale trading certificato.
