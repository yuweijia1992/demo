#!/usr/bin/env python3
"""Create a source-audited post-delisting shareholder-outcome ledger.

The manually curated event map records only facts supported by the linked
public announcements. It distinguishes successor-share conversion, conditional
cash tender, and OTC/NEEQ transfer. OTC opening quotation bands are explicitly
not treated as realized cash recoveries. Unverified fields remain blank.
"""
from __future__ import annotations

import csv
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "data/valuation-return-study"
PILOT = BASE / "delisted-price-pilot" / "delisted-price-pilot.csv"
OUT_CSV = BASE / "delisted-price-pilot" / "delisted-event-ledger.csv"
OUT_JSON = BASE / "delisted-price-pilot" / "delisted-event-ledger-audit.json"

# Source URLs below point to exchange, China Securities Depository and Clearing,
# CNINFO, issuer, broker/custodian, or other public notices. Fields are only
# populated where the cited notice explicitly supports the claim.
EVENTS = {
    "000508": {
        "event_type": "PUBLIC_FLOAT_SHARE_EXCHANGE",
        "successor_code": "000931",
        "successor_name": "中关村科技",
        "successor_shares_per_old_share": 1.0,
        "conversion_date": "1999-07-12",
        "shareholder_outcome": "Eligible former social-public shareholders received successor shares at 1:1; other share classes are not automatically covered by this record.",
        "otc_or_successor_code": "",
        "otc_or_successor_name": "",
        "cash_offer_price_cny": "",
        "cash_offer_scope": "",
        "board_start_date": "",
        "board_expected_by_date": "",
        "board_opening_quote_low_cny": "",
        "board_opening_quote_high_cny": "",
        "transfer_frequency": "",
        "evidence_status": "CONFIRMED_WITH_SHARE_CLASS_SCOPE",
        "recovery_amount_status": "SUCCESSOR_SHARES_NOT_CASH; subsequent 000931 returns still need to be linked",
        "source_grade": "A_OFFICIAL_CSRC_AND_CNINFO",
        "source_titles": "CSRC-approved restructuring/share conversion; Zhongguancun annual report corporate-history disclosure",
        "source_urls": "https://www.csrc.gov.cn/csrc/c100024/c1492371/1492371/files/5edc24e4e30347888b30b7cfee877a42.pdf|https://static.cninfo.com.cn/finalpage/2007-11-29/35626626.PDF",
        "caveat": "The 1:1 exchange is for eligible social-public shareholders. Some non-public legal-person shares were subject to a different unresolved outcome; do not apply 1:1 to every share class."
    },
    "000658": {
        "event_type": "POST_DELISTING_AGENCY_TRANSFER",
        "successor_code": "",
        "successor_name": "",
        "successor_shares_per_old_share": "",
        "conversion_date": "",
        "shareholder_outcome": "Original shares began agency transfer on the two-networks/delisted-company board; this is continued share ownership and market transfer, not cash redemption.",
        "otc_or_successor_code": "400022",
        "otc_or_successor_name": "海洋3",
        "cash_offer_price_cny": "",
        "cash_offer_scope": "",
        "board_start_date": "2004-05",
        "board_expected_by_date": "",
        "board_opening_quote_low_cny": "",
        "board_opening_quote_high_cny": "",
        "transfer_frequency": "",
        "evidence_status": "CONFIRMED_MONTH_ONLY",
        "recovery_amount_status": "OTC_SHARES; realized proceeds depend on each shareholder's actual sales",
        "source_grade": "A_ISSUER_REPORT",
        "source_titles": "ST海洋 annual report describing May 2004 agency-transfer listing and code 400022",
        "source_urls": "https://money.finance.sina.com.cn/corp/view/vCB_AllBulletinDetail.php?id=9262139&stockid=000658",
        "caveat": "Source confirms May 2004 but not a specific first trading day or a cash settlement amount."
    },
    "000765": {
        "event_type": "OTC_TRANSFER_THEN_RELISTING_SAME_ISSUER",
        "successor_code": "001267",
        "successor_name": "汇绿生态",
        "successor_shares_per_old_share": "",
        "conversion_date": "",
        "otc_or_successor_code": "400038",
        "otc_or_successor_name": "汇绿5",
        "cash_offer_price_cny": "",
        "cash_offer_scope": "",
        "board_start_date": "",
        "board_expected_by_date": "",
        "relisting_date": "2021-11-17",
        "board_opening_quote_low_cny": "",
        "board_opening_quote_high_cny": "",
        "transfer_frequency": "",
        "evidence_status": "CONFIRMED_RELISTING_AND_CUSTODY_CONTINUITY",
        "recovery_amount_status": "SAME_ISSUER_RELISTING; do not model as cash settlement; verify shareholder-specific custody/quantity history",
        "source_grade": "A_ISSUER_GUIDE_AND_BROKER_CUSTODY_NOTICE",
        "source_titles": "汇绿生态 relisting investor instruction; broker notice for 000765/400038 legacy custody; 2021-11-17 relisting",
        "source_urls": "https://epaper.cs.com.cn/zgzqb/html/2021-09/08/nw.D110000zgzqb_20210908_1-A10.htm|https://www.95579.com/main/a/20210913/27197.shtml",
        "caveat": "The sources establish same-issuer relisting and custody-record continuity; they do not provide a universal numerical conversion ratio."
    },
    "000866": {
        "event_type": "CONDITIONAL_REMAINING_SHARE_CASH_TENDER",
        "successor_code": "",
        "successor_name": "",
        "successor_shares_per_old_share": "",
        "conversion_date": "",
        "otc_or_successor_code": "",
        "otc_or_successor_name": "",
        "cash_offer_price_cny": 13.95,
        "cash_offer_scope": "Only shares validly tendered under the residual-share acquisition process; second-stage filings were settled by 2006-06-30. This is not proof that every remaining shareholder received cash.",
        "cash_settlement_date": "2006-06-30",
        "tendered_shares_second_stage": 1789948,
        "board_start_date": "",
        "board_expected_by_date": "",
        "board_opening_quote_low_cny": "",
        "board_opening_quote_high_cny": "",
        "transfer_frequency": "",
        "evidence_status": "CONFIRMED_CONDITIONAL_TENDER",
        "recovery_amount_status": "CASH_TENDER_ONLY_FOR_VALIDLY_SUBMITTED_SHARES; unsold residual holdings require separate tracing",
        "source_grade": "A_ISSUER_NOTICE",
        "source_titles": "Sinopec notice on second-stage residual-share acquisition result; cash settlement completed 2006-06-30",
        "source_urls": "https://qxb-pdf-osscache.qixin.com/AnBaseinfo/f0af70f186c5cb7981ff0d9e49d0e1b5.pdf|https://static.cninfo.com.cn/finalpage/2006-06-21/cninfo_gszx_lsgg17545467.html",
        "caveat": "Do not multiply 13.95 yuan by every historical share without proving tender eligibility, submission and completion."
    },
    "000578": {
        "event_type": "ABSORPTION_MERGER_SHARE_EXCHANGE",
        "successor_code": "000792",
        "successor_name": "盐湖钾肥（后续为盐湖股份）",
        "successor_shares_per_old_share": 0.3448275862,
        "old_shares_per_successor_share": 2.9,
        "conversion_date": "2011-03-15",
        "otc_or_successor_code": "",
        "otc_or_successor_name": "",
        "cash_offer_price_cny": "",
        "cash_offer_scope": "",
        "board_start_date": "",
        "board_expected_by_date": "",
        "board_opening_quote_low_cny": "",
        "board_opening_quote_high_cny": "",
        "transfer_frequency": "",
        "evidence_status": "CONFIRMED_SHARE_EXCHANGE",
        "recovery_amount_status": "SUCCESSOR_SHARES; compute subsequent 000792/盐湖股份 total return plus distributions",
        "source_grade": "A_ISSUER_IMPLEMENTATION_NOTICE_AND_TERMINATION_NOTICE",
        "source_titles": "盐湖钾肥换股实施公告; 盐湖集团终止上市公告",
        "source_urls": "https://money.finance.sina.com.cn/corp/view/vCB_AllBulletinDetail.php?id=671396&stockid=000578|https://file.finance.sina.com.cn/211.154.219.97%3A9494/MRGG/CNSESZ_STOCK/2011/2011-3/2011-03-21/677429.PDF",
        "caveat": "2.90 old shares convert to 1 successor share; fractional-share handling and any shareholder cash option must follow the implementation notice."
    },
    "300186": {
        "event_type": "ABSORPTION_MERGER_SHARE_EXCHANGE",
        "successor_code": "300498",
        "successor_name": "温氏股份",
        "successor_shares_per_old_share": 0.807,
        "conversion_date": "2015-10-30",
        "otc_or_successor_code": "",
        "otc_or_successor_name": "",
        "cash_offer_price_cny": "",
        "cash_offer_scope": "",
        "board_start_date": "",
        "board_expected_by_date": "",
        "board_opening_quote_low_cny": "",
        "board_opening_quote_high_cny": "",
        "transfer_frequency": "",
        "evidence_status": "CONFIRMED_SHARE_EXCHANGE",
        "recovery_amount_status": "SUCCESSOR_SHARES; compute subsequent 300498 total return plus distributions",
        "source_grade": "A_ISSUER_IMPLEMENTATION_NOTICE",
        "source_titles": "温氏股份吸收合并大华农换股实施公告",
        "source_urls": "https://money.finance.sina.com.cn/corp/view/vCB_AllBulletinDetail.php?id=2034466&stockid=300186",
        "caveat": "Each 1 share of 大华农 converted to 0.8070 share of 温氏股份 for shareholders on the record-date register."
    },
    "000693": {
        "event_type": "POST_DELISTING_OTC_TRANSFER",
        "successor_code": "",
        "successor_name": "",
        "successor_shares_per_old_share": "",
        "conversion_date": "",
        "otc_or_successor_code": "400075",
        "otc_or_successor_name": "R华泽1",
        "cash_offer_price_cny": "",
        "cash_offer_scope": "",
        "board_start_date": "2021-11-19",
        "board_expected_by_date": "",
        "board_opening_quote_low_cny": "",
        "board_opening_quote_high_cny": "",
        "transfer_frequency": "WEEKLY_FRIDAY_AS_LAST_REPORTED",
        "evidence_status": "CONFIRMED_OTC_CODE_AND_START_DATE",
        "recovery_amount_status": "OTC_SHARES; no cash redemption evidenced; 2026 broker notice reports business inactivity and reporting problems",
        "source_grade": "A_ISSUER_BOARD_NOTICE",
        "source_titles": "R华泽1 2025/2026 board risk notice; confirms 400075 and 2021-11-19 board entry",
        "source_urls": "https://pdf.dfcfw.com/pdf/H2_AN202512041793826043_1.pdf?1764865230000.pdf=|https://money.finance.sina.com.cn/corp/view/vCB_AllBulletinDetail.php?id=12289845&stockid=000693",
        "caveat": "Do not treat OTC continuation as recovered principal. The cited 2026 notice says operations are inactive, with missing annual-report disclosure."
    },
    "002509": {
        "event_type": "TRADE_BASED_DELISTING",
        "successor_code": "",
        "successor_name": "",
        "successor_shares_per_old_share": "",
        "conversion_date": "",
        "otc_or_successor_code": "",
        "otc_or_successor_name": "",
        "cash_offer_price_cny": "",
        "cash_offer_scope": "",
        "board_start_date": "",
        "board_expected_by_date": "",
        "board_opening_quote_low_cny": "",
        "board_opening_quote_high_cny": "",
        "transfer_frequency": "",
        "evidence_status": "DELISTING_CONFIRMED_POST_DELIST_EVENT_UNVERIFIED",
        "recovery_amount_status": "UNKNOWN; board-code and actual post-delisting transfer still require primary-source confirmation",
        "source_grade": "A_CNINFO_ISSUER_NOTICE",
        "source_titles": "天广中茂股票退市整理期风险提示",
        "source_urls": "https://static.cninfo.com.cn/finalpage/2020-07-14/1208027640.PDF",
        "caveat": "The 002509 issuer was 天广中茂; the short trading name 天茂退 is not evidence of a cash tender or a successor security."
    },
    "000939": {
        "event_type": "POST_DELISTING_OTC_TRANSFER",
        "successor_code": "",
        "successor_name": "",
        "successor_shares_per_old_share": "",
        "conversion_date": "",
        "otc_or_successor_code": "400096",
        "otc_or_successor_name": "凯迪1",
        "cash_offer_price_cny": "",
        "cash_offer_scope": "",
        "board_start_date": "2021-10-29",
        "board_expected_by_date": "",
        "board_opening_quote_low_cny": 0.14,
        "board_opening_quote_high_cny": 0.16,
        "transfer_frequency": "WEEKLY_FRIDAY",
        "evidence_status": "CONFIRMED_OTC_CODE_START_DATE_AND_INITIAL_QUOTE_BAND",
        "recovery_amount_status": "OTC_SHARES; opening quote band is not an executed shareholder recovery price",
        "source_grade": "A_ISSUER_TRANSFER_NOTICE",
        "source_titles": "凯迪生态股票转让公告; SZSE termination and CSDC registration notices",
        "source_urls": "https://pdf.dfcfw.com/pdf/H2_AN202110271525339490_1.pdf|https://www.szse.cn/disclosure/notice/t20201028_582723.html|https://www.szse.cn/www/disclosure/notice/t20201224_583948.html",
        "caveat": "Initial quote range 0.14-0.16 yuan per share is an opening quote band, not a verified trade or a guarantee of sale."
    },
    "000780": {
        "event_type": "ABSORPTION_MERGER_SHARE_EXCHANGE",
        "successor_code": "001289",
        "successor_name": "龙源电力",
        "successor_shares_per_old_share": 0.3407,
        "conversion_date": "2022-01-21",
        "otc_or_successor_code": "",
        "otc_or_successor_name": "",
        "cash_offer_price_cny": "",
        "cash_offer_scope": "Separate cash option for dissenting shareholders may apply; check eligibility and individual exercise before using.",
        "board_start_date": "",
        "board_expected_by_date": "",
        "board_opening_quote_low_cny": "",
        "board_opening_quote_high_cny": "",
        "transfer_frequency": "",
        "evidence_status": "CONFIRMED_SHARE_EXCHANGE; CASH_OPTION_REQUIRES_SEPARATE_ELIGIBILITY",
        "recovery_amount_status": "SUCCESSOR_SHARES; apply 0.3407 ratio, plus any valid cash-option claim; calculate later 001289 total return",
        "source_grade": "A_ISSUER_IMPLEMENTATION_NOTICE_AND_SZSE",
        "source_titles": "平庄能源换股实施公告; SZSE delisting announcement",
        "source_urls": "https://pdf.dfcfw.com/pdf/H2_AN202112131534352762_1.pdf|https://www.szse.cn/www/disclosure/notice/company/t20220120_590745.html",
        "caveat": "One ST平能 share converts to 0.3407 Longyuan Power A shares for holders on the merger record date; do not ignore dissenting-shareholder cash-option eligibility."
    },
    "002147": {
        "event_type": "POST_DELISTING_OTC_TRANSFER",
        "successor_code": "",
        "successor_name": "",
        "successor_shares_per_old_share": "",
        "conversion_date": "",
        "otc_or_successor_code": "400130",
        "otc_or_successor_name": "新光3",
        "cash_offer_price_cny": "",
        "cash_offer_scope": "",
        "board_start_date": "2022-08-24",
        "board_expected_by_date": "",
        "board_opening_quote_low_cny": "",
        "board_opening_quote_high_cny": "",
        "transfer_frequency": "",
        "evidence_status": "CONFIRMED_OTC_CODE_AND_START_DATE",
        "recovery_amount_status": "OTC_SHARES; actual sale proceeds depend on later market transactions",
        "source_grade": "A_ISSUER_REPORT_AND_BROKER_CONFIRMATION",
        "source_titles": "新光圆成 2025 annual report corporate-history section; broker notice on delisted-board transfer",
        "source_urls": "https://vip.stock.finance.sina.com.cn/corp/view/vCB_AllBulletinDetail.php?id=12244795&stockid=002147|https://www.citics.com/newsite/tzgg/ywgg/202207/t20220704_1168908.html",
        "caveat": "Board code and start date establish continuing tradability, not realized cash recovery."
    },
    "300325": {
        "event_type": "POST_DELISTING_OTC_TRANSFER",
        "successor_code": "",
        "successor_name": "",
        "successor_shares_per_old_share": "",
        "conversion_date": "",
        "otc_or_successor_code": "400143",
        "otc_or_successor_name": "",
        "cash_offer_price_cny": "",
        "cash_offer_scope": "",
        "board_start_date": "",
        "board_expected_by_date": "2022-08-29",
        "board_opening_quote_low_cny": "",
        "board_opening_quote_high_cny": "",
        "transfer_frequency": "",
        "evidence_status": "CONFIRMED_BOARD_CODE; START_DATE_ONLY_EXPECTED",
        "recovery_amount_status": "OTC_SHARES; actual start date and actual sale prices need primary board notice",
        "source_grade": "B_BROKER_CUSTODIAN_NOTICE_AND_CSDC",
        "source_titles": "德威退 share confirmation notice; CSDC termination of exchange registration",
        "source_urls": "https://www.cs.ecitic.com/newsite/tzgg/ywgg/202207/t20220708_1169055.html|https://www.szse.cn/disclosure/notice/t20220628_594376.html",
        "caveat": "The cited broker notice gives an expected date only; it must not be treated as the actual first transfer date."
    },
    "002013": {
        "event_type": "ABSORPTION_MERGER_SHARE_EXCHANGE",
        "successor_code": "600372",
        "successor_name": "中航电子（后续中航机载）",
        "successor_shares_per_old_share": 0.6647,
        "conversion_date": "2023-03-16",
        "otc_or_successor_code": "",
        "otc_or_successor_name": "",
        "cash_offer_price_cny": "",
        "cash_offer_scope": "Dissenting shareholders could have a separate cash option; only treat as cash recovery if exercise eligibility and payment are evidenced.",
        "board_start_date": "",
        "board_expected_by_date": "",
        "board_opening_quote_low_cny": "",
        "board_opening_quote_high_cny": "",
        "transfer_frequency": "",
        "evidence_status": "CONFIRMED_SHARE_EXCHANGE; CASH_OPTION_REQUIRES_SEPARATE_ELIGIBILITY",
        "recovery_amount_status": "SUCCESSOR_SHARES; apply 0.6647 ratio and continue with 600372 successor returns",
        "source_grade": "A_ISSUER_IMPLEMENTATION_NOTICE",
        "source_titles": "中航机电换股实施公告; termination notice",
        "source_urls": "https://vip.stock.finance.sina.com.cn/corp/view/vCB_AllBulletinDetail.php?id=8887692&stockid=002013|https://money.finance.sina.com.cn/corp/view/vCB_AllBulletinDetail.php?id=8887407&stockid=002013",
        "caveat": "One 002013 share converted to 0.6647 600372 shares for holders on the 2023-03-16 record date; cash option claims must be separately traced."
    },
    "300336": {
        "event_type": "POST_DELISTING_OTC_TRANSFER",
        "successor_code": "",
        "successor_name": "",
        "successor_shares_per_old_share": "",
        "conversion_date": "",
        "otc_or_successor_code": "400180",
        "otc_or_successor_name": "R新文化1",
        "cash_offer_price_cny": "",
        "cash_offer_scope": "",
        "board_start_date": "2023-09-06",
        "board_expected_by_date": "",
        "board_opening_quote_low_cny": 0.24,
        "board_opening_quote_high_cny": 0.26,
        "transfer_frequency": "WEEKLY_FRIDAY",
        "evidence_status": "CONFIRMED_OTC_CODE_START_DATE_AND_INITIAL_QUOTE_BAND",
        "recovery_amount_status": "OTC_SHARES; initial quote range is not actual execution price",
        "source_grade": "A_ISSUER_TRANSFER_NOTICE",
        "source_titles": "新文化股票转让公告",
        "source_urls": "https://vip.stock.finance.sina.com.cn/corp/view/vCB_AllBulletinDetail.php?id=9503106&stockid=300336",
        "caveat": "The 0.24-0.26 yuan range is the first-day quote band for the limited transferable float, not a guaranteed exit value."
    },
    "002751": {
        "event_type": "POST_DELISTING_OTC_TRANSFER",
        "successor_code": "",
        "successor_name": "",
        "successor_shares_per_old_share": "",
        "conversion_date": "",
        "otc_or_successor_code": "400188",
        "otc_or_successor_name": "易尚3",
        "cash_offer_price_cny": "",
        "cash_offer_scope": "",
        "board_start_date": "2023-09-13",
        "board_expected_by_date": "",
        "board_opening_quote_low_cny": 0.82,
        "board_opening_quote_high_cny": 0.90,
        "transfer_frequency": "MONDAY_WEDNESDAY_FRIDAY_AT_LAUNCH",
        "evidence_status": "CONFIRMED_OTC_CODE_START_DATE_AND_INITIAL_QUOTE_BAND",
        "recovery_amount_status": "OTC_SHARES; initial quote band is not executed recovery",
        "source_grade": "A_ISSUER_TRANSFER_NOTICE",
        "source_titles": "易尚3 stock transfer announcement; later change of transfer frequency",
        "source_urls": "https://vip.stock.finance.sina.com.cn/corp/view/vCB_AllBulletinDetail.php?id=9515656&stockid=002751|https://vip.stock.finance.sina.com.cn/corp/view/vCB_AllBulletinDetail.php?id=10180330&stockid=002751",
        "caveat": "The launch frequency was three days per week; from 2024-05-07 it changed to weekly Friday after failure to publish the 2023 annual report."
    },
    "002113": {
        "event_type": "POST_DELISTING_OTC_TRANSFER",
        "successor_code": "",
        "successor_name": "",
        "successor_shares_per_old_share": "",
        "conversion_date": "",
        "otc_or_successor_code": "400197",
        "otc_or_successor_name": "",
        "cash_offer_price_cny": "",
        "cash_offer_scope": "",
        "board_start_date": "",
        "board_expected_by_date": "2023-10-23",
        "board_opening_quote_low_cny": "",
        "board_opening_quote_high_cny": "",
        "transfer_frequency": "",
        "evidence_status": "CONFIRMED_BOARD_CODE; START_DATE_ONLY_EXPECTED",
        "recovery_amount_status": "OTC_SHARES; actual transfer start/transactions need further board notice",
        "source_grade": "B_BROKER_CUSTODIAN_NOTICE",
        "source_titles": "*ST天润 share confirmation notice",
        "source_urls": "https://www.cs.ecitic.com/newsite/tzgg/ywgg/202308/t20230817_1180886.html",
        "caveat": "The cited notice states expected entry before 2023-10-23; exact first trading day is not independently verified here."
    },
    "002740": {
        "event_type": "POST_DELISTING_OTC_TRANSFER",
        "successor_code": "",
        "successor_name": "",
        "successor_shares_per_old_share": "",
        "conversion_date": "",
        "otc_or_successor_code": "",
        "otc_or_successor_name": "",
        "cash_offer_price_cny": "",
        "cash_offer_scope": "",
        "board_start_date": "",
        "board_expected_by_date": "",
        "board_opening_quote_low_cny": "",
        "board_opening_quote_high_cny": "",
        "transfer_frequency": "",
        "evidence_status": "DELISTING_AND_BOARD_DESTINATION_CONFIRMED; BOARD_CODE_NOT_VERIFIED",
        "recovery_amount_status": "OTC_SHARES_EXPECTED; board code/start date and sales prices unverified",
        "source_grade": "B_BROKER_NOTICE_AND_ISSUER_TERMINATION_ANNOUNCEMENT",
        "source_titles": "*ST爱迪 delisting and board-transfer notices",
        "source_urls": "https://www.95579.com/main/a/20240304/31896.shtml|https://money.finance.sina.com.cn/corp/view/vCB_AllBulletinDetail.php?id=9854528&stockid=002740",
        "caveat": "Do not fill a board code or first trading date from unsourced code-sequence guesses."
    },
    "002433": {
        "event_type": "POST_DELISTING_OTC_TRANSFER",
        "successor_code": "",
        "successor_name": "",
        "successor_shares_per_old_share": "",
        "conversion_date": "",
        "otc_or_successor_code": "400221",
        "otc_or_successor_name": "太安退（确权代码）",
        "cash_offer_price_cny": "",
        "cash_offer_scope": "",
        "board_start_date": "",
        "board_expected_by_date": "2024-09-06",
        "board_opening_quote_low_cny": "",
        "board_opening_quote_high_cny": "",
        "transfer_frequency": "",
        "evidence_status": "CONFIRMED_BOARD_CONFIRMATION_CODE; ACTUAL_START_DATE_UNVERIFIED",
        "recovery_amount_status": "OTC_SHARES; share confirmation code does not prove the first transfer date or cash proceeds",
        "source_grade": "B_BROKER_CUSTODIAN_NOTICE_AND_CNINFO",
        "source_titles": "太安堂 share confirmation notice; official termination decision",
        "source_urls": "https://www.cs.ecitic.com/newsite/tzgg/ywgg/202407/t20240716_1189773.html|https://static.cninfo.com.cn/finalpage/2024-06-06/1220272972.PDF",
        "caveat": "400221 is explicitly described as a confirmation code; the source gives a projected board-entry deadline, not a verified first transfer day."
    },
    "000982": {
        "event_type": "POST_DELISTING_OTC_TRANSFER",
        "successor_code": "",
        "successor_name": "",
        "successor_shares_per_old_share": "",
        "conversion_date": "",
        "otc_or_successor_code": "400236",
        "otc_or_successor_name": "中银5",
        "cash_offer_price_cny": "",
        "cash_offer_scope": "",
        "board_start_date": "2024-10-11",
        "board_expected_by_date": "",
        "board_opening_quote_low_cny": 0.17,
        "board_opening_quote_high_cny": 0.19,
        "transfer_frequency": "MONDAY_TO_FRIDAY_DAILY_CALL_AUCTION",
        "evidence_status": "CONFIRMED_OTC_CODE_START_DATE_AND_INITIAL_QUOTE_BAND",
        "recovery_amount_status": "OTC_SHARES; initial quote band is not realized sale proceeds",
        "source_grade": "A_ISSUER_TRANSFER_NOTICE_AND_BROKER_CONFIRMATION",
        "source_titles": "中银绒业 corrected stock transfer announcement; share confirmation notices",
        "source_urls": "https://pdf.dfcfw.com/pdf/H2_AN202410101640245695_1.pdf?1728576370000.pdf=|https://www.cjsc.com.cn/main/a/20240820/33172.shtml",
        "caveat": "The pilot HFQ series has eight negative prices for this issuer near delisting and is inadmissible for price-return calculation. Its later OTC listing does not validate that vendor series."
    },
    "002665": {
        "event_type": "POST_DELISTING_OTC_TRANSFER",
        "successor_code": "",
        "successor_name": "",
        "successor_shares_per_old_share": "",
        "conversion_date": "",
        "otc_or_successor_code": "400247",
        "otc_or_successor_name": "",
        "cash_offer_price_cny": "",
        "cash_offer_scope": "",
        "board_start_date": "",
        "board_expected_by_date": "2024-11-06",
        "board_opening_quote_low_cny": "",
        "board_opening_quote_high_cny": "",
        "transfer_frequency": "",
        "evidence_status": "CONFIRMED_BOARD_CODE; START_DATE_ONLY_EXPECTED",
        "recovery_amount_status": "OTC_SHARES; actual first transfer date/transactions not confirmed",
        "source_grade": "B_BROKER_CUSTODIAN_NOTICE",
        "source_titles": "ST航高 share confirmation notice",
        "source_urls": "https://www.cs.ecitic.com/newsite/tzgg/ywgg/202409/t20240910_1191305.html",
        "caveat": "The cited source says expected board entry by 2024-11-06; it does not establish the actual first trading date."
    },
    "000413": {
        "event_type": "POST_DELISTING_OTC_TRANSFER",
        "successor_code": "",
        "successor_name": "",
        "successor_shares_per_old_share": "",
        "conversion_date": "",
        "otc_or_successor_code": "400254",
        "otc_or_successor_name": "",
        "cash_offer_price_cny": "",
        "cash_offer_scope": "",
        "board_start_date": "",
        "board_expected_by_date": "2024-12-13",
        "board_opening_quote_low_cny": "",
        "board_opening_quote_high_cny": "",
        "transfer_frequency": "",
        "evidence_status": "CONFIRMED_BOARD_CODE; START_DATE_ONLY_EXPECTED",
        "recovery_amount_status": "OTC_SHARES; actual board start and later trades still need to be linked",
        "source_grade": "B_BROKER_CUSTODIAN_NOTICE",
        "source_titles": "东旭光电 share confirmation notices",
        "source_urls": "https://www.cjsc.com.cn/main/a/20241022/33507.shtml|https://www.citics.com/newsite/tzgg/ywgg/202410/t20241029_1192331.html",
        "caveat": "The cited broker notices give an expected board-entry date, not a verified first transfer date."
    },
    "000622": {
        "event_type": "POST_DELISTING_OTC_TRANSFER",
        "successor_code": "",
        "successor_name": "",
        "successor_shares_per_old_share": "",
        "conversion_date": "",
        "otc_or_successor_code": "400277",
        "otc_or_successor_name": "",
        "cash_offer_price_cny": "",
        "cash_offer_scope": "",
        "board_start_date": "",
        "board_expected_by_date": "2025-09-17",
        "board_opening_quote_low_cny": "",
        "board_opening_quote_high_cny": "",
        "transfer_frequency": "",
        "evidence_status": "CONFIRMED_BOARD_CODE; START_DATE_ONLY_EXPECTED",
        "recovery_amount_status": "OTC_SHARES; actual first transfer date and realized sale prices need further verification",
        "source_grade": "B_BROKER_CUSTODIAN_NOTICE_AND_ISSUER",
        "source_titles": "恒立退 delisting announcement; share confirmation notice",
        "source_urls": "https://www.95579.com/main/a/20250725/35939.shtml|https://money.finance.sina.com.cn/corp/view/vCB_AllBulletinDetail.php?id=11242157&stockid=000622",
        "caveat": "400277 is a confirmation code; 2025-09-17 is a projected board-entry deadline, not a confirmed first trading day."
    },
    "000638": {
        "event_type": "POST_DELISTING_OTC_TRANSFER",
        "successor_code": "",
        "successor_name": "",
        "successor_shares_per_old_share": "",
        "conversion_date": "",
        "otc_or_successor_code": "400293",
        "otc_or_successor_name": "万方3",
        "cash_offer_price_cny": "",
        "cash_offer_scope": "",
        "board_start_date": "2026-07-31",
        "board_expected_by_date": "",
        "board_opening_quote_low_cny": 0.85,
        "board_opening_quote_high_cny": 0.93,
        "transfer_frequency": "CALL_AUCTION",
        "evidence_status": "CONFIRMED_OTC_CODE_START_DATE_AND_INITIAL_QUOTE_BAND",
        "recovery_amount_status": "OTC_SHARES; opening quote band is not actual execution or cash recovery",
        "source_grade": "A_ISSUER_TRANSFER_NOTICE",
        "source_titles": "万方3 stock transfer announcement",
        "source_urls": "https://vip.stock.finance.sina.com.cn/corp/view/vCB_AllBulletinDetail.php?id=12466921&stockid=000638",
        "caveat": "The 0.85-0.93 yuan range is an initial quote band on the OTC board; only shares already eligible/confirmed and actual trades can be used in recovery calculations."
    },
    "002717": {
        "event_type": "TRADE_BASED_DELISTING_POST_EXIT_TRANSFER_PENDING",
        "successor_code": "",
        "successor_name": "",
        "successor_shares_per_old_share": "",
        "conversion_date": "",
        "otc_or_successor_code": "",
        "otc_or_successor_name": "",
        "cash_offer_price_cny": "",
        "cash_offer_scope": "",
        "board_start_date": "",
        "board_expected_by_date": "",
        "board_opening_quote_low_cny": "",
        "board_opening_quote_high_cny": "",
        "transfer_frequency": "",
        "evidence_status": "DELISTING_CONFIRMED_POST_DELIST_BOARD_NOT_YET_VERIFIED_AS_OF_2026_12_21",
        "recovery_amount_status": "PENDING_POST_DELIST_SHARE_CONFIRMATION_AND_TRANSFER; no assumed cash recovery",
        "source_grade": "A_ISSUER_TERMINATION_NOTICE",
        "source_titles": "*ST岭南 termination decision notice",
        "source_urls": "https://money.finance.sina.com.cn/corp/view/vCB_AllBulletinDetail.php?id=12730071&stockid=002717",
        "caveat": "As-of date is 2026-12-21. The source confirms termination decision and delisting process, not a subsequent board listing or realized recovery."
    },
}

