# REMURA 2.0 — B — R2-NEW.103
19 dicembre 2026 20:24 CET (fine collaudo). Mirko proprietario. Host host_a388706d7f074a49. Continuità canonica .102 e precedenti; sxc_FNFYA09D rev120. Repo mirkoworz/remura ramo remura2/rebuild-20261215. A/C invariati.
## Implementazione
Nuovo collectors/ctrader_archive_chain_rehearsal.py (a6fef72c1193a6cb312aa8add89d92c72d921c58), tests/test_ctrader_archive_chain_rehearsal.py (c1c2049d4d8347ba9ab695c667014123b91aa220). Estensione opzionale .102 stream_factory/pointer_guard default invariato (88169c17e39458e7fc1fbb7d934b11dc9bc4f016), backup /srv/remura2/private/pre-103-ctrader-archive-adaptive-rehearsal.py.bak; tutti3 file Oracle/GitHub identici. Nessuna modifica runtime. Copia WAL isolata, chain row con generazione + riferimenti SHA, CAS transazionale in stessa DB; append verificato range contiguo, SHA predecessor, session progression, replica hot identica per tutte le righe del nuovo pack prima di pubblicazione; politica .102 solo righe exact match, guard generazione corrente in ogni transazione. Pop last solo dopo reidratazione esatta, in ordine inverso; reader pin generazione e snapshot hot insieme, merge per identità con verifica integrale degli stream. Writer append-only sim e singolo maintenance owner; no cancellazione live. Il barrier timeout del reader è stato esteso a150s solo per collaudo reale.
## Test e risultati
6/6 nuovi mirati PASS: append pre/postcommit, gap/stale, reader pin generazione, restore guard e rollback, stale mutation, hot replica mancante rifiutata. Test precedenti acquisiti (762+5+11+5+5), non ripetuti. Job job_da3a3fa0c00f succeeded exit0 222.61s, nice10. Due spot pack temporanei prima18/12 e18–19/12 UTC 10465280B; extra reale 429946 righe,429932 cold (37441+392491) fisicamente rimosse e ripristinate sulle copie, 28856 sim,458802 finali esatti,2 late pre-cutoff preservati, zero cold originali rimasti hot prima restore. Generazioni da0→1→2→3→4, finale chain vuota. Due reader con snapshot bloccato sulla generazione1 prima append, e generazione2 prima pop, confrontati integralmente dopo switch: rispettivamente 430674 e 450634 righe; full chain 442698 righe; tutti SHA/campi esatti rispetto al baseline+sim, writer senza perdita. Sei fault boundary in-process: append pre/postcommit, delete/restore postcommit, retire pre/postcommit; pop non completamente restored rifiutato. Integrity/FK ok baseline SHA invariato.
| Metrica | Risultato |
|---|---:|
| Writer sim commit | 3607 |
| Writer busy retry | 1 |
| Writer max commit riuscito ms | 174.837 |
| Maintenance busy retry (delete+restore, esclusi fault) | 38 |
| Max batch ms | 105.119 |
| Max lock hold ms | 93.588 |
| WAL peak campionato B | 44751472 |
| CPU processo s | 194.628 |
| Max RSS KiB | 45048 |
Writer busy per1000 commit0.277 (vs .102 zero su2387 commit, .101 extra109.43); confronto non A/B. WAL maggiore del singolo pack .102 (18.3MB) in presenza reader snapshot pinned; campione non SLA. Report privato /srv/remura2/private/ctrader-multipack-wal-rehearsal-v1.json.
## Stato / limiti
Collector active/running PID46977 NRestarts11 invariati; Oracle44G libero8%, RAM451MiB disponibile finale. Nessuna nuova spesa/chiamata provider, billing non ricontrollato, workspace temporaneo rimosso; A/C invariati. Solo extra reale e writer artificiale,2 pack, fault in-process non crash OS/reboot, path e pointer sandbox non catalogo produzione. Nessuna garanzia limite latency o spazio futuro, nessun VACUUM o risparmio live.
## Prossimo .104
Catalogo/consolidamento verificabile: compattare catena pack senza perdita, mantenere intervalli/identità/metadata, misurare overhead e spazio temporaneo, sostituzione atomica del puntatore e preservare old pack finché reader precedenti conclusi; poi prova compattazione fisica fuori scrittura/migrazione coordinata, crash recovery e readiness consumer A/C, test mercato attivo. Roadmap precedente intatta: TV48 mercati futures continuativi senza Russell, 6FX alla riapertura, COT Legacy, TIC CSLT, SEC, NY Fed metadata storici, EIA 403/FRED e timer, cTrader espansione/reconnect e quote, Myfxbook e Instant Funding contatti Mirko.
