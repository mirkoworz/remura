# REMURA 2.0 — B — R2-NEW.095
19 dicembre 2026 16:01 CET. Proprietario Mirko. Host host_a388706d7f074a49. Continuità .094/.055/.056. A/C invariati.
## EIA reale
Shared local cap EIA 24/day UTC, today 0 initially, now 19/24 (3 unsuccessful API calls: 2 legacy translator attempts with and without date params, 1 official native v2 natural-gas/prod/sum diagnostic returned HTTP403; then 16 successful public historical HTML requests, 5 reserve). No further API requests today. No credential disclosed or changed, no new spending; billing not certified. API blocked for this pilot, reason unverified; monitor next existing weekly timer; verify with owner/provider if needed. No bypass of API authentication; independent EIA public official historical pages accessible without API key. Sources https://www.eia.gov/dnav/ng/ng_sum_sndm_s1_m.htm and https://www.eia.gov/dnav/pet/pet_sum_crdsnd_k_m.htm, exact series-specific URLs in collector, official API documentation https://www.eia.gov/opendata/documentation.php.
## Implementation and actual results
New collectors/eia_monthly.py + tests (API parser programmed/6 tests but live API transport blocked); collectors/eia_monthly_public.py + tests (public historical page manual importer installed and actually operational, 6 tests). Native source URLs/units/titles bound exactly, HTML table header and contiguous years incl blank separators, strict numeric parse/null handling, latest closed month only, release metadata validation, original raw HTML compressed SHA, receipt time distinct from data month and webpage release (NOT historical PIT). Archive private/eia-monthly.sqlite separate from weekly, existing schema eia_captures/eia_values, private 0600, 2646016B. One pilot first parsed only36 rows due 5-year graphical separator; regression fixed; verified online backup backups/pre-095-monthly/eia-monthly.sqlite, atomically appended 321 missing derived rows from SAME original SHA, no original data deleted, final357. 16 actual snapshots, 9810 monthly rows,42 null (9768 numeric). All raw SHA/length/source URL verified, all normalized rows independently replayed exactly, SQLite quick_check OK/FK0; 12/12 targeted and 733/733 full suite PASS.
Series actual (first..last, count/null):
- NG.N9070US2.M dry gas 1997-01..2026-09 357/0
- NG.N9140US2.M consumption 2001-01..2026-09 309/0
- NG.N9100US2.M imports 1973-01..2026-09 645/0
- NG.N9130US2.M exports 1973-01..2026-09 645/0
- NG.N9133US2.M LNG exports 1997-01..2026-09 357/0
- NG.N5020US2.M working gas storage 1973-01..2026-09 645/29
- NG.RNGWHHD.M Henry Hub 1997-01..2026-11 359/0
- PET.MCRFPUS2.M crude production daily average 1920-01..2026-09 1281/0
- PET.MCRIMUS1.M crude imports 1920-01..2026-09 1281/0
- PET.MCREXUS1.M crude exports 1920-01..2026-09 1281/0
- PET.MCESTUS1.M commercial ending stocks 2005-01..2026-09 261/0
- PET.MCSSTUS1.M SPR ending stocks 1977-01..2026-09 597/9
- PET.MCRST_YCUOK_1.M Cushing stocks 2004-01..2026-09 273/0
- PET.MCRRIUS1.M refinery inputs 1981-01..2026-09 549/0
- PET.RWTC.M WTI 1986-01..2026-11 491/0
- PET.RBRTE.M Brent 1987-01..2026-11 479/4
Release on table 2026-11-30 for nonprices and 2026-12-16 for prices; latest periods Sept/Nov, not live. Units MMCF gas monthly totals/stocks; $/MMBTU Henry Hub; MBBL/D oil production (daily average); MBBL stocks/monthly volumes; $/BBL prices. Do not mix monthly vs weekly or stock vs flow. Public source original HTML archived; raw API not acquired. Existing weekly 28 captures/15892 rows, quick_check ok unchanged; 25702 combined archival rows not independent across frequency/vintages. No monthly timer activated, next plan native periodic refresh with quota and no overlap Fri weekly; weekly timer unchanged. Rollback do not invoke new modules, retain raw and separate archive; no weekly DB restoration needed. Code commits 5af625313184aafe373159ebc848eccbf7b688cb, ce75a4b0fea9ff22c4ad1fba65048e615693360e, 928821935c1adaa58d5bac54f8b94b172e80d5b7, fc372eaf674e62df880cdf244a3dc0fb5134e2fc. Oracle44G free 8% used, 496MiB available RAM. Next .096 cTrader archive/capacity, TV reader/rollback + 6 FX reopen, remaining COT Legacy/TIC CSLT/SEC/NYFed older definitions, EIA weekly check. Owner handles Myfxbook/IF emails. Prior roadmap retained.
