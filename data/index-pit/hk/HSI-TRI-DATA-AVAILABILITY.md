# Hang Seng Index Total Return history: availability and proxy policy

Updated: 2026-12-08

## Finding

Hang Seng Indexes publishes the Hang Seng Index Gross Total Return Index and Net Total Return Index. The official TRI methodology reinvests constituent cash dividends; it is the correct benchmark family for dividend-inclusive Hang Seng performance.

Official source pages:
- TRI Series: https://www.hsi.com.hk/index-resources/total-return-index-series/
- Index details (current HSI, Gross TRI and Net TRI values): https://www.hsi.com.hk/en-hk/indexes/all-indexes/index-details/?seriesCode=hsi
- Historical data availability and subscription schedule: https://www.hsi.com.hk/static/uploads/contents/en/products/data_subscription/pdf_eng.pdf

The official data-availability schedule dated 7 November 2025 lists HSI Gross Total Return Index daily-close history from 11 October 2004 and Net Total Return Index daily-close history from 25 February 2009. The schedule prices historical daily-close data at HK$1,000 per consecutive five-year block. Therefore, a continuous 2006-present official TRI history is not currently treated as a freely redistributable public download.

## Research treatment

1. Do not fill `hang_seng_total_return_index_hkd` or `hang_seng_total_return_pct` with the price index, a current TRI observation, or a reconstructed dividend series.
2. Keep the existing `2800.HK` adjusted-close total-return proxy in its own fields. It is an ETF proxy with fund fees, tracking difference, tax treatment and distribution-adjustment conventions; it is not the official HSI TRI.
3. Keep the 2800.HK proxy in a separate sensitivity/backtest panel. Do not splice it into official HSI TRI history.
4. If official HSI TRI historical data is later lawfully obtained under a suitable subscription/license, preserve the original daily file, source timestamp, license scope and SHA256, then resample the last trading-day level to month-end.
5. Report the sample start and effective observations for official TRI and 2800.HK separately.

## Current database status

- Official HSI TRI historical monthly observations in the public matrix: 0.
- 2800.HK adjusted ETF proxy: available from 2008-01 at index-level frequency in the current monthly refresh design; returns begin one month later.
- No interpolation or forward-fill is permitted.
- Full global portfolio and HSI-specific predictive conclusions remain blocked on the official TRI leg if the research design requires official index returns.

## Conclusion

The blocker is not an unknown URL or an unimplemented parser alone: the official historical TRI daily-close series is listed as a subscription data product. Continue with the 2800.HK proxy as a clearly separate robustness sample while retaining official TRI as a licensed-data enhancement, not as a prerequisite for every other market's research.
