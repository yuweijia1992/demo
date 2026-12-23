# A-share valuation → announcement-date fundamentals → forward returns

This is the first integrated research panel for the mainland-China primary listings in the existing 49-issuer research universe: 44 A-share listings are eligible; five Hong Kong primary listings are excluded. It is **not** a full-market A-share backtest.

## Pipeline

1. Predictor: monthly PE-TTM / PB / PS and historical percentiles from `data/valuation-history/generated/valuation-monthly.csv`.
2. Fundamentals: latest annual facts whose announcement date is no later than the valuation observation date. Fiscal period-end is never used as the availability date. Official issuer report dates override provider dates when present.
3. Outcomes: daily HFQ adjusted close collected through AKShare from Tencent, with Eastmoney as fallback; forward 12/36/60-month cumulative and annualized HFQ wealth-growth proxy returns, negative-return indicator and holding-period maximum drawdown.

## Output files

- `a-share-valuation-forward-returns.csv`: one row per security-month with valuation, PIT availability metadata and realized forward outcomes.
- `a-share-valuation-forward-returns-audit.json`: source hashes, collection coverage, failed securities, summary by starting PE percentile, financial coverage and explicit admission gates.
- `raw/hfq/*.csv`: per-security HFQ adjusted daily price observations used by the output, with SHA256 and provider recorded in the audit.

- `a-share-valuation-bootstrap-audit.json`: issuer-paired cluster bootstrap and calendar moving-block bootstrap for cheap (0-20%) versus expensive (80-100%) PE/PB buckets, by 12/36/60-month horizon.
- `a-share-valuation-chronological-splits.json` and `.csv`: fixed early/middle/recent-holdout signal-date comparisons across PE/PB and 12/36/60-month outcomes; descriptive only, with overlapping-window caveats.
- The price manifest reports returns between observations with the observed calendar gap; only intervals of four calendar days or less are counted as near-daily moves, avoiding false alerts across suspensions/long gaps.
- `historical-security-master.csv` and `historical-security-master-audit.json`: current and exchange-reported delisted/suspended A-share register, plus raw source snapshots under `raw/security-register/`.
- `delisted-price-pilot/delisted-price-pilot.csv` and `delisted-price-pilot-audit.json`: stratified sample of SZSE delisted securities checking HFQ price coverage up to the official termination date; this pilot is not linked into the forward-return panel.
- `delisted-board-price-pilot/delisted-board-price-coverage.csv` and audit JSON: unadjusted daily-price coverage from confirmed 400xxx board-entry dates. The collector tries Eastmoney push2his first, then the Xinsanban F10 daily-statistics HTML table; if only a recent table window is available, the audit marks it as incomplete since board entry.
- `delisted-price-pilot/delisted-event-ledger.csv` and `delisted-event-ledger-audit.json`: source-audited shareholder outcomes (successor share exchanges, conditional cash tenders, OTC continuation) for the 24-sample pilot, with unknown fields left blank.
- `delisted-price-pilot/successor-share-returns/successor-share-post-conversion-returns.csv` and audit JSON: post-conversion HFQ wealth-growth proxy for the five confirmed successor-share exchange cases; this excludes the pre-conversion bridge and is not official total return.
- `financial-quality-factor-spec.md`: PIT financial quality factor formulas, industry-specific treatment and data/licensing gates; not yet active in the return panel.

## Public financial-data license gate

The standardized PIT financial archive explicitly blocks numeric CSV republication until the repository variable `PUBLIC_DATA_REPUBLISH_LICENSE_APPROVED=YES` is deliberately set after the relevant data rights have been confirmed. This research workflow respects that gate:
- Without the approval variable, financial PIT values remain blank in the public CSV; only announcement-date availability metadata and coverage audit are exported.
- With explicit approval, PIT values may be included in the research CSV.
- The workflow never treats a missing approval variable as consent.

The underlying PIT financial archive currently covers annual observations for 2021–2025, not a complete 2006–2026 financial history. Earlier valuation observations therefore cannot be assumed to have historical financial quality factors available.

