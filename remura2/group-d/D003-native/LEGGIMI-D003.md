# REMURA — Gruppo D — D.003 — Test nativo isolato (28/12/2026)

Stato: via libera esclusivamente alla compilazione e raccolta diagnostica. Nessun alert/webhook, ordine, modifica RC3.5 o EDGE-001. Le due sorgenti Pine non sono ancora state compilate nel runtime TradingView.

1. Aprire OANDA:XAUUSD su M5, candele standard, normale sessione del simbolo. Conservare l'intervallo storico disponibile (non cambiare grafico, scroll o sessione fra le due esportazioni).
2. Creare due indicatori separati in Pine Editor, copiando integralmente `REMURA_OMBRA_VWAP_v2.pine` e `REMURA_ANCHOR_REFERENCE_D003.pine`. Per l'ombra, lasciare `AUTO`. Non creare alert. Salvare e aggiungere entrambi allo stesso grafico. Non usare la v1.
3. Se possibile, ricaricare il grafico con entrambi gli indicatori già aggiunti, così partono sul medesimo storico. Esportare dal pannello Pine Logs un CSV per ciascuno, filtrando/selezionando il rispettivo script quando necessario. Se compare un errore, fermarsi e comunicarlo con screenshot; non modificare il codice. Non concatenare più esecuzioni.
4. Consegnare entrambi i CSV a ChatGPT. Il test richiede stessa prima/ultima barra e stesso conteggio di barre, simbolo, timeframe e tipo grafico nei due riepiloghi. Se ombra e riferimento non coincidono per finestra, esito INSUFFICIENTE e si raccoglie soltanto una finestra comune, senza cambiare criteri.

## Analisi locale dopo l'export

```
python3 verifica_ancore_d003.py OMBRA.csv ANCHOR.csv
```

Il guardiano applica l'analizzatore Claude immutato con `criteri_v2.json` fissati prima del log, poi confronta i reset e i timestamp dei campioni RST con un riferimento Pine separato basato sul cambio del timeframe superiore (`timeframe.change`, documentazione TradingView: https://www.tradingview.com/pine-script-docs/faq/techniques/). La prima barra non è un reset. Considera i RST emessi solo dopo tre barre del periodo.

- `SUPERATO_LIMITATO`: numerico ACCETTATA *e* ancore concordi.
- `NON_SUPERATO_ANCORAGGIO`: reset/campioni discordi; non prova un errore matematico W+.
- `NON_SUPERATO_NUMERICO`: ancore concordi, numerico RESPINTA.
- `INSUFFICIENTE`: perimetro/finestre/coverage insufficiente.
- `LOG_NON_VALIDO`: log troncato, misto, incoerente o non analizzabile.

I due script utilizzano lo stesso feed: la verifica è indipendente nell'implementazione, non nella fonte, e non prova assenza di buchi nel feed. Un esito positivo non certifica la RC3.5, la futura RC3.6 o redditività. Le soglie originali di Claude sono inalterate. Il guardiano è stato fissato prima del nuovo log nativo.
