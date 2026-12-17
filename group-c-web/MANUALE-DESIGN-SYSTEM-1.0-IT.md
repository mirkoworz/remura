# DIRETTIVA PERMANENTE — GRUPPO C — REMURA DESIGN SYSTEM 1.0
Approvazione grafica: Mirko, 16 dicembre 2026. Archiviazione: 17 dicembre 2026.
Manuale esteso italiano, a integrazione di DESIGN-SYSTEM.md, delle direttive di progetto e dell'ultimo checkpoint effettivo. Non sostituisce la roadmap funzionale né costituisce una nuova release applicativa.

## 1. Identità grafica ufficiale
REMURA 2.0 — Institutional Intelligence. Le quattro anteprime approvate (Home desktop, Home iPhone, Shark Radar, Control Center) costituiscono il riferimento grafico permanente: piattaforma professionale di Financial Intelligence, elegante, moderna, intuitiva, non amatoriale. Riprodurre il più fedelmente possibile stile, palette, tipografia e organizzazione, adattando densità e layout allo schermo.
Le immagini sono riferimenti progettuali, non schermate operative; tutti i valori numerici illustrativi sono fittizi. Archivio canonico Oracle: directory design-references accanto a questo manuale nel workspace C. Copia di riferimento già registrata nella Libreria ChatGPT REMURA-DESIGN-SYSTEM-1.0-references.zip. Non servire i mockup come dashboard e non includerli negli asset runtime del LAB. Immagini:
- homepage-desktop.webp
- homepage-iphone.webp
- shark-radar.webp
- control-center.webp
Le dimensioni e gli SHA-256 storici sono riportati in DESIGN-SYSTEM.md. Le quattro immagini sono state ritrovate nell'archivio Oracle il 17/12/2026; non creare duplicati inutili.

## 2. Ispirazioni
Koyfin (dashboard e organizzazione finanziaria); TradingView (grafici, timeframe, watchlist); Finviz (heatmap); Bookmap (liquidità quando supportata dai dati); Quantower (Order Flow, delta, volume, footprint); Tradingster (COT); CoinGlass (anomalie); Grafana (monitoraggio); Bloomberg Terminal (completezza); Linear (eleganza e semplicità); Apple (fluidità e intuitività). Non copiare integralmente altri prodotti.

## 3. Librerie gratuite e tecnologie
CSS Grid, Flexbox, Tailwind CSS, shadcn/ui (blocchi riutilizzabili), TradingView Lightweight Charts (candlestick e grafici finanziari), Apache ECharts (heatmap, radar, gauge, statistiche), Lucide Icons, GridStack.js (pannelli spostabili e ridimensionabili), React Grid Layout come alternativa se frontend React, Inter Font, SVG, JavaScript/TypeScript, React e Vite solo se utili e compatibili, Playwright, PWA.
Preferire lo stack HTML/CSS/JS nativo già funzionante; non imporre framework soltanto per ottenere un aspetto grafico e non installare due librerie equivalenti. Prima di ogni installazione esaminare integralmente codice, licenze, obblighi NOTICE/attribuzione (Lightweight Charts incluso), dipendenze, sicurezza, manutenzione, peso bundle, costo e compatibilità. Versioni stabili e lockfile quando applicabile. Risorse locali quando possibile; niente acquisti senza consenso. I riferimenti sono opzioni, non dipendenze già installate.
Fonti tecniche:
- https://ui.shadcn.com/blocks
- https://ui.shadcn.com/docs/theming
- https://tailwindcss.com/
- https://tradingview.github.io/lightweight-charts/
- https://github.com/tradingview/lightweight-charts
- https://echarts.apache.org/
- https://lucide.dev/
- https://gridstackjs.com/
- https://rsms.me/inter/
- https://playwright.dev/
- https://developer.mozilla.org/en-US/docs/Web/Progressive_web_apps
- https://www.w3.org/TR/WCAG22/

