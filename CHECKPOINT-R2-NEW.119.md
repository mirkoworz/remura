# CHECKPOINT R2-NEW.119 — GRUPPO B
20 dicembre 2026 ore 18:06 CET. Host host_a388706d7f074a49, /srv/remura2, mirkoworz/remura remura2/rebuild-20261215. Predecessore .118 e contesto sxc_FNFYA09D rev136. Roadmap conservata.

## Implementazione
Refactor minimale engine/tv_science_v3_pilot_audit.py: unico summarize con resolver, regole audit_payload, output legacy/versione/capacity_report immutati; nessuna unit systemd usa l'audit secondo scansione circoscritta. File precedente non presente nel ramo Git verificato 404, ora versionato. Backup nativo /srv/remura2/engine/tv_science_v3_pilot_audit.py.bak.20261220-170533-292037, blob originale 425583b2b985072f6dbde2465e7ef074c8b33aad.
Nuovo engine/tv_science_v3_compact_audit.py esclusivamente rehearsal-ledger.sqlite: usa .118 raw_for e motore comune, verifica metadata del campione in snapshot read-only, sample limit 2016, coorte esistente, missing/corrupt -> sample_integrity_or_audit_failures e status review, nessuna ricertificazione della qualità. compressed_bytes intenzionalmente null (blocchi condivisi); storage() misura ledger+sidecar e pack referenziati separatamente, esclude unreferenced/staged/backup/allocazione FS, non passa campioni a capacity_report. Nessuna previsione di edge o quote, nessuna autorizzazione al cutover. Nessun servizio o DB attivo cambiato.

## Collaudo
Prima dell'installazione prova candidate in memoria: 4/4 nuovi test + 6/6 regressioni audit modificato PASS (hot/cold, conflitti, limite, empty, missing/corrupt). Prova reale su copia isolata, confronto con codice pre-.119 dal backup più refactor nativo e adapter: tutti 13 simboli coorte, 4 osservati, 432 campioni effettivi (419 cold,13 hot), tutti i campi legacy uguali salvo timestamp di generazione e compressed_bytes (solo adapter). Nessuna differenza nei controlli, ritardi, ragioni, conflict e counters. 0 sample integrity/audit failures, 0 identity conflicts (non equivale a science_eligible o garanzia di edge). Science claim counts preservati:
- FX:EURUSD: 371 record, yes 189, no 182
- BATS:QQQ: 43 record, yes 31, no 12
- CME_MINI_DL:NQ1!: 9 record, yes 3, no 6
- CME_MINI_DL:MNQ1!: 9 record, yes 4, no 5
Real 4.874s; SHA source immutato, workspace temporaneo rimosso; report privato 0600 /srv/remura2/private/tv-compact-audit-119.json. Ledger non VACUUM 1875968B + pack 383522B = 2259490B, maggiore del DB nativo ~1.88MB; nessun risparmio fisico dimostrato in questa prova, perché non era una prova di compattazione. Prova .090 separata non ripetuta. Servizio TV success exit0; cTrader PID46977 NRestarts11 active invariati. Nessun provider/A-C/expense change.

## Sincronizzazione
Commit codice 07ecc985296c0551b2d090d16b69f6f9b2c2eaa3. Oracle/Git identici:
- engine/tv_science_v3_pilot_audit.py 08d5639a39be55e56958984395e433c5fcf361be
- engine/tv_science_v3_compact_audit.py 0622a11e15cf3e872704c01779290cbb1082b029
- tests/test_tv_science_v3_compact_audit.py 6605d259829c86abcd4db1ab2f86cb247305d69a
Rollback: restore backup audit precedente, moduli nuovi non referenziati da produzione. Report privato non in Git.

## R2-NEW.120
Medio: nuova cache persistente generation-aware per ledger compatto, separata dalla .087; fingerprint dei pack verificati, transazioni, scomparsa/ricambio generation, conflitti e query invarianti, prove solo in sandbox. Prima del cutover guardie .117, dipendenze writer e C projection/manifest, recovery e risorse; Alto per qualunque attivazione effettiva. C/A non modificare. cTrader QA .110 soltanto a traffico reale, handle/coverage gate prima dell'extra; main/depth defer. Tutte le altre priorità antecedenti immutate.