FIELDNAMES = [
    "exchange", "security_code", "security_name", "listing_date", "official_exit_date",
    "vendor_last_price_date", "vendor_last_price_lag_days", "vendor_nonpositive_price_rows",
    "vendor_price_status", "event_type", "successor_code", "successor_name",
    "successor_shares_per_old_share", "old_shares_per_successor_share", "conversion_date",
    "relisting_date", "otc_or_successor_code", "otc_or_successor_name",
    "cash_offer_price_cny", "cash_settlement_date", "tendered_shares_second_stage",
    "cash_offer_scope", "board_start_date", "board_expected_by_date",
    "board_opening_quote_low_cny", "board_opening_quote_high_cny", "transfer_frequency",
    "evidence_status", "recovery_amount_status", "source_grade", "source_titles",
    "source_urls", "caveat"
]


def sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def main():
    if not PILOT.is_file():
        raise SystemExit(f"Missing pilot file: {PILOT}")
    with PILOT.open("r", encoding="utf-8-sig", newline="") as f:
        pilot_rows = list(csv.DictReader(f))

    output = []
    unknown_codes = []
    for row in pilot_rows:
        code = row["security_code"]
        event = EVENTS.get(code, {})
        if not event:
            unknown_codes.append(code)
        enriched = {
            "exchange": row.get("exchange", ""),
            "security_code": code,
            "security_name": row.get("security_name", ""),
            "listing_date": row.get("listing_date", ""),
            "official_exit_date": row.get("official_exit_date", ""),
            "vendor_last_price_date": row.get("last_price_date_on_or_before_exit") or row.get("price_last_date", ""),
            "vendor_last_price_lag_days": row.get("calendar_days_from_last_price_to_exit", ""),
            "vendor_nonpositive_price_rows": row.get("nonpositive_price_rows", ""),
            "vendor_price_status": row.get("status", ""),
        }
        for field in FIELDNAMES[9:]:
            enriched[field] = event.get(field, "")
        output.append(enriched)

    BASE.mkdir(parents=True, exist_ok=True)
    OUT_CSV.parent.mkdir(parents=True, exist_ok=True)
    with OUT_CSV.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDNAMES)
        writer.writeheader()
        writer.writerows(output)

    counts = {}
    for row in output:
        key = row["event_type"] or "UNCLASSIFIED"
        counts[key] = counts.get(key, 0) + 1

    audit = {
        "schema_version": "1.0.0",
        "status": "SOURCE_AUDITED_EVENT_LEDGER_WITH_UNVERIFIED_FIELDS_PRESERVED",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "as_of_date": "2026-12-21",
        "input_pilot_csv": str(PILOT.relative_to(ROOT)),
        "input_pilot_csv_sha256": sha(PILOT),
        "sample_rows": len(output),
        "event_types": counts,
        "records_with_primary_source_urls": sum(bool(x["source_urls"]) for x in output),
        "unclassified_codes": unknown_codes,
        "known_share_exchange_events": [
            code for code, event in EVENTS.items()
            if event.get("event_type") == "ABSORPTION_MERGER_SHARE_EXCHANGE"
            or event.get("event_type") == "PUBLIC_FLOAT_SHARE_EXCHANGE"
        ],
        "known_conditional_cash_tenders": [
            code for code, event in EVENTS.items()
            if event.get("event_type") == "CONDITIONAL_REMAINING_SHARE_CASH_TENDER"
        ],
        "known_otc_codes": [
            {"security_code": code, "otc_code": event.get("otc_or_successor_code")}
            for code, event in EVENTS.items() if event.get("otc_or_successor_code")
        ],
        "important_controls": [
            "OTC initial quote ranges are not realized execution prices and are not cash recovery values.",
            "A board confirmation code or expected entry date is not the same as a verified first trading date.",
            "Share-conversion ratios apply only to the classes and record-date holders specified in the source notice.",
            "Conditional cash-tender prices apply only to shares validly tendered and settled; they are not blanket redemption prices.",
            "Vendor last-price date is not automatically the official last trading date.",
            "No missing successor, board code, actual price or cash recovery is imputed.",
            "No row in this event ledger is automatically admitted to the main return panel; complete daily total-return and corporate-action linkage is still required.",
        ],
        "output_file": str(OUT_CSV.relative_to(ROOT)),
        "output_sha256": sha(OUT_CSV),
    }
    OUT_JSON.write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(audit, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
