# REMURA 2.0 — R2-NEW.142 — Dieci chiusure sincrone, diagnostica per dominio
22 dicembre 2026, 10:30 CET (clock Oracle). Gruppo B.
Predecessore .141 aed354b9cc92daace04af69b16f5b9a14499d688; contesto rev159.

## Collaudo
Due CSV .137 log-only FX:EURUSD M5 regular profile-1; 60 frammenti ciascuno, 10 chiusure comuni contigue CET 09:40–10:25 incluse, nessun missing. Comparator .137 pinned SHA256 3dbc8caff83d7ba471f3b6050e39098f612cbe0d4b7af42837e761094c8a68fa, expected=10.
SHA256 CSV RC3.3 5e7ef3246b9ca072f0f8ea03cc12168ec63966726b4de6f11011fe327715ffa7
SHA256 CSV RC3.4 135dace0e4ee846f4c84576340175763d8826954acfb84be541dab4bf6e61a53
SHA256 messaggi normalizzati RC3.3 2758f220e901a8f64335fa979edc334f4f30e92f5803310b934e277c189faea0
SHA256 messaggi normalizzati RC3.4 4e5a40db724322a9c145af527aa585223b16ee46a380fd7e6b7eed5ced059e8f
Report privato /srv/remura2/private/tv-rc34-parity-142-local.json SHA256 374a5e930db2098d82a2213650d5e1a153b47a07d237bc9a625c6d560d48877d.

## Risultato
MISMATCH: 6/10 MATCH (09:40 e 09:50 full quality, 10:10/15/20/25 partial), 4 mismatch; max sequenza full quality =1. 09:45 9 differenze associate a singola riga FP con riclassificazione buy/sell (totale invariato); 09:55 8 differenze associate a singola riga FP con 1 unità buy diversa. Alle 10:00 13 differenze, quinta M1 close/volume divergenti, primi 4 M1 esatti, entrambe science false (RC3.3 OHLC incoerente; RC3.4 volume non riconciliato); 10:05 5 differenze quinta M1, entrambe OHLC incoerente e science false. M5 OHLC, volume, configurazione e gli altri input osservati coincidono nelle 10 coppie salvo M1 o FP evidenziato. Entrambe tornano lookback false dal 10:00; 30 precedenti valide e contigue richieste. CVD day partial tutte; VWAP D/W coverage true. Nessuna prova del meccanismo causale preciso (timing emissione anche identico a 10:05). Non dichiarare regressione/assenza generale di bug. Cumulativo .139–.142 13/18 MATCH (5 full non contigui, 8 partial), 5 mismatch: 3 FP input, 2 M1 input. Gate almeno 3 full contigue non raggiunto.

## Implementazione .142 — stage indipendente, NON produzione
/srv/remura2/stage-r2-new-142/ (Git remura2/stage-r2-new-142/):
- classify_parity_domains_142.py SHA256 b91eaaf39983f8ed828225a6b00e9276f53ca8424cecd9d8bff71204683056e5
- test_classify_parity_domains_142.py SHA256 aa6840cb6281abc3449004fd2a634417f69407f83b291b2eb388629b32e2d160
Sidecar read-only classifica tutti i path del comparatore in associazione ai domini di input M1 o FP effettivamente diversi (set/regex conservativi), lasciando sempre residuali non associati, senza cancellare o normalizzare alcuna differenza. Input M5 e config verificati separatamente. Canonical .137 pinned, esito/criteri invariati; associazione NON prova causale, non certificazione scientifica. Test Oracle 8/8 PASS; esecuzione reale 10 coppie, 6 MATCH, 4 OBSERVED_INPUT_ASSOCIATED_DIFFERENCES, 35 path complessivi, zero residuali nel campione; assert canonical identico a report originario. Report privato /srv/remura2/private/tv-rc34-domains-142.json SHA256 2c83eb0dd51159cc4d2afaf16e3052c10632d66cc24ac9ea5178fe1f46d3a64f. No raw provider data Git.
## Decisione .143 — Alto
Non ripetere ulteriormente stesso A/B alla cieca. Controllo negativo same-release: due schede indipendenti con IDENTICO RC3.4 QA LOG NO-ALERT, FX:EURUSD M5 regular profile-1, identici input, max12, lookback OK entrambe, 6 comuni preferibili. Conservare file separati e distinguerli A/B; non cambiare produzione. Parser .137 con versione NEW per entrambi, compare e sidecar analyze su dizionari validati; controllo di ripetibilità della stessa release, non gate di promozione RC3.4. Se input divergono anche stessa versione/context chart, forte evidenza di non determinismo osservato, causale non provata; se coincidono, nessuna conclusione definitiva di causalità. In seguito definire QA FP-vs-chart residual separato e strategia snapshot/gate in accordo con A, senza inventare volume né allentare soglie. Multifeed XAG/universe49 e alert transport, storico/repaint ancora da validare. C stato: 13/18 match e residuali 0 nelle 10 recenti, non certificato. Roadmap conservata. Nessuna modifica codice produttivo, alert, DB, collector, Worker, timer o pagine Control Center, no spese aggiuntive; RC3.3 produzione invariata, RC3.4 telemetria produzione OFF, .136 dual stage non installato.