## Interpretation and admission gates

The panel is a **descriptive research sample only** until the following gates pass:

- Historical vendor valuation observations have dates, but their original calculation vintage has not been independently verified. A later vendor restatement/backfill could make a historical value differ from what investors saw then.
- The 49-company universe is curated and based on current primary listings; it is not a point-in-time all-A-share universe and has survivorship/selection bias. Delisted and removed securities are not yet represented.
- Financial values are announcement-date filtered, but provider mappings and individual facts still require source-level verification. Missing announcement dates are excluded rather than backdated. When a publication date has no verified time-of-day, same-day valuation observations are conservatively excluded; facts are usable only from a strictly later observation date.
- HFQ adjusted close is used as a long-run wealth-growth proxy. It is not an official CSI total-return index. AKShare documents that QFQ can become negative for companies with sustained dividends; accordingly, QFQ is excluded from return calculations. HFQ adjustment conventions, reinvestment conventions and provider histories must still be reconciled before the series is treated as an official total-return measure.
- Five Hong Kong primary listings are excluded from this first A-share panel.
- 12/36/60-month windows overlap. Bucket comparisons must not be interpreted as independent observations or causal evidence; later inference should use issuer-clustered/block bootstrap and chronological out-of-sample tests.

The output audit deliberately marks the causal strategy claim as BLOCKED until the gates pass. No missing valuation, financial or return observations are interpolated or forward-filled.

## Latest results\n\n- `RESULTS_SUMMARY.md`: current HFQ return results, PE/PB percentile comparisons and bootstrap inference limits (generated 2026-12-21).\n\n## Dependence-aware inference and historical-universe groundwork

The bootstrap audit reports two distinct uncertainty intervals for the cheap-minus-expensive annualized-return spread:

- Issuer-paired cluster bootstrap: compute each issuer's mean return in both extreme buckets, retain issuers represented in both, and resample paired issuer differences.
- Calendar moving-block bootstrap: compute equal-weighted cross-sectional issuer returns by month, form the monthly cheap-minus-expensive spread, then resample contiguous calendar blocks whose length equals the forward-return horizon.

The two intervals address different dependence dimensions and are not causal tests. Issuer-cluster 95% intervals are suppressed below 10 paired issuers; calendar block intervals are suppressed below five effective valid blocks. The proportion of positive bootstrap draws is not a p-value. The effective number of long time blocks is small for 36- and 60-month horizons. The initial historical security master is only a source-audited current/delisted/suspended register; it is not yet a point-in-time monthly all-A-share universe and does not supply delisting proceeds or corporate-action-adjusted returns.

## Chronological holdout validation

The pipeline now also divides signal dates into three fixed windows: 2006-2012, 2013-2018 and a recent holdout of 2019-2021. The boundaries are fixed in advance and are not optimized against future returns. All three forward horizons can mature by the 2026 data cutoff. This remains a descriptive time-split comparison, not a fitted model; monthly windows overlap and no p-values are reported.

## OTC board price coverage pilot

The collector first tries Eastmoney's push2his daily K-line endpoint with unadjusted prices. If the endpoint rejects or closes the connection, it falls back to the Eastmoney Xinsanban F10 "每日交易统计" HTML page and parses only actual dated rows present in that page. F10 fallback daily volume is provided in 10,000 shares and amount in 10,000 CNY; the raw source units are retained and normalized values are written separately.

The page may expose only a recent display window rather than the full history since board entry. Such rows are tagged as recent-window coverage and are not presented as full-lifetime history. The collector records the exact page URL, first/last row date, row count, and per-file SHA256. If neither source returns actual dated rows, the code remains in the failure audit with all attempted market IDs; no price is imputed.


A separate workflow tests Eastmoney's historical daily K-line endpoint for 400xxx delisted-board codes that have a confirmed actual board-entry date in the event ledger. It stores unadjusted daily bars, the market secid attempted, source hashes, first/last price dates and any nonpositive closes. Expected-only board dates are excluded.

