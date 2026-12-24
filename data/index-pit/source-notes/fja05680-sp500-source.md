# S&P 500 historical ticker intervals — source and attribution

- Upstream project: https://github.com/fja05680/sp500
- Source file: [S&P 500 Ticker Intervals.csv](https://github.com/fja05680/sp500/blob/master/S%26P%20500%20Ticker%20Intervals.csv)
- Raw source: https://raw.githubusercontent.com/fja05680/sp500/master/S%26P%20500%20Ticker%20Intervals.csv
- Upstream license: MIT License; the upstream LICENSE text is preserved at `data/index-pit/licenses/fja05680-sp500-MIT-LICENSE.txt`.
- Copyright notice: Farrell J. Aultman, 2019–2020 (per upstream LICENSE).
- Local snapshot retrieval date: 2026-12-24.
- Source file fields: `ticker,company,start_date,end_date`.
- Upstream README explains that `start_date` is the first date a ticker is a member and `end_date` is the first date it is no longer a member; an empty end date means the membership interval is open. A ticker may recur after leaving or be reused by a different company.
- The upstream project describes its historical reconstruction as using S&P announcements where available, plus SEC filings, company announcements, news/exchange notices, and, for some earlier dates, trading-volume evidence or the original historical list. This is a curated third-party reconstruction, not a raw S&P index-provider feed.
- The interval file does not include historical constituent weights. Tickers are not permanent issuer identifiers; symbol reuse and corporate actions require security-master resolution before point-in-time equity backtests.
- This MIT license applies to the upstream repository's code/data distribution as stated by that repository. It does not grant a license to S&P Dow Jones Indices trademarks, index marks, or other separately licensed index data products.

## Local integrity

The normalizer records the exact raw CSV SHA-256 in the normalized ledger and audit JSON. The normalized file preserves source dates and company names; it does not invent notice dates, announcement dates, or weights.
