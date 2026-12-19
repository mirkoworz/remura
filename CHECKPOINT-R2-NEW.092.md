# REMURA 2.0 — R2-NEW.092 — Gruppo B
19 dicembre 2026, 13:40 CET. Proprietario Mirko. Host ufficiale host_a388706d7f074a49.
Continuità: R2-NEW.091, checkpoint e roadmap precedenti invariati. Nessuna modifica A/C.
## Acquisizione storica CFTC effettiva
Collector esistente collectors/cot_categories.py (.052), cap locale CFTC 8 richieste/die UTC; prima zero usate oggi, dopo 6/8; riserva 2 mantenuta. Nessun nuovo costo o installazione. Test mirati 7/7 OK. Backup SQLite online privato backups/pre-092/remura.sqlite (87392256 B), integrity_check OK e FK vuoto; rollback nativo disponibile, non ripristinare globalmente senza preservare le acquisizioni successive.
Finestre [inizio,fine), risultati reali:
- TFF 2006-06-13..2011-01-01 +2615; 2011-01-01..2012-01-01 +572.
- Disaggregated 2006-06-13..2011-01-01 +714; 2011-01-01..2012-01-01 +156.
- Legacy 2015-01-01..2019-01-01 +2926; 2011-01-01..2015-01-01 +2926.
Totale +9909 nuove osservazioni; zero unchanged e zero quality flags in tutti i lotti. Nessuna riga sintetica, nessuna anomalia available/received/event nelle categorie; quick_check OK, FK vuoto.
## Stato reale database
- TFF categorie 11778, 11 contratti, 2006-06-13..2026-12-14; 1068–1071 date per contratto (112741 ha 1068; 3 assenze da verificare, non imputare).
- Disaggregated categorie 3213, 3 contratti, 2006-06-13..2026-12-14, 1071 date/contratto.
- Legacy categorie 11662, 14 contratti, 2011-01-04..2026-12-14, 833 date/contratto.
- Base TFF 7447 e Disaggregated 2031, 2014-01-07..2026-12-16.
- Totale CFTC 36131 osservazioni (categorie e base sovrapposte, non campioni indipendenti). Historical availability = first_observed_public_api, non PIT storico.
## Risorse e seguito
Oracle 48G, 3.8G usati, 44G disponibili, 8% uso; RAM 522MiB disponibili su 954MiB, swap 0. Nessun cambiamento ai servizi, worker e codice. COT storico operativo su chiamata; timer base invariato. Dopo reset UTC completare Legacy 2006-06-13..2011-01-01 in due finestre bounded <3000 righe, verificare assenze 112741, pianificare refresh delle categorie senza duplicare timer. Prossimo .093 storico Treasury TIC dopo verifica quote, poi NYFed catalogo, EIA mensile, archivio cTrader. TV compact ledger/reader/rollback e watchlist 6 FX al mercato aperto ancora pendenti; mantenere futures continuativi senza Russell. SEC6/8 già verificato .091. Tutta la roadmap precedente resta valida.
