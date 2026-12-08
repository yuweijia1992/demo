# China Monthly CPI Deflator — Source and QA Record

Updated: 2026-12-08

## Purpose

This monthly CPI level is used only to convert nominal CNY asset returns into realized real purchasing-power returns. It is not an inflation forecast.

## Sources

1. **OECD Main Economic Indicators via FRED**
   - Series: `CHNCPIALLMINMEI`
   - Frequency: monthly; index base 2015=100
   - FRED page: https://fred.stlouisfed.org/series/CHNCPIALLMINMEI
   - Current matrix coverage: 2006-01 through 2025-04
2. **UN Statistics Division — Monthly Bulletin of Statistics**
   - Series code: `5001`
   - Country M49: `156` (China)
   - Frequency: monthly
   - Data service: https://unstats.un.org/UNSD/mbs/api/wsMbsServices.asmx
   - DataView: https://unstats.un.org/unsd/mbs/app/DataView.aspx?cid=156&p=M&tid=6&yearfrom=2006&yearto=2026
   - Parsed source coverage: 2011-01 through 2026-09; 189 observations
   - Raw response: `data/index-pit/cn/china-cpi-un-mbs-response.xml`
   - Raw response SHA256: recorded on every refresh at `refresh_sources.china_cpi_un_mbs.raw_response_sha256` in `data/investment-monthly-manifest.json` (the XML includes extraction metadata, so the hash changes between runs even when observations do not).

## Cross-source splice

- The composite uses OECD/FRED monthly levels through 2025-04.
- UN MBS is used only after 2025-04.
- There are 172 overlapping months in the two source series.
- The latest 12 overlap-month level ratios are exactly 1.0000; relative range is 0.0000%.
- The accepted splice scale is 1.0000.
- Composite source coverage: 2005-12 through 2026-09 (2005-12 is the calculation predecessor); matrix coverage: 2006-01 through 2026-09.
- CPI month-on-month and year-on-year changes are derived from the joined monthly index levels.

## Breaks and missing-data policy

- UN MBS marks a series break at 2016-01 (footnote 708). The composite does not use UN MBS to bridge this break: OECD/FRED supplies the continuous history through 2025-04.
- 2026-10 and 2026-11 have no verified CPI level in this composite and remain blank.
- No forward-fill, linear interpolation, zero-imputation or estimated CPI values are used.
- The monthly refresh manifest records the parsed coverage, overlap count, splice ratio, break month and raw-response SHA256.

## Real-return formula

For an asset's nominal CNY return and China CPI month-on-month inflation:

`Real CNY return = (1 + nominal CNY return) / (1 + CPI MoM) - 1`

Only months with both valid nominal returns and CPI observations are included.