## 4. Palette CSS ufficiale
Centralizzare in tokens.css, già presente nel frontend; confrontare e adattare senza sostituire alla cieca.
```css
:root {
  color-scheme: dark;
  --rm-bg: #071219;
  --rm-sidebar: #0B1C24;
  --rm-surface: #10252D;
  --rm-surface-hover: #15343D;
  --rm-surface-raised: #142D36;
  --rm-primary: #00E5D1;
  --rm-primary-hover: #00C4B4;
  --rm-primary-soft: rgba(0,229,209,.10);
  --rm-primary-glow: rgba(0,229,209,.16);
  --rm-text: #F1F5F9;
  --rm-text-muted: #94AAB8;
  --rm-text-on-primary: #071219;
  --rm-border: #203D46;
  --rm-positive: #00C896;
  --rm-negative: #FF4757;
  --rm-warning: #FFC107;
  --rm-info: #38BDF8;
  --rm-science: #A78BFA;
  --rm-neutral: #64748B;
  --rm-chart-grid: #19313B;
  --rm-chart-up: #00C896;
  --rm-chart-down: #FF4757;
  --rm-radius-sm: 6px;
  --rm-radius-md: 10px;
  --rm-radius-lg: 14px;
  --rm-radius-xl: 20px;
  --rm-space-1: 4px;
  --rm-space-2: 8px;
  --rm-space-3: 12px;
  --rm-space-4: 16px;
  --rm-space-5: 20px;
  --rm-space-6: 24px;
  --rm-space-8: 32px;
  --rm-sidebar-width: 232px;
  --rm-header-height: 64px;
  --rm-font: Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
  --rm-font-mono: ui-monospace, SFMono-Regular, Consolas, monospace;
  --rm-shadow: 0 4px 16px rgba(0,0,0,.24);
}
```
Turchese identità/navigazione, verde rialzo/stato positivo, rosso ribasso/errore, giallo attenzione, viola scienza, azzurro informazione, grigio neutro/mancante. Aggiungere testi/icone, non affidarsi solo al colore; severità e direzione finanziaria sono concetti distinti.

## 5. Stile grafico e tipografia
Sfondo petrolio quasi nero, pannelli leggermente rialzati, bordi sottili, angoli 10–14px, gradienti e bagliori discreti, icone vettoriali coerenti, animazioni 150–250ms, prefers-reduced-motion, numeri tabulari (font-variant-numeric: tabular-nums), spaziature 4/8/12/16/20/24/32px. Titoli pagina 26–32px, titoli pannelli 15–18px, KPI 24–32px, testi 14–16px, secondari 12–13px. Font Inter locale o fallback di sistema. Aree touch 44px quando possibile. Contrasto WCAG AA da verificare, focus visibile, navigazione tastiera. Tema chiaro successivo. Logo originale SVG: linea finanziaria ascendente/pinna squalo turchese, REMURA 2.0 e Institutional Intelligence; favicon, logo compatto e icone PWA.

## 6. Struttura CSS e script condivisi
Adattare allo stack effettivo senza duplicazioni. CSS indicativi: tokens.css, reset.css, base.css, layout.css, components.css, charts.css, responsive.css, animations.css, themes.css. JS/TS indicativi: app, navigation, api-client, market-data, charts/chart-adapter, heatmap, shark-radar/signal-adapter, control-center/system-status, quota-service, data-quality/data-freshness, realtime, preferences, version, formatters, timezone, validation. Separare componenti, pagine, servizi, utilità, test (responsive, integration, visual, performance) e documentazione (design system, components, data contracts, third-party licenses, deployment, rollback).
CSS base progettuale, NON collaudato sul frontend reale come sostituzione; conservare i breakpoint effettivi verificati, adattare gli esempi:
```css
*, *::before, *::after { box-sizing: border-box; }
body {
  margin: 0;
  background: var(--rm-bg);
  color: var(--rm-text);
  font-family: var(--rm-font);
}
.app-shell {
  display: grid;
  grid-template-columns: var(--rm-sidebar-width) minmax(0,1fr);
  min-height: 100dvh;
}
.sidebar {
  background: var(--rm-sidebar);
  border-right: 1px solid var(--rm-border);
}
.main-content { min-width: 0; padding: var(--rm-space-5); }
.dashboard-grid {
  display: grid;
  grid-template-columns: repeat(12,minmax(0,1fr));
  gap: var(--rm-space-4);
}
.card {
  min-width: 0;
  background: var(--rm-surface);
  border: 1px solid var(--rm-border);
  border-radius: var(--rm-radius-lg);
  padding: var(--rm-space-4);
  box-shadow: var(--rm-shadow);
}
.metric-value {
  font-size: 30px;
  font-weight: 650;
  font-variant-numeric: tabular-nums;
}
.chart-container { width: 100%; min-width: 0; min-height: 240px; }
.bottom-navigation { display: none; }
@media (max-width: 767px) {
  .app-shell { grid-template-columns: minmax(0,1fr); }
  .sidebar { display: none; }
  .main-content {
    padding: 12px;
    padding-bottom: calc(90px + env(safe-area-inset-bottom));
  }
  .dashboard-grid { grid-template-columns: repeat(2,minmax(0,1fr)); gap: 10px; }
  .full-width-mobile { grid-column: 1 / -1; }
  .bottom-navigation {
    display: flex;
    position: fixed;
    bottom: 0; left: 0; right: 0;
    z-index: 20;
    justify-content: space-around;
    background: var(--rm-sidebar);
    border-top: 1px solid var(--rm-border);
    padding: 12px;
    padding-bottom: calc(12px + env(safe-area-inset-bottom));
  }
}
@media (prefers-reduced-motion: reduce) {
  *, *::before, *::after {
    animation-duration: .01ms !important;
    transition-duration: .01ms !important;
  }
}
```

