# REMURA 2.0 — B — R2-NEW.102
19 dicembre 2026 20:13 CET (fine collaudo). Mirko proprietario. Host host_a388706d7f074a49. Continuità canonica .101 e precedenti; sxc_FNFYA09D rev119. Repo mirkoworz/remura ramo remura2/rebuild-20261215. A/C invariati.
## Implementazione
Nuovo collectors/ctrader_archive_adaptive_rehearsal.py (commit d990415306161cf8362acb4cd86e912439b345bd), tests/test_ctrader_archive_adaptive_rehearsal.py (04753c9d3c1828fa2d2db68bd0c422a38ed98b24). Minima estensione .101 run_role(change_batches_fn=None) default invariato (67aaec8c43a74c7316752dfe983eb5b9c14991ab); backup /srv/remura2/private/pre-102-ctrader-archive-wal-rehearsal.py.bak e Git precedente .101. Tutti3 file verificati Oracle/GitHub identici. Policy lotti16–256, iniziale128, budget lavoro12ms SOFT, yield4–24ms tra commit, maintenance busy_timeout10ms/retry con pending identico, timeout contesa30s, rollback atomico e equality per tutti i campi/identità. Decodifica fuori lock, limite effettivo stop dopo singola riga se budget superato; commit/scheduling possono eccedere. Nessuna modifica runtime.
## Test e risultati
5/5 nuovi test mirati PASS (policy bounds, restore integrale, precommit rollback/postcommit resume, identity conflict). Test precedenti acquisiti (762+5+11+5), non ripetuti. Job job_697d078978a6 succeeded exit0 138.24s, nice10. Solo extra, coorte con più contesa .101, stesso harness .101/sessione sim writer batch8/25ms, fonte reale429946, cold429932, 2 late pre-cutoff preservate, quattro fault in-process per pointer/delete/restore, snapshot reader e rollback finale esatti; 449042 record finali, fra cui 19096 sim. Nessuna perdita. Comparazione osservazionale con run precedente (non A/B simultaneo, scheduling, lunghezza test e condizioni VM possono differire).
| Metrica extra | .101 batch512 | .102 adattivo |
|---|---:|---:|
| Writer busy retry | 130 | 0 |
| Writer commit | 1188 | 2387 |
| Eventi sim | 9504 | 19096 |
| Writer max commit riuscito ms | 327.682 | 171.86 |
| Max batch delete ms | 684.753 | 102.001 |
| WAL peak campionato B | 44706152 | 18296952 |
| Tempo run ruolo s | 133.461 | 121.103 |
| Maintenance busy retry (delete+restore, esclusi fault) | non misurato | 32 |
Writer busy per1000 commit109.43→0; max batch delete -85.10%, max commit riuscito -47.55%, WAL -59.07% campionato. Nessun writer busy nel campione, NON garanzia zero contesa futura. Lock hold massimo delete 101.94ms e restore 64.323ms; budget12ms soft non deadline, scheduling/commit possibili sforamenti; max acquire 76.411ms. Delete 2289 transazioni, restore 1880, istogramma nel report. CPU 108.207s, RSS 36656KiB. Integrity/FK e baseline SHA OK, workspace rimosso; report privato /srv/remura2/private/ctrader-adaptive-rehearsal-v1.json.
## Stato e prossimi step
Collector active/running PID46977 NRestarts11 invariati; Oracle44G libero8%, RAM447MiB disponibile finale. Nessuna chiamata provider/costo nuovo, billing non ricontrollato, nessun intervento di produzione. Limiti: solo extra reale, writer simulato, primo pack legacy, no crash OS, no VACUUM o risparmio live; risultati non SLA. .103 collaudare multipack concorrente su copie con policy adattiva, pubblicazione append-only verificata e fault sulla catena, poi consolidamento/catalogo e compattazione fisica fuori dalla scrittura o migrazione coordinata. Prima di produzione readiness consumer/handoff A/C e mercato attivo. Roadmap precedente intatta: TV48 mercati futures continuativi senza Russell, 6FX alla riapertura, COT Legacy, TIC CSLT, SEC, NY Fed metadata storici, EIA 403/FRED e timer, cTrader espansione/reconnect e quote, Myfxbook e Instant Funding contatti Mirko.
