# CHECKPOINT R2-NEW.116 — GRUPPO B
20 dicembre 2026, ore 17:50 CET — primo ciclo reale verificato.
Host: host_a388706d7f074a49; progetto /srv/remura2.
Repository mirkoworz/remura, ramo remura2/rebuild-20261215.
Predecessore canonico: CHECKPOINT-R2-NEW.115.md; contesto sxc_FNFYA09D rev133, roadmap integralmente mantenuta. Nessun intervento sui gruppi A/C.

## Risultato operativo
Attivato il publisher archive-aware in modalità esclusivamente nativa, con il timer/servizio health già installato (5 minuti). Nessuna nuova unità, dipendenza, chiamata provider, rotazione, compattazione o riavvio del collector.
- Config: config/ctrader-archive-health.json, enabled=true, active=[], staged=due pack storici .096/.097, retained=[] esplicito. Non è un'autorizzazione di cutover; il runtime rifiuta qualsiasi catalogo attivo.
- engine/ctrader_health.py: health primario EURUSD invariato, poi adapter native-only, altrimenti percorso legacy.
- engine/ctrader_archive_health_publisher.py: batch condiviso con CLI preview ancora isolata. Report depth, capacity, market (market ultimo) scritti singolarmente e fsync; non esiste commit atomico multi-file.
- engine/ctrader_archive_health_runtime.py: config bounded 64 KiB, report fixed path, mode 0600 per file; missing/disabled -> legacy. Config/diagnostica invalida -> report market unavailable con flag per tutte le extra, senza ricertificare il timestamp; errore osservabile da systemd. In caso di errore di scrittura fisico non si garantisce pubblicazione della marcatura. Nessuna modifica alle quote.
- I tre rapporti privati aggiornano le proiezioni esistenti, preservano versioni/chiavi/flags e separano hot/catalogued/staged/retained/project_backups, inode dedup, baseline per epoca.

## Collaudo
4/4 test runtime con SQLite fixture, 7/7 regressioni publisher modificato; candidato entrypoint collaudato su fixture: primary R2-NEW.012 invariato, pubblicazione native e rollback legacy mediante enabled=false. Nessun collaudo storico estraneo ripetuto.
Prova reale job_71a6fb26d050, risultato succeeded exit 0. Avvio manuale servizio non consentito dalla policy SentinelX; nessun tentativo di aggirarla, atteso timer.
- Timer attivo 17:50:02 CET, prossimo 17:55, servizio Result=success ExecMainStatus=0, durata 0.289s. Tutti e 3 i report observed, stesso generated_us=1797785402366541, mode 0600, byte depth 3287/100000, capacity 5343/200000, market 7310/100000. Tutte le epoche manifest_sha=null; reset iniziale baseline true. Continuità seconda esecuzione già verificata su fixture .116 e preview .115, da osservare nella successiva esecuzione reale, non dichiarata ancora verificata.
- Primary R2-NEW.012, freshness review; tutti gli otto mercati conservano freshness review. Domenica, assenza di prova feed attivo, nessuna ammissione al cutover. Backfill servizio ultimo esito success/inactive; nessun avvio manuale.
- Live PID 46977, NRestarts 11, active: invariato. Free disk 46746189824 B; RAM disponibile 461635584 B. Capacità locale allocata (inode unici) 1083629568 B, hot 254775296, staged 22904832, project backups 805949440, catalogued/retained dichiarati 0. Non è la capienza filesystem complessiva né una fattura; billing_verified=false.
- Nessun database sostituito né storico cancellato; nessun costo aggiuntivo introdotto.

## Rollback amministrativo
Impostare enabled=false in config/ctrader-archive-health.json (o rinominare il file), il timer seguente torna al percorso legacy. Backup nativo: /srv/remura2/engine/ctrader_health.py.bak.20261220-164654-769313; publisher originale /srv/remura2/engine/ctrader_archive_health_publisher.py.bak.20261220-164529-597493. Ripristino via strumenti nativi del proprietario, senza stop del collector o modifica dei timer. Non è presente alcun blocco amministrativo applicativo.

## Sincronizzazione
Commit codice/config: 9e06004a41f3cfa0cec64249fc638b364e800e04. Blobs host e GitHub identici:
- config/ctrader-archive-health.json: 4c9b849b625be10c95aecaeb93ba72d6274d2d03
- engine/ctrader_archive_health_publisher.py: c832631fbfc4af5c14bb213b46c2f74eee6d49b0
- engine/ctrader_archive_health_runtime.py: 19697e482e396ef130916b999f8a2cecc7670623
- engine/ctrader_health.py: 0e1d9110e93015e20a4189ca44d5ec846cec52ca
- tests/test_ctrader_archive_health_runtime.py: 00661381efd5e98563b2e0f44ed71b321f9b8b59
Report privati, DB e credenziali non inclusi nel repository.

## Prossimo step R2-NEW.117
Ragionamento Medio: osservazione della continuità del successivo ciclo reale e prova .110 solo a mercato effettivamente aperto/traffico reale, più verifica copertura e inventario handle prima della futura rotazione extra. Non ripetere readiness a mercato chiuso; se non c'è traffico, avanzare altra attività B della roadmap senza cambiare A/C. Nessuna rotazione effettiva senza tutti i gate e livello Alto; extra prima, main condiviso e depth differiti (.113, C/A contratti privati; profondità dipendenze A non risolte). Tutti i checkpoint e le revisioni precedenti conservati.
