# US Treasury 7–10 Year Total-Return Data Availability

Updated: 2026-12-08

## Decision

The monthly RMB matrix keeps the official 7–10 year US Treasury index field blank until a reproducible historical monthly total-return level series is available. It uses the IEF ETF as a separately identified investable proxy; it does not relabel IEF as an official index.

## Sources checked

1. **S&P U.S. Treasury Bond 7–10 Year Index** — the provider page identifies the series as Total Return and gives a launch date of 24 March 2010. The provider notes that data before launch are hypothetical back-tested. The public page exposes selected return horizons and an export interface, but this project has not verified a free, complete monthly historical CSV suitable for reproducible import.
   - Provider: https://www.spglobal.com/spdji/en/indices/fixed-income/sp-us-treasury-bond-7-10-year-index/
2. **Safe Rate 7–10 Year US Treasury Total Return Index** — the page states inception on 30 September 2008 and provides a free calendar-year history CSV. It describes 218 monthly rebalances, but the publicly described download is annual returns, not a monthly index-level file. Therefore it is not used to fabricate monthly returns.
   - Provider: https://saferate.com/treasury/indices/7-10-year
3. **IEF ETF** — used as an investable proxy. Monthly adjusted total returns come from Yahoo Finance via the HerdingAI monthly-return collection. The source panel covers 2006-01 through 2026-07 in the current matrix (247 monthly returns). It includes fund fees, tracking difference and ETF-specific effects.
   - Ticker: IEF (iShares 7–10 Year Treasury Bond ETF)
   - Source repository: https://github.com/HerdingAI/stock-price-returns
   - RMB conversion: (1 + USD ETF return) × (USD/CNY at month t ÷ USD/CNY at month t-1) − 1.

## QA and usage rules

- Official index series and IEF ETF proxy remain separate fields.
- Do not use Treasury yields (such as DGS10) as a substitute for bond total returns.
- Do not splice IEF into an official index history without a visible proxy boundary.
- IEF may be used in a separately labeled investable-proxy sensitivity test.
- The official index field remains missing until a source file, license/terms, date coverage, SHA256 and monthly continuity audit are available.
