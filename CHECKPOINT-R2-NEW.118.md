# CHECKPOINT R2-NEW.118 — GRUPPO B
20 dicembre 2026, ore 18:01 CET. Host host_a388706d7f074a49, /srv/remura2, mirkoworz/remura remura2/rebuild-20261215. Predecessore .117, contesto sxc_FNFYA09D rev135. Roadmap conservata.

## Inventario TV v3 e dipendenze
Scansione statica circoscritta a engine/collectors/systemd, /etc/systemd/system e alberi attivi A/C. Unit reale remura2-tv-science-v3-production.service usa collectors.tradingview_science_v3_production_pull, archivio nativo dedicato. Lettori B: .085 partitions (schema nativo e payload blob), .086 temp index (p.check_schema), .087 cache (schema nativo, sorgente bind, rifiuto scomparsa live), pilot audit (raw compresso direttamente). C desk_sources.py packets legge aggregate SQL metadata e synthetic=0; tv_partitions legge manifest .085 e packets.sqlite; nessuna modifica o esecuzione di C. Nessun riferimento diretto identificato in scope A, inventario statico non esaustivo di dipendenze dinamiche/handle. Writer live NON compatibile con ledger sperimentale, nessuna autorizzazione di switch. Non sostituire i file/manifest .085, non riusare cache .087 senza migrazione/rebuild esplicito, non dichiarare storage totale dal solo hot file.

## Implementazione
engine/tv_science_v3_compact_reader.py: lettore query-only per rehearsal-ledger.sqlite schema e marker synthetic .088, usa .086 SCHEMA/ingest/query/report, costruisce indice temporaneo cancellabile. Ledger autoritativo, verifica integrale pack referenziati, rifiuto path/symlink/identità/coverage/mismatch, budget 128 pack e 250k righe verificate, evita dati da pack non referenziati. Hot metadata come .086 senza audit raw integrale; raw_for verifica hot/cold digest/metadata/flag monotono per singola richiesta, cold random access verifica blocco selezionato. Nessun nuovo servizio, nessun formato attivo cambiato; adapter solo sandbox. C aggregate SQL equivalente riprodotta in B, non certificazione C runtime. Non è ancora cache persistente compatibile, non è ancora audit scientifico adapter.

## Verifica
5/5 nuovi test PASS: query/metadata/raw hot-cold, conflitto tardivo, pack orphan non visibile, pack corrotto/mancante rifiutato, cache legacy rifiuta schema rehearsal. Real proof su copia temporanea read-only source: source 432 record, date17/18/19Dec 107/312/13. Copia mista 419 cold,13 hot. .086 reale 851 input->432 unique/419 replica; .087 reale 432 unique nella cache isolata. Nuovo indice 432 unique; tutti i 432 metadati uguali, query per4 simboli uguali esclusa provenienza (hot/cold cambia), aggregati desk SQL uguali, 5 campioni payload esatti, 419 compressed NULL se LETTURA DIRETTA ledger -> pilot audit deve passare dall'adapter. Real 2.71s, source hash immutato, sandbox rimosso; report privato 0600 /srv/remura2/private/tv-compact-reader-118.json (707B). Nessun payload o secret in Git. TV servizio ultimo success exit0; cTrader PID46977 NRestarts11 active invariati. Nessun provider/expense/A-C edit; nessuna rotazione effettiva.

## Sincronizzazione
Commit codice 9dc8f7e4cdf026d8a3d3535e714e7559c579966d. Oracle/Git identici:
- engine/tv_science_v3_compact_reader.py b49eb2d73e56f7b5c389a8a618af28c62b41a8ad
- tests/test_tv_science_v3_compact_reader.py 3093527c4402d986e5ae790638416e22a9613597
Rollback: moduli nuovi non referenziati in produzione, nessuna modifica ai dati o ai configuratori. Report privato non in Git.

## R2-NEW.119
Medio: scientific audit B con resolver raw_for isolato, confrontare risultati scientifici e ritardi/conflict/counters su copia, mantenere metriche fisiche distinte da logical counts; poi cache generation-aware senza riusare vecchia binding. Continuare active QA .110 cTrader quando c'è traffico reale, inventario handle e coverage prima di cutover extra, Alto al cambio live, main/depth defer. C/A non modificare; preservare integralmente tutte le altre priorità storiche.
