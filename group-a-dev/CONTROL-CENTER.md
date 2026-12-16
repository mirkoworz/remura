# REMURA Control Center — Gruppo A — A-R2-NEW.002
16 dicembre 2026, 12:02:14 CET — esecuzione scientifica.
- Motore causal_bars.py implementato, 18 nuovi test, 30/30 suite, eseguito su Oracle con dati reali in sola lettura. Non schedulato. Nessuna nuova chiamata al provider o spesa deliberata.
- Aggregazioni causali M1/M5/M15/H1 per tempo di ricezione UTC, spread e OHLC midpoint su campioni bid/ask contemporaneamente validi; nessun fill sintetico, gap e sessioni separati. TTL provvisorio 5s, diagnostica sensibilità 2/10s. Barre osservate parziali, non complete. Nessun dato grezzo o risultato privato pubblicato. 
- Contratto CAUSAL-BARS-CONTRACT-v1.md. Ricezione non equivale al commit, primo evento post-ack può ancora essere snapshot; nessuna prova di accuratezza clock, completezza feed o edge.
- Prossimo: replay Level II locale con freshness e reset sessione, imbalance esposizione e variazioni per ID, join causale con spot; distinguere cancellazioni/aggiornamenti da eseguiti. COT as-of/revisioni e normalizzazione OI, storico M1 separato, protocollo baseline price-only vs microstruttura, costi e walk-forward. Roadmap precedente integralmente conservata sotto.
- Solo stato software per Control Center; valori e barre private su Oracle. Nessuna modifica sito pubblico, collector, database B, permessi, altri rami o servizi. 

---

# REMURA Control Center — Gruppo A — A-R2-NEW.001
15 dicembre 2026, 22:19 CET (esecuzione scientifica).
Stato: modulo quality.py programmato, collaudato con 12 test sintetici, presente su Oracle e GitHub, eseguito manualmente su database reale in sola lettura. Non schedulato. Nessun segnale, probabilità o vantaggio validato.
- Risultati preliminari: audit descrittivo di copertura, qualità temporale, Bid/Ask parziali, spread nello stesso evento, gap e sequenza; conteggi e dati privati restano su Oracle. Nessuna pubblicazione raw.
- Risultati validati: comportamento software sui 12 casi sintetici; non validazione finanziaria.
- Ipotesi: H1 anomalia frequenza aggiornamenti/spread e successivo movimento rispetto a baseline prezzo; H2 COT netto/variazione/OI e contesto intraday; H3 Effort versus Result con volume appropriato. Nessuna ipotesi finanziaria respinta o confermata.
- Interpretazioni escluse: tick come volume eseguito, Bid/Ask come ordini aggressivi, feed broker come mercato globale, percentili con storico insufficiente.
- Roadmap: COT e as-of/revisioni, spread e tick, microstruttura, assorbimento/accumulo/distribuzione, Wyckoff, VWAP con volume reale (proxy separati), CVD autentico quando disponibile, COT+intraday, confronto broker, Asia/Londra/NY con DST, L2 locale, multifonte, ML leggero solo a campione sufficiente, walk-forward con costi e Shark Score validato. Preservare confronto price-only vs feature e comune popolazione, astensioni, finestre 1/4/24h come candidati storici, test cronologico con purge/embargo, dipendenza temporale e correzione confronti multipli. 
- Prossimo: implementare aggregazioni M15 causali da tick chiusi con TTL esplicito, buchi/snapshot/reconnect separati e nessun CVD fittizio; aggiungere adapter COT latest eligible revision per cutoff e normalizzazione OI, storico ufficiale coordinato con B; fissare protocollo price-only vs microstruttura prima degli outcome.
- Ramo indipendente, zero nuove richieste provider, nessun servizio, nessun costo nuovo deliberato. Sito Control Center del Gruppo C non modificato: questo è handoff per integrazione autorizzata, non dashboard live.
