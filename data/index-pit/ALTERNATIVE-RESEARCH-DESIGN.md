# Alternative research design: index-level evidence first

Decision date: 2026-12-08  
Status: Adopt this design in place of blocking the entire project on licensed constituent-level history.

## 1. Research question retained

Can observable starting valuation and macro-financial conditions explain the distribution of subsequent 36-, 60- and 120-month **real total returns**, drawdowns and negative-return probabilities?

The primary unit becomes an index-month observation, not a reconstructed weighted sum of every constituent's financial statements. This preserves the main valuation-predictability question while avoiding a false claim that incomplete constituent data represent the historical index.

## 2. Data strategy by workstream

### A. US as-filed fundamentals: use SEC quarterly bulk files, not 808 sequential API calls

Primary source: SEC Financial Statement Data Sets (January 2009 onward). The SEC says these contain numeric facts from the face of as-filed XBRL financial statements, with SUB, TAG, NUM and PRE tables; SUB contains filing identifiers and filed dates, while NUM links facts to accession and period-end. Download the quarterly ZIPs, filter to the issuer universe locally, retain accession + filed date + report period + tag + unit + duration + value, and hash each original ZIP and derived output.

- Do not fetch all 71 ZIPs into Git history. Stream/download into the workflow runner, filter immediately, preserve only compact issuer-level extracts and an immutable source manifest.
- Start with a recent-quarter pilot and one old-quarter pilot. Confirm SEC download access, schema, CIK coverage, accession joins and tag coverage before scaling to 2009–present.
- If SEC domain access remains blocked in Actions, use the SEC's published dataset resource URLs via the data.gov catalog or a vetted mirror of the same SEC-origin ZIP; record exact bytes, URL, retrieval time and hash. A mirror is transport only, not a replacement source.
- Treat SEC's quarterly files as current published archive snapshots of as-filed submissions, not a complete intraday release-time feed. For conservative point-in-time use, availability is no earlier than the SUB filed date; for exact event time use the filing's acceptance timestamp from the EDGAR filing header when available.
- The SEC notes the data can contain extraction errors and is not a substitute for the filing. Critical EPS/net income/equity facts require filing-level spot checks.

This replaces the failed one-request-per-CIK Company Facts route. It does not make SEC facts available before 2009; older history requires a separate source or is excluded.

### B. S&P 500 valuation: use index-level historical series

Primary long-history source: Robert Shiller's monthly US stock-market workbook, which contains index price, dividends, earnings, CPI and long interest rates. Since 1926, earnings and dividends are based on S&P four-quarter totals and interpolated to monthly frequency; the series is not an as-filed point-in-time company database. Use it as an index-level historical valuation predictor with an explicit reporting-lag rule, not as constituent PIT data.

Build two samples:
1. Long sample: Shiller monthly price/earnings/dividends/CPI and CAPE, with conservative earnings availability lag and explicit pre-1957 predecessor-index flag.
2. Modern investable sample: S&P 500 total-return benchmark or a transparent fund proxy with reinvested distributions, kept separate from the long historical index-level sample.

Do not reconstruct S&P index EPS by adding current constituents or applying current weights to historical financials.

### C. Nasdaq-100 valuation and return: use index-level observations and a labelled investable proxy

Use official Nasdaq index history/valuation observations wherever the public archive permits. For total-return history, use a transparent, dividend-adjusted QQQ fund proxy only as a separate investable-proxy series, with fund inception, expense ratio, tracking difference and tax/withholding caveats. Never call QQQ holdings or weights the historical Nasdaq-100 weights.

If a complete historical official NDX earnings/forward-PE archive cannot be sourced, the Nasdaq valuation sample starts only when verifiable monthly observations begin. Do not backfill old forward PE with today's constituents or analyst estimates.

### D. Hang Seng: use official index reports as monthly constituent evidence, not invented weights

The Hang Seng Indexes report portal offers month-end constituent performance PDFs and daily bulletins. Download available month-end reports and extract only fields actually printed (constituent names, performance, index ratios, weights only if explicitly present). Record PDF URL, report date, page, extraction method and PDF hash.