## 7. Componenti riutilizzabili
AppShell, Header, Sidebar, BottomNavigation, VersionBar, StatusBar, DashboardCard, MetricCard, MarketCard, MarketTable, Watchlist, Heatmap, CandlestickChart, VolumeChart, CVDChart, Sparkline, RadarSignalCard, ConfidenceIndicator, QuotaBar, Gauge, AlertPanel, DataQualityBadge, SearchBar, FilterBar, LoadingState, EmptyState, ErrorState, StaleDataBanner, Tooltip, Modal, Tabs. Componenti condivisi, responsive, indipendenti, alimentati dai dati veri; non riscriverli per ciascun mercato.

## 8. Sezioni e schede
Conservare tutte le rotte già implementate e la roadmap funzionale.
**Home desktop:** versione e data/ora italiana, stato sistema, notifiche, ricerca globale, profilo; menu laterale; quattro KPI (mercati effettivamente monitorati, segnalazioni Shark Radar, qualità dati, costi effettivi); grafico principale interattivo con selezione mercato e timeframe realmente disponibili, watchlist, heatmap, ultime anomalie, COT/Institutional, barra stato dati e collector. Se un dato manca, indicarlo.
**Shark Radar:** KPI segnali, anomalie, conferme e affidabilità calibrata se disponibile; filtri mercato/timeframe/tipo/severità/stato/intervallo. Scheda con strumento, orario, tipo, descrizione, mini-grafico, fonte, qualità, validazione, eventuale punteggio calibrato, link dettaglio. Categorie candidate: divergenze CVD, anomalie volume, assorbimenti, liquidity sweep, breakout trap, accumulo/distribuzione, Effort versus Result, divergenze intermarket, volatilità, disallineamenti broker. Non attribuire un'identità istituzionale o probabilità senza evidenza.
**Mercati:** template dinamico condiviso, forex/metalli/indici/futures continuativi/micro/QQQ secondo universo approvato. Non riattivare Russell o contratti a scadenza esclusi dal proprietario. Numero strumenti da ricavare dal contratto/catalogo B vigente, distinguendo previsti, compatibili e realmente monitorati; il vecchio obiettivo 34 non è un vincolo fisso.
**Order Flow:** CVD, delta, VWAP, volumi, Effort versus Result e metriche supportate.
**Institutional/COT:** long/short/netti, OI, variazioni settimanali, storico e posizionamento.
**Macro:** calendario economico, news, tassi, inflazione, correlazioni.
**Science Lab:** esperimenti, dataset, strategie, in/out-of-sample, walk-forward, distribuzione rendimenti, expectancy, profit factor, drawdown, n, intervalli di confidenza, versioni modelli. Separare sperimentale/validato.
**Alert Center:** notifiche, storico, filtri, Telegram quando effettivamente integrato.
**Data Center:** tick, webhook, copertura storica e per mercato, gap, duplicati, errori, ultimo dato, fonte/frequenza/qualità, dimensione archivi, elaborazioni.
**Control Center:** Oracle/Cloudflare/SentinelX/GitHub, DB, cTrader/TradingView/COT e altri collector realmente installati, CPU/RAM/disco, dimensioni DB e crescita, latenza/errori/uptime misurati, backup, quote/costi effettivi, roadmap/checkpoint, grafici temporali, barre e soglie informative. Telemetria privata solo attraverso interfaccia appropriata, non LAB pubblico.
**Roadmap:** A/B/C, checkpoint, versioni, stato e priorità.
**Amministrazione:** configurazioni, preferenze, manutenzione tramite percorsi nativi autorizzati.

## 9. Scheda universale mercato
Prezzo, BID/ASK, spread, candlestick, timeframe M1/M5/M15/H1/H4/D1 se supportati, volume, CVD o proxy esplicito, delta, VWAP, volatilità, sessioni Asia/Londra/New York con timezone, correlazioni, COT se applicabile, anomalie, storico, fonte/qualità/freschezza. Caricare secondo dati realmente disponibili. Non costruire manualmente decine di pagine.

## 10. Desktop, tablet, iPhone e PWA
Desktop: menu laterale e griglia multipannello, grafici espandibili. Tablet: menu comprimibile e griglia adattiva in portrait/landscape. Smartphone: barra inferiore Home/Radar/Mercati/Alert/Control e accesso a tutte le altre pagine; KPI compatti, pannelli leggibili, grafici zoom e fullscreen, safe area iOS, niente overflow orizzontale involontario. Non rimpicciolire semplicemente desktop. PWA gratuita tramite Safari, manifest.webmanifest, icone proprietarie, service worker, standalone, offline esplicitamente stale. Cache prevalentemente statica; mai credenziali, risposte amministrative o dati sensibili in cache inappropriata.

