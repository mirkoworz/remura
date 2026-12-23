# R2-NEW.157 — Evidence registry (RESEARCH ONLY)
Date reviewed: 2026-12-23. No exact TradingView calendar has been certified.
Never use a generic provider schedule to reclassify historical availability or production eligibility.
Keep explicit UTC millisecond intervals with verified date scope, exact ticker/session/profile/config/timezone, evidence hash and availability timestamp. Do not construct exact intervals from an observed gap alone.

## Candidate sources (not EXACT_CHART)
- OANDA UK hours of operation: https://www.oanda.com/uk-en/trading/hours-of-operation/
  XAU/USD and XAG/USD indicative dealer schedule in New York: 18:05–16:59 (Sun–Fri). Actual archive source reset for XAU on Dec 21 and 22: 18:00, feed anchor 17:00. This five-minute discrepancy prevents automatic adoption; broker account entity and chart data session may differ. Source gap observed from Mon/Tue 17:00→18:00 NY in XAU weekly epoch. XAG RC3.3 (10) and RC3.4 (12) anchor offset +3600000ms, no exact boundary trace.
- OANDA EU holiday notice 2026/27: https://www.oanda.com/eu-en/news/trading-hours-during-the-holiday-season-2026/2027
  Date-specific early close and no-trading exceptions exist (e.g. Dec 24 and 25); account instrument IDs GOLD.pro/SILVER.pro are not asserted equivalent to TV OANDA:XAUUSD/XAGUSD. Do not use this as a certified feed schedule.
- FXCM EU rollover: https://www.fxcm.com/eu/help/rollover-when-is-rollover-booked/
  17:00 New York rollover convention, not a proof of tradable first bar or EURUSD chart continuity. Raw FX:EURUSD daily offsets 0, weekly offsets 0 and 5 minutes. Exact evidence still required.
- TradingView sessions documentation: https://www.tradingview.com/pine-script-docs/concepts/sessions/
  Chart/session interpretation and timezone distinction. Native session flags: https://www.tradingview.com/pine-script-docs/concepts/chart-information/
  Trace time_tradingday is a daily label, not a first-tradable timestamp. Reference https://www.tradingview.com/pine-script-reference/v6/
- Futures and other instruments: exact provider-specific sessions, delayed feed clock, contract/continuous-roll, holiday/maintenance evidence still unverified. No inferred exact schedule in registry.

## Observation procedure
When Mirko has TradingView: add REMURA-QA-VWAP-157-NO-ALERT separately to standard regular M5 OANDA:XAUUSD and OANDA:XAGUSD, default 7 days, export Pine Logs with ticker/session/UTC time/flags/price/volume and archive availability. FX:EURUSD and delayed futures next. Historical results reflect data available at observation time, not original realtime knowledge. Trace alone identifies observed bars but does not prove a missing bar did not exist. Cross-check exact chart/venue session documentation and original raw archive where possible, retain as separate versioned provenance. Pine not compiled/tested live yet. Calendar policy accepts only explicit independently attested exact intervals, and even then returns research-only trace result; no promotion.
