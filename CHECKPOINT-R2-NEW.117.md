# CHECKPOINT R2-NEW.117 — GRUPPO B
20 dicembre 2026, ore 17:56 CET. Host host_a388706d7f074a49, /srv/remura2, ramo mirkoworz/remura remura2/rebuild-20261215. Predecessore .116 contesto principale sxc_FNFYA09D rev134. Roadmap precedente intatta.

## cTrader .116: conferma continuità
Secondo ciclo automatico reale 17:55:02 CET: servizio success exit 0, durata 0.284s. Tutti e tre report observed, stesso generated_us=1797785702312041, mode 0600, baseline_reset=false (prima true), epoche native invarianti manifest_sha=null; depth 3510B, capacity 5512B, market 7479B. Tutti 8 mercati con freshness review; domenica, nessuna prova di traffico attivo. Nessuna ripetizione del test .110 a mercati chiusi. Collector PID 46977 NRestarts 11 invariati active. Nessuna rotazione, nessun cambio unità/collector. Disk 46746173440 B libero, RAM disponibile 468328448 B. 

## TradingView: preflight capacità e rollback (.090 ancora sandbox)
Implementati engine/tv_science_v3_rotation_budget.py e tests/test_tv_science_v3_rotation_budget.py. CLI read-only su source dedicato, query_only, snapshot metadata, schema real v3 e limiti raw/receipt, deadline query 8s, ultimo giorno UTC chiuso o giorno esplicito, spazio occupato fisico/sidecars + page count. Usa cap effettivo produzione 2GiB e floor esistente 12GiB. Formula prudenziale per coesistenza snapshot/journal, pack e ricostruzione rollback integrale, con margini di 16MiB per fase, 4096B per record e multipli dei dati; considerare stima NON bound dimostrato, nessuna riserva di spazio, rivalutare prima di ogni fase. Nessuna autorizzazione al cutover, nessuna migrazione o installazione in timer. 5/5 nuovi test PASS, inclusi confine floor, rifiuto giorno aperto/vuoto, cap pressure e file SHA immutato su fixture. 

Real preflight: source 432 record (raw 3352000B), DB 1884160B, ultimo giorno chiuso 2026-12-19 13 record / raw 100227B; snapshot allowance 20545536B, pack 17030918B, rollback 29019008B, scratch totale stimato 66595462B; margine dopo floor e stima 33794655610B. State estimated_space_available, live cap pressure false. Non è stima della compressione futura né garanzia a 48 strumenti; nessuna allocazione effettuata. Report privato 0600 /srv/remura2/private/tv-rotation-budget-117.json (include anche continuità cTrader). CLI: cd /srv/remura2 && python3 -m engine.tv_science_v3_rotation_budget --root /srv/remura2. Può usare --day YYYY-MM-DD. Nessun provider/API, nessuna spesa introdotta o billing verificato, nessun A/C modificato.

## Sincronizzazione
Commit codice a0e22059d8e71791a1d4d28435e8b5df32a8b64b; Oracle/Git identici:
- engine/tv_science_v3_rotation_budget.py b672f433ab9d6a8307d79ad3f770bee9a4c4dd32
- tests/test_tv_science_v3_rotation_budget.py cc9433a3d670c066002acfbb6815c4af6b5d0220
Rollback: componenti nuovi non referenziati, nessuna configurazione attiva; owner mantiene amministrazione. Report privato non in Git.

## R2-NEW.118
Medio: TV inventario consumatori effettivi del DB v3 (B, lettura), compatibilità ledger/pack con cache e query .086/.087 e guardie prima di qualunque migrazione, nessun intervento C/A. Active market QA cTrader .110 al traffico reale, verifica handle e copertura ancora aperti. Extra prima di depth e main, esclusivamente dopo gate, Alto nel caso di future modifiche live. Altre priorità e fonti della roadmap precedenti immutate.
