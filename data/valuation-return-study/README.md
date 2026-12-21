# A-share valuation → announcement-date fundamentals → forward returns

This is the first integrated research panel for the curated mainland-China portion of the existing 49-issuer valuation universe. It is **not** a full-market A-share backtest.

## Pipeline

1. Predictor: monthly PE-TTM / PB / PS and historical percentiles from `data/valuation-history/generated/valuation-monthly.csv`.
2. Fundamentals: latest annual facts whose announcement date is no later than the valuation observation date. Fiscal period-end is never used as the availability date. Official issuer report dates override provider dates when present.
3. Outcomes: daily Eastmoney qfq adjusted close collected through AKShare; forward 12/36/60-month cumulative and annualized adjusted-price returns, negative-return indicator and maximum drawdown.

## Output files

- `a-share-valuation-forward-returns.csv`: one row per security-month with valuation, PIT financial facts and realized forward outcomes.
- `a-share-valuation-forward-returns-audit.json`: source hashes, collection coverage, failed securities, summary by starting PE percentile, and explicit admission gates.
- `raw/qfq/*.csv`: per-security adjusted daily price observations used by the output, with SHA256 recorded in the audit.

## Interpretation and admission gates

The panel is a **descriptive research sample only** until the following gates pass:

- Historical vendor valuation observations have dates, but their original calculation vintage has not been independently verified. A later vendor restatement/backfill could make a historical value differ from what investors saw then.
- The 49-company universe is curated and based on current primary listings; it is not a point-in-time all-A-share universe and has survivorship/selection bias. Delisted and removed securities are not yet represented.
- Financial values are announcement-date filtered, but provider mappings and individual facts still require source-level verification. Missing announcement dates are excluded rather than backdated.
- QFQ adjusted close is an adjusted-price return proxy. It is not an official CSI total-return index and its adjustment methodology/reinvestment convention has not been independently reconciled.
- Hong Kong primary listings are excluded from this first A-share panel.
- 12/36/60-month windows overlap. Bucket comparisons must not be interpreted as independent observations or causal evidence; later inference should use block bootstrap and chronological out-of-sample tests.

The output audit deliberately marks the causal strategy claim as BLOCKED until the gates pass. No missing valuation, financial or return observations are interpolated or forward-filled.
