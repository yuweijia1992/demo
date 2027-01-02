# Investment system hardening: evidence contracts and release gates

This change adds enforceable data contracts. A green script means the contract was checked; it does **not** mean missing evidence was fabricated or that the underlying product/index is investable.

## Seven-sleeve return data contract

- Canonical research panel: \`data/asset-returns/asset-return-panel-standard-v1.csv\`.
- One row per month and sleeve. Each row carries the period, period end, value/unit/currency, return basis, upstream quality code, source/method, source file SHA256, investability class, officiality status and a separately labelled dataset-recorded timestamp.
- \`observation_timestamp\` is intentionally blank where the provider did not supply an observation/release timestamp. A month-end period label is not treated as a first-known timestamp.
- \`formal_backtest_eligible=false\` for every row in this mixed-source release until contemporaneous investability, licensing, product fees/tracking and source vintage are separately proven.

## Company valuation readiness

- \`data/valuation-model/valuation-readiness-audit.json\` assesses 49 issuers against issuer-report content verification, statements, ROIC, net debt, current fully diluted shares, dividend-per-share history, cost of capital and bear/base/bull value range.
- READY is an all-gates conjunction. A report link, provider row count, non-null metric or manually entered forecast alone cannot pass a gate.
- A BLOCKED company remains available as a research record; it cannot be presented as a verified per-share fair value.

## PIT source versions
- The published PIT source-version ledger deliberately withholds numeric financial values until redistribution rights are confirmed; it preserves source lineage and a one-way SHA256 of each value. No numeric value is silently promoted to a verified PIT series.

- \`data/financial-standardized/pit-source-version-ledger.csv\` records report period, candidate announcement date, independently verified first-available date (when evidenced), provider/source, original raw field, currency/unit, captured time, source archive SHA256, version/revision IDs and restatement status.
- Candidate announcement dates are not interchangeable with verified first-available dates.
- Historical backtests may consume only rows with verified first-available time, exact source evidence and version/restatement lineage. Unknown vendor vintage remains blocked.

## FIRE robustness

- \`data/fire-robustness-audit.json\` reports historical subperiod return/volatility/drawdown, regime-specific asset correlations, existing 12/24/36-month common-path depletion sensitivity, and five deterministic 50-year stress paths.
- Deterministic stress outcomes are single scenario calculations, never probabilities. Historical regimes share the same 249-month mixed-source sample and are not independent histories.

## Release process

1. Rebuild the estimated data layer and its provenance panel.
2. Run company-valuation, PIT, FIRE, risk, HTML and browser checks.
3. Generate the consolidated acceptance report and release manifest.
4. Publish only if technical failures are zero and the deployed main branch still matches every output/code SHA256 in the manifest.
5. PARTIAL means deployable with blockers prominently disclosed; it never upgrades a proxy or unresolved license to official status. FAIL blocks deployment.


## Freshness and partial-source behaviour (2027-01 update)

- Source collection status and output-file availability are separate facts. An `OK` audit must match its output SHA256 and expected row count.
- A `PARTIAL` source remains a warning even when a previous CSV is preserved. That file is labelled as a stale reference and is never reported as a successful refresh.
- The A-share dashboard reads the valuation, industry and financial audit files together with their CSV outputs. It displays collection status and audit age instead of treating an old output as current.
- Financial quality snapshots publish field-level coverage counts and sector-specific missing-field disclosure. Missing ROIC, net debt and bank/insurance metrics remain blank; no proxy is substituted into a verified field.
- The seven-sleeve research portfolio publishes a separate formal-investability gate. Zero rows are eligible for a formal strategy backtest until product history, point-in-time source vintage, licensing and execution-cost evidence are complete.
- The estimated risk model applies the stated one-way cost to initial deployment and rebalances and reports 0/10/25/50 bp sensitivity. This is not a substitute for fund fees, bid-ask spreads, slippage, tax, withholding, FX conversion or tracking-error modelling.

## GitHub Pages source setting

The repository-level Pages setting must be `Build and deployment → Source → GitHub Actions`. This setting is outside the files in the repository; the custom deployment workflow cannot stop GitHub's separate branch-source deployment path until a repository administrator switches the setting.