For long-horizon index-level valuation, use official Hang Seng index valuation/PE observations where their definition and dates can be verified. For total returns, use the official total-return index if accessible; otherwise use a clearly labelled Tracker Fund of Hong Kong (2800.HK) adjusted-return proxy. Do not infer index constituent weights from constituent performance reports.

### E. Analyst revisions: replace unavailable historical consensus with observable earnings news

Historical I/B/E/S detail history is licensed; do not manufacture a free consensus history from current estimates.

Primary replacement variables:
- Actual EPS/net-income surprise versus the immediately preceding public market expectation only where a timestamped public estimate is independently evidenced.
- Otherwise use filing-date earnings growth, trailing-12-month EPS revisions caused by newly filed results, frequency of negative earnings surprises where public surprise data are verifiable, and realized earnings momentum.
- Label these as **realized earnings news / earnings momentum**, not analyst forecast revisions.

A prospective analyst-revision dataset may be built from now onward by timestamped daily snapshots of an authorized public source, but it cannot be used to backfill the historical sample.

### F. Historical weights and constituents: demote from primary dependency to validation/sensitivity layer

The primary index-level return-predictability study does not require constituent weights. Keep historical membership files as coverage diagnostics and as a later robustness layer. Only use historical weights if they come from a rights-cleared source with effective date, shares, float factor, security identifier and methodology.

Potential alternatives such as ETF holdings are explicitly labelled fund holdings proxies. They differ from index weights due to cash, sampling, corporate actions, rebalance timing and fund-level constraints. They must not be silently substituted.

## 3. Return and valuation conventions

For every index-month:
- Starting valuation is known at that month-end only if its source observation was publicly available by then. Apply conservative lags to reported earnings and macro releases.
- Forward returns begin after the predictor's availability date, not after fiscal period-end.
- Use total return with dividends reinvested. Price-only return is a separate diagnostic, never the primary return.
- Convert non-US returns to RMB using a declared FX series and convention. Convert nominal to real using CPI with release lags.
- Calculate overlapping 36/60/120-month real total returns, maximum drawdown within each forward window, and a negative-return indicator.
- Report observation counts and effective independent sample sizes. Overlapping windows are not independent.
- Use moving-block/bootstrap methods (12/24/36-month blocks) and out-of-sample chronological splits. No random train/test split.
- Compare valuation-only, macro-only, and combined models against unconditional historical base rates and simple valuation percentile buckets.

## 4. What is excluded from the primary result

- No constituent-weighted aggregate EPS/ROE until full historical weights and security identity maps exist.
- No analyst-consensus revision variable without a historical, timestamped archive.
- No exact daily announcement-time claim when only a filing date is known.
- No synthetic total-return series from price-only data without dividend evidence.
- No claim that 2009–present SEC facts describe the entire S&P/Nasdaq historical membership universe.

## 5. Deliverable sequence

1. SEC FSDS pilot: two quarters (one recent, one early), accession/date/fact extraction, CIK match, SHA256 and filing spot-check.
2. Shiller long-history ingest: source workbook, raw hash, normalized monthly CSV, date/lag/coverage audit.
3. Total-return panel: S&P long series plus separate modern SPY/QQQ/2800.HK proxies; no silent splice.
4. HSI official report extraction: archive inventory and per-PDF page-level provenance.
5. Predictor panel: valuation percentiles, macro vintages, realized earnings-news variables.
6. 36/60/120-month tests, walk-forward validation and block bootstrap, with sample-size warnings.

## 6. Acceptance labels

- PASS: source and license/provenance verified, coverage and key QA pass, hashes present.
- PARTIAL: usable subset with exact coverage and limitations.
- PROXY: investable or alternative series that is not the target index itself.
- BLOCKED: access/rights/source unavailable.
- FAIL: failed QA or invalid methodology.

The project should publish a result only when the required predictor and forward-return coverage passes. Missing licensed data is an explicit scope limitation, not an invitation to fabricate it.
