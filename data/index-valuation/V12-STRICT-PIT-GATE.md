# V1.2 strict point-in-time acceptance gate

Updated: 2026-12-24

## What the collector now does

The V1.2 macro extension uses the documented FRED `fred/series/observations` endpoint with `output_type=2` and explicit `vintage_dates`. This returns observations by vintage date rather than silently reusing today's revised history. The collector supports:

- DFII10: daily real Treasury yield observations, viewed as known at each month-end vintage.
- NFCI: weekly financial-conditions observations, viewed as known at each month-end vintage.
- FEDFUNDS: effective policy rate observations by vintage.
- GS10 and CPIAUCSL: contextual rate and CPI vintages, stored separately from the four-/five-factor signal.

The documented FRED API requires a registered API key. Configure it as a GitHub Actions repository secret named `FRED_API_KEY`; never put the key in source code, a JSON audit or a public workflow file. When the secret is absent, the collector records `BLOCKED_API_KEY_MISSING` and does not relabel revised-current FRED CSVs as historical vintages.

## Why strict V1.2 still cannot pass today

CAPE is still the binding data issue. The Shiller-derived historical CAPE observations do not have a preserved historical public-release/vintage archive in this repository. A one-month lag is a sensitivity assumption, not proof that a specific value was public and investable at the historical decision date. Therefore:

- CAPE remains `point_in_time=false`.
- The V1.2 dashboard must remain `NOT_PASSED_STRICT_PIT`.
- Any score built with a lagged CAPE proxy must be labelled `EXPLORATORY_ONLY_NOT_A_STRICT_PIT_SIGNAL`.
- The code must not mark `strict_v12_pass=true` merely because macro vintage files downloaded successfully.

To pass strictly, obtain a documented as-of CAPE source (or replace the CAPE factor with a licensed, announcement-timestamped alternative and rerun model selection/out-of-sample validation). A user-selected one-month or three-month lag may be reported as a proxy sensitivity, but it does not change the strict PIT status.

## Acceptance conditions

1. The FRED API key is stored only as the `FRED_API_KEY` Actions secret.
2. DFII10, NFCI and FEDFUNDS vintage files pass date-column, populated-vintage, observation-coverage and SHA256 checks.
3. Each factor observation is only available on/after its real-time validity interval; no later revisions leak into earlier vintages.
4. CAPE has an independently evidenced historical release/vintage series, or the model specification is formally changed and revalidated.
5. The final dashboard publishes both the strict gate and the exploratory proxy status. Missing observations are never interpolated or filled with current revised values.

## Related source documents

- FRED observations API: https://fred.stlouisfed.org/docs/api/fred/series_observations.html
- FRED vintage-date semantics: https://fred.stlouisfed.org/docs/api/fred/series_vintagedates.html
- Shiller historical data: https://www.econ.yale.edu/~shiller/data.htm

This document describes a research-quality control, not investment advice or a trading signal.
