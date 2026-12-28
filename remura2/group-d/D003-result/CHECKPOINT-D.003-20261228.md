# REMURA 2.0 — Gruppo D — D.003
**28 dicembre 2026, 19:00 CET** — Mirko, proprietario. Stato: `SUPERATO_LIMITATO` (numerico `ACCETTATA`, ancore `CONCORDE`). Compilazione/esecuzione diagnostica nativa evidenziata dai due Pine Logs di Mirko. Nessuna promozione RC3.6, modifica EDGE-001, produzione, alert, webhook, Oracle o Cloudflare.

## Identità e procedura
Ramo `remura2/group-d-tv-engineering-20261228`, predecessore D.002 `f3e28c2d230ac8a102f9102fa650aa4ebe864c19`.
- `pine-logs-RM OMBRA v2.csv`: SHA256 `5c32391576231c7fb500bc1fc919b1924b59ebac150bb7c13cb96e4017a4b504`, 36945 byte; Library `libfile_01580d4705488191bf5f91d590a4dfbf`.
- `pine-logs-RM Anchor D003.csv`: SHA256 `b1bc9fdb2b639d16e81c94cf0064ba13f8ef2cd339feba5ff1e6c8ba4778a73c`, 8587 byte; Library `libfile_6bed29a9cf248191b5ccb8e4fd14861d`.
- Criteri congelati SHA256 `5cab547d0968d9872f490a3fef061755982ab45cb2e80354f89e94dd5481e5e0`. Manifest D.003 6/6 PASS; eseguito `verifica_ancore_d003.py` non modificato, exit 0. `analizza_ombra.py` immutato. Nessuna riesecuzione delle campagne FASI 001–008.
- Contesto OANDA:XAUUSD M5, standard=true, supported=true, AUTO/SESSIONE, mintick 0.001. Prima/ultima barra e conteggio identici nei due log. Finestra 14/09/2026 00:00 CEST – 28/12/2026 18:50 CET, 20555 barre osservate. Nessuna certificazione di continuità del feed; si valutano le barre effettivamente osservate.

## Esito effettivo
| Misura | Giorno | Settimana |
|---|---:|---:|
| Reset ombra / riferimento | 74/74 | 15/15 |
| Campioni RST attesi / ricevuti | 74/74 | 15/15 |
| RST mancanti / estranei | 0/0 | 0/0 |
| Warm-up | 276 | 1380 |
| Ammissibili / confrontate | 20279/20279 | 19175/19175 |
| Escluse / quota | 0 / 0% | 0 / 0% |
| Valori nativi o centrati mancanti, sigma negativa | 0 | 0 |
| Ricalcolo esatto: barre | 222 | 45 |
| Errori sigma/centro/conteggio W+ | 0 | 0 |
| Massimo errore assoluto sigma W+ (campioni) | 5.440092820663267e-15 | 5.440092820663267e-15 |
| max_check_norm (soglia 1e-9) | 3.93e-14 | 4.72e-14 |
| Scarti non spiegati / zone divergenti | 0 / 0 | 0 / 0 |
| Sigma nativa spuria positiva al primo campione | 5/74 | 1/15 |
| Max sigma nativa spuria | 7.47524945837e-05 | 6.103515625e-05 |
| Massimo z assoluto nativo al primo campione | 3514.1886953175463 | 1283.4133333265781 |
| W+ sigma positiva con un'osservazione | 0 | 0 |

Le 5 anomalie D e quella W si sovrappongono il 28/12: 5 timestamp distinti, non 6 eventi indipendenti. W+ sigma=0 in ciascun caso; z/zone W+ N/D, non segnali. Il nativo può restituire una sigma positiva da cancellazione numerica pur con un'unica osservazione, quindi z non dovrebbe essere definito. Il contatore `false_zones` include una zona neutra; non significa necessariamente segnale di trading. Nessun flip di zona nelle barre con dispersione utilizzabile. Gli 89 reset e i 267 ricalcoli rappresentano due ambiti sovrapposti dello stesso feed; non campioni statistici indipendenti. Il prodotto `v*(p*p)` riproduce 53/53 D e 11/11 W dei casi discriminanti osservati, non una specifica universale di TradingView. Il confronto non certifica ogni barra con ricalcolo frazionario (solo prime tre per periodo), l'identità di sorgente tramite log falsificabili, altre condizioni/mercati, redditività o attività istituzionale.

## Decisione / prossimo step
D.003 concluso con successo limitato al perimetro congelato. Non ripetere il collaudo, non cambiare soglie. W+ candidata tecnicamente autorizzabile a successivo sviluppo isolato; non integrata in RC3.6 e non promossa. Prossimo D.004: inventario origine, unità, qualità, semantica temporale e vincoli volume/delta/CVD/footprint di RC3.5 e contratti già disponibili; distinguere nativo, stimato e inferito. **Medio** per l'inventario; Alto soltanto per decisioni matematiche o nuovi test; usare Claude su incarico mirato dopo inventario, senza riaprire VWAP. Nessun costo nuovo. Non bloccare A o alterare EDGE-001.
