# Point-in-Time Earnings & Index Constituents Database

This directory establishes the audited data model for a point-in-time (PIT) research database. It is intentionally separate from the monthly valuation matrix: an issuer-level event is not an index-membership observation, and a financial statement period is not the date on which its information became public.

## Current data status (2026-12-08)

### First automated event-data QA

- Quant500 source response: 65,716 issuer/filing rows, 808 CIKs, 2003-04-25 to 2026-12-03.
- Composite event key: CIK + accession. The source contains 111 accession values associated with more than one CIK; all 65,716 issuer rows are retained, all composite keys are unique, and no accession-to-URL mismatches were detected.
- 3,604 rows are flagged with uncertain announcement dates. Keep the uncertainty field; do not silently promote the publisher's provisional time_et into a verified public-release timestamp.
- Raw source SHA256: 47efa13c42baffe89cb98802060cbea37d0b32127c032bd9b21995b2f6fa0955. Normalized data SHA256: 212c9d29d819f29dcca3743e364b228b075d99e4ae15292e492f84f5089a597a.
- This is an issuer-level earnings event ledger only. It is not a constituent history, and it does not contain the full EPS/ROE facts or point-in-time analyst revisions.
### Historical membership files imported (2026-12-08)

Two U.S. membership research candidates have now been imported as source snapshots. They are not historical weights and are not official index-provider licensed data.

**S&P 500**
- File: `us/sp500-membership-intervals-fja.csv`
- 1,262 ticker membership spells; first start date 1996-01-02; latest start date 2026-08-18.
- QA: 1,262 unique ticker+start keys; zero duplicate keys; zero invalid intervals; 503 open-ended/current spells.
- Source file is from fja05680/sp500 and carries an MIT license. Retain the license notice and cite the source compiler.
- The source defines nonblank end_date as the last day in the index (inclusive); blank means still current. The source maintainer flags possible missing symbols in 1996–2000, so early history needs separate cross-validation. Corporate actions and ticker/security identity still require mapping. No index weights are supplied.

**Nasdaq-100**
- File: `us/nasdaq100-membership-snapshots-wikipedia.csv`
- 112 complete membership snapshots from 2007-02-01 to 2026-05-18; dates are strictly increasing and no snapshot contains duplicate symbols.
- Constituents per snapshot range from 100 to 108; multi-class securities are retained as supplied.
- Reconstructed from Wikipedia's structured component-change tables. Attribution and CC BY-SA 4.0 share-alike obligations apply to adapted material; the aggregator repository has no explicit LICENSE file verified.
- The source README flags missing ENDP and CMCSK removals in pre-2017 history and ticker-identity caveats. No weights are supplied.

These files are admitted as **research candidates**, not official truth. They enable a first survivorship-aware membership reconstruction, but not cap-weighted index EPS/ROE or exact historical index aggregate P/E.

### SEC bulk-data alternative discovered (2026-12-08)

The SEC documents two routes that are better suited to bulk PIT research than 808 individual Company Facts requests:

1. **Company Facts bulk ZIP**: `https://www.sec.gov/Archives/edgar/daily-index/xbrl/companyfacts.zip`. The SEC API page explicitly says the ZIP is rebuilt nightly and is the most efficient way to fetch large amounts of API data. It still needs an access test because it is hosted on SEC infrastructure and may receive the same 403 response.
2. **Financial Statement Data Sets**: `https://www.sec.gov/data-research/sec-markets-data/financial-statement-data-sets`. Quarterly ZIPs cover January 2009 through September 2026. The SUB table contains accession and filed date; NUM contains as-filed numeric facts from primary financial statements; TAG provides tag/taxonomy mapping. This is a particularly useful historical-vintage source for point-in-time work.

The second route has large quarter ZIPs (many recent files are roughly 60–120 MB compressed). The plan is to download only the needed quarterly files in CI, filter to the target CIK/accession universe, preserve each source vintage and SHA256, and retain amendments rather than overwriting earlier facts. The SEC warns these extracted datasets can contain redundancies and discrepancies and are not substitutes for original filings.

No bulk ZIP has yet been downloaded or parsed; these are registered priority alternatives, not completed financial facts.

### SEC Company Facts access test