## 11. Personalizzazione
Progressivamente: watchlist e preferiti, pannelli spostabili/ridimensionabili, layout salvabili, temi, filtri e timeframe persistenti, export/import preferenze. localStorage solo dati non sensibili con fallback.

## 12. Dati reali e affidabilità scientifica
Mai inventare prezzi, segnali, affidabilità, confidenza, qualità, uptime, quote, costi, collector attivi, posizioni. Distinguere reale, stimato, sperimentale, validato, mancante, obsoleto; fixture isolate dalla produzione. BID/ASK non equivale a volume istituzionale globale o book ordini. CVD proxy esplicitamente etichettato. Anomalia non dimostra l'identità di un operatore né anticipazione certa; nessun edge senza verifica. Gruppo A definisce/valida; B fornisce contratti e dati; C visualizza senza alterarne il significato.

## 13. Performance e costi
API centralizzate e contratti B/A; non interrogare direttamente collector o database dal browser. Aggregare server-side, richieste limitate e condizionali, aggiornamenti incrementali, cache controllata, lazy loading, import dinamici, paginazione/virtualizzazione, ResizeObserver/IntersectionObserver; SSE/WebSocket solo se supportati e sostenibili, altrimenti polling centralizzato. Sospendere richieste superflue quando tab nascosta; aggiornare serie senza ricreare grafico. Non scaricare milioni di tick. Evitare CDN e dipendenze superflue; monitorare CPU/RAM/disco/banda/quote Cloudflare e Oracle, nessuna nuova spesa senza approvazione. Costo zero è obiettivo, non misura inventata.

## 14. Versionamento
Ogni pagina effettivamente aggiornata mostra versione, data e ora dell'aggiornamento in alto. Metadati build/deployment, fuso Europe/Rome. Distinguere release software, versione modulo e freschezza dei dati; non usare l'ora di apertura della pagina come data aggiornamento. Questo archivio documentale non è un aggiornamento del sito e non richiede incremento versione applicativa.

## 15. Collaudo
Playwright o equivalente, Chromium e WebKit/Safari, risoluzioni 1920x1080, 1440x900, 1280x800, 1024x768, 768x1024, 390x844, 375x667, larghezza 320px, portrait/landscape e dispositivi reali quando disponibili. Controllare sovrapposizioni/overflow, navigazione, controlli, filtri, grafici responsive, accessibilità/contrasto, dati/errori/stale, API, performance, quote, PWA/offline, metadati, rollback. Produrre screenshot reali e confronto con quattro mockup. Distinguere test logici, fixture statiche, browser live, Safari fisico. Programmazione non equivale a collaudo, installazione o funzionamento.

## 16. Roadmap di realizzazione permanente
- C-DESIGN.001: audit frontend, token, logo, componenti base, shell desktop/mobile.
- C-DESIGN.002: home completa, KPI, watchlist, grafico, heatmap, collegamento dati reali.
- C-DESIGN.003: Control Center con telemetria autorizzata, quote, collector e servizi.
- C-DESIGN.004: template mercato dinamico, contratti B.
- C-DESIGN.005: Shark Radar, evidenze A.
- C-DESIGN.006: Institutional, Order Flow, Macro, Science, Data Center, Alert, Roadmap, Admin.
- C-DESIGN.007: PWA, personalizzazione, ottimizzazioni, collaudo e rifinitura.
Fasi indipendenti parallelizzabili senza perdere roadmap funzionale. Recuperare sempre ultimo checkpoint effettivo, non ripartire da una versione superata da questo manuale. Leggere codice e dipendenze, conservare backup/rollback, implementare concretamente, collaudare, pubblicare quando verificato, aggiornare GitHub/Oracle/Control Center/contesti con esiti verificati. Non introdurre barriere amministrative applicative inutili o duplicazioni; preservare autenticazione, credenziali, controllo nativo del proprietario, sicurezza proporzionata. Non interferire con A/B o MAIN senza necessità. Nessun dato sensibile nei documenti pubblici.

## Obiettivo finale
REMURA professionale, intuitiva, modulare, veloce, scientificamente verificabile, amministrabile e sostenibile economicamente. Bella da vedere, semplice da usare, potente sotto il cofano. Aiutare Mirko a studiare le tracce dei grandi operatori finanziari e cercare vantaggi statistici verificabili. Questo manuale conserva integralmente i requisiti tecnici sostanziali della direttiva estesa, riordinati in italiano e aggiornati solo dove necessario per rispettare il catalogo e lo stato correnti.