This is a quote-coverage audit, not a lifetime return series. It does not add cash dividends, shareholder-specific sale prices, tender cash, custody restrictions or conversion proceeds, and it is not merged into the main valuation forward-return panel.

## Delisted shareholder outcomes

The 24-name pilot ledger keeps four separate clocks: last trading date (or an explicitly labelled expected date), continuous suspension start, legal delisting/termination date and actual entry date on the delisted-company board. The final vendor price bar is never promoted to the official last trading day without separate evidence.

The current ledger documents:
- historical cases: 000508's 1997 suspension/1999 1:1 public-float exchange into 000931, 000658's 2002 suspension and 2004-05-21 board entry, and 000765's 2004 suspension, 2005 delisting-board entry and 2021 same-issuer relisting;
- official final-trading/suspension cases: 000866, 000578, 300186, 000780, 002013, 002740, 000982, 002665, 000413, 000638, and 300325's last day in the formal delisting-trading period;
- confirmed board dates: 400022 (2004-05-21), 400038 (2005-09-05), 400143 (2022-08-29), 400197 (2023-10-11), 400206 (2024-05-13, third-party quote profile), 400247 (2024-11-01), and 400254 (2024-12-06, third-party quote profile). 400277 remains expected-only or requires further verification.

Cash-option fields separate the price and entitlement count from actual exercised shares and settlement dates. An offered cash price is not a blanket recovery amount; for 000780 and 002013 the official result records zero exercises, while 000578 has a positive exercised share count. No actual shareholder OTC sale price or recovery is imputed.


The delisted-event ledger records documented outcomes for the 24-name price-coverage sample. It separates successor-share exchanges from conditional cash tenders and post-delisting OTC transfer. It includes source URLs, scope caveats and separate fields for actual board-transfer dates versus expected deadlines. OTC opening quotation bands are never treated as cash recovery amounts. This ledger is a manual source-audited event layer, not yet a daily total-return series; no delisted security is automatically admitted to the main forward-return panel.

## Successor-share continuation returns

The generated post-conversion CSV is `delisted-price-pilot/successor-share-returns/successor-share-post-conversion-returns.csv`; its audit is `successor-share-post-conversion-audit.json`. The audit now separates the largest move between any two observations from moves over gaps of four calendar days or less. Successor 000792's approximately +200.8% HFQ change spans 468 calendar days from 2020-04-29 to 2021-08-10; official notices confirm suspension from 2020-05-22 and resumption on 2021-08-10, so this is a suspension/reopening gap, not a continuously tradable daily return. Its corporate-action history also includes a 2017 pro-rata 10-for-5 share distribution plus cash dividend, and a 2020 restructuring issue of 9.5 shares per 10 existing shares that was allocated to creditors/administrator, not old shareholders; the issuer explicitly said there would be no ex-right price adjustment. The HFQ factor must be reconciled against both events before using the -32.46% post-conversion proxy as shareholder total return. Successor 000931's approximately -30.7% adjacent-day HFQ move occurs on its 1999-08-12 rights-issue ex-date; the historical schedule shows 10-for-10 rights at CNY 5.78, with 1999-08-11 record date. Subscription entitlements and cash outlays are not included in the current proxy. The script marks these cases with explicit event flags and source links rather than silently filtering the observations.

For the five documented share-exchange events in the 24-name pilot, the workflow retrieves the successor security's daily HFQ history from the first observed successor trading day on/after the conversion date through the 2026-12-21 data cutoff. It reports the contractual share ratio and successor wealth-growth proxy separately. Multiplying the ratio by an HFQ adjusted close yields indexed points, not an actual CNY market value or cash recovery. It does not bridge the old security's final trading price to the conversion date, assume that the vendor's last old-stock bar is the official last trade, or include individual dissenting-shareholder cash-option proceeds. Therefore it is a post-conversion segment, not a complete old-share lifetime total return.