- The first automated run requested the SEC Company Facts endpoint for all 808 CIKs in the event ledger.
- Result: 808/808 HTTP 403; 0 issuers fetched; 0 factual observations imported. The collector wrote an explicit ERROR audit and a header-only compressed placeholder, which must not be treated as an EPS/ROE database.
- SEC's developer guidance asks automated callers to identify the vendor/software and shows an administrator contact address in the declared User-Agent example; the endpoint also has a 10-requests/second fair-access cap. The collector includes a descriptive project User-Agent and a global throttle, but the request was still denied.
- No personal or invented email address has been inserted. To retry the SEC fact layer, the repository needs a real non-personal project contact address in its Actions secret/environment and the User-Agent; until then this source remains BLOCKED_HTTP_403.

- Official Hang Seng Monthly Roundup: 70 of 77 report months were found for report months 2020-07 through 2026-11. The resulting as-of observations run 2020-06 through 2026-10: Hang Seng 70 PE observations, Hang Seng TECH 69, Hang Seng China Enterprises 70. There are seven missing as-of months for HSI/HSCEI and eight for HSTECH. The official field is named "PE Ratio (Times)" and is stored as PE_REPORTED, not PE_TTM; dividend yields are stored separately. Extracted file SHA256: f09023e4455477be9c8cbf757e9b0f687296d171fa782a7f04633f06e64c6bb0. Per-report PDF SHA256 and page number are retained in the audit CSV; no PDF bulk files are republished.


| Dataset | Status | What it supports | What it does not prove |
|---|---|---|---|
| US issuer earnings-announcement event ledger | VALIDATED / imported | 65,716 issuer filing rows, 808 CIKs, 2003-04-25 to 2026-12-03; CIK+accession keys and announcement-date uncertainty flags | Historical S&P 500 membership, constituent weights or complete EPS |
| SEC Company Facts / Submissions API | BLOCKED: all 808 CIK requests returned HTTP 403; zero facts imported | Endpoint and schema collector built, but current User-Agent/access environment was not accepted | No EPS/ROE facts are admitted until SEC access is fixed; no invented contact email is used |
| Nasdaq-100 forward PE | VALIDATED / imported with explicit gaps | 1,239 weekly records converted to 287 monthly PE_NTM observations, 2001-04 to 2026-08 | PE-TTM, official Nasdaq valuation or 18 missing months |
| Hang Seng official monthly valuation | VALIDATED / PARTIAL_GAPS | 70 reports; HSI 70, HSTECH 69, HSCEI 70 PE_REPORTED observations (2020-06 to 2026-10); dividend yield separate | Official report does not define PE-TTM; 7–8 missing months; PE-TTM/PB remain unavailable |
| S&P 500 historical membership | IMPORTED / QA PASS as research candidate | 1,262 membership intervals, 1996-01-02 to 2026-08-18; MIT-licensed source file retained | Official licensed weights, float factors and full corporate-action identity mapping |
| Nasdaq-100 historical membership | IMPORTED / PARTIAL as research candidate | 112 complete change-date snapshots, 2007-02-01 to 2026-05-18; 100–108 securities per snapshot | Official Nasdaq history, historical weights, and fully validated pre-2017 change ledger |
| Hang Seng historical membership | Official current and historical-change portal located; not imported | Official Index360 current constituents and historical-change/report entry points | Free bulk historical membership/weight export; some historical change access requires account |
| Index constituent weights | Not imported | Official fact sheets and daily/month-end constituent reports are discovery sources | Complete, rights-cleared point-in-time weights for all three markets |
| Analyst EPS revisions | Schema only | Future timestamped consensus snapshots and revisions | A free, rights-cleared universal historical estimates database |

The ingestion scripts write audit JSON even on failure. A successful script commit is not a data PASS: see the audit files and retain PARTIAL until the required series, dates, rights and quality tests pass.

## Core point-in-time rule

A fact may be used only from the time it was publicly available, not from its fiscal period end.

Every fact should retain at least:
- report_period_end: the economic period the fact describes;
- announcement_date / available_at_utc: when the information first became public;
- filing_date / accepted_at_utc: regulatory filing metadata;
- accession_id, filing_url, source version, raw-file SHA256 and restatement flag.

When the exact release timestamp is unavailable, use the most conservative verified availability time (normally SEC acceptance time) and mark uncertainty. Never backdate a fact to quarter-end. A later amendment/restatement creates a new version; it must not silently overwrite what investors knew previously.

## Data model and keys

1. index-membership.csv: one row per index/security membership spell. valid_from and valid_to describe when membership was effective; announcement_date and effective_date are separate.
2. index-weights.csv: one row per security/index/as-of date. Preserve exact source units and methodology version. Do not treat market-cap weights and free-float weights as interchangeable.
3. financial-facts-pit.csv: one row per disclosed financial concept/context/version. Use CIK + accession + taxonomy/concept/context as the SEC-side identity. For non-US issuers, retain exchange and security identifiers.
4. earnings-announcements.csv.gz: issuer announcement events, anchored on CIK and SEC accession. It is an issuer event universe, not a substitute for historical constituent files.
5. analyst-earnings-revisions.csv: one row per security, estimate metric, fiscal period and timestamped consensus snapshot. Keep actual reported EPS separate from analyst estimates and revisions.

Ticker is not a durable key: it can change or be recycled. Prefer CIK for US issuers and exchange-qualified security identifiers for other markets. Maintain an explicit security-identity crosswalk with effective dates.

## Valuation construction rules

- Do not average constituent P/E or P/B ratios arithmetically to produce index P/E/PB.
- Rebuild aggregate index valuation from contemporaneous constituent market values and financial denominators, using provider-consistent share classes, float factors, index weights, currency and negative-earnings treatment.
- If index aggregate EPS is reconstructed, align the denominator with the exact index membership and effective weights at each date. Preserve loss-making constituents according to a documented method; do not silently omit them.
- Aggregate ROE should generally be calculated as total net income divided by average aggregate equity for a consistent universe and period, not as the simple average of company ROEs.
- Record index methodology changes. Rebased, restated or reconstituted histories must carry a method/version identifier.

## Return test design (not yet complete)

For each monthly valuation observation at time t, future 36/60/120-month outcomes must be calculated from an appropriate total-return index, with dividends reinvested and currency conversion handled explicitly. For each horizon, retain:
- annualized and cumulative real total return;
- maximum drawdown during the holding period;
- whether terminal real return was negative;
- local and RMB return, with FX contribution separately identified;
- starting valuation percentile and macro-state classification.

Avoid survivorship bias by applying the point-in-time membership and weight files that were effective on each date. Avoid look-ahead bias by enforcing available_at <= t. Overlapping horizon observations are statistically dependent; use block bootstrap / time-series-aware inference and report sample size and coverage. A price index is not a substitute for a total-return index.

## Source and licensing policy

- SEC EDGAR APIs (data.sec.gov) expose company facts and filing submissions without an API key. SEC data should be requested with a descriptive User-Agent and within fair-access limits. Company Facts currently aggregates standard taxonomy facts; custom tags may require reading the original filing.
- The Quant500 earnings-announcement dataset is labelled CC0 1.0 by its publisher and is stored with attribution and source SHA256. Its time_et and session are explicitly provisional; date_uncertain=yes must remain visible.
- The Nasdaq-100 forward PE candidate is attributed to History of Market and labelled CC BY 4.0. The upstream vendor is unidentified; it is a weekly terminal consensus series and not an official Nasdaq metric. The separately calculated daily series is excluded. Preserve attribution and license.
- HKEX issuer filings contain issuer-provided documents; the exchange's legal notice warns that copyright/usage rights may belong to HKEX, authors or other parties. This project should retain source metadata and links, not republish bulk documents until permissions are cleared.
- Community historical constituent/weight datasets without an explicit license remain discovery references only. Do not copy their data into this repository.
- Commercial sources such as Siblis or licensed index constituent/weight providers must be marked as paid/licensed; no non-commercial free-tier snapshots are to be represented as a continuous monthly history.

## Automated ingestion and QA

data/index-pit/us/earnings-events-audit.json and data/index-pit/ndx/forward-pe-audit.json are generated by the collectors. Raw downloads are compressed with deterministic gzip (mtime=0); source SHA256 is computed over the exact uncompressed response bytes. Monthly matrix observations retain observed date, source, frequency, source field, raw-file path and hash.

Required future gates before the 3/5/10-year research stage:
1. rights and redistribution review;
2. unique key / duplicate check;
3. complete date coverage report, including explicit gaps;
4. membership and weight reconciliation to official notices;
5. fact availability / accession / restatement QA;
6. aggregate EPS, ROE and book-value reconstruction validation;
7. independent total-return series verification;
8. point-in-time backtest and out-of-sample / block-bootstrap validation.

A missing field remains missing. No interpolation, forward-fill, backcasting or model-estimated value is admitted as a realized historical observation.
