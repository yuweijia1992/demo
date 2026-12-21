#!/usr/bin/env python3
"""Reconstruct the post-conversion wealth path for documented successor shares.

Only share-exchange events with a documented successor code and conversion ratio
are included. This script deliberately starts at the first observed successor
price on/after the conversion date. It does NOT infer the missing old-share
last-trading price, the suspension-period price bridge, dissenting-shareholder
cash options, or a full pre- to post-delisting lifetime return.
"""
from __future__ import annotations

import csv
import hashlib
import json
import math
import re
import time
from datetime import date, datetime, timezone
from pathlib import Path

import akshare as ak
import pandas as pd
import requests

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "data/valuation-return-study"
EVENT_LEDGER = BASE / "delisted-price-pilot" / "delisted-event-ledger.csv"
OUT_DIR = BASE / "delisted-price-pilot" / "successor-share-returns"
RAW_DIR = OUT_DIR / "raw"
OUT_CSV = OUT_DIR / "successor-share-post-conversion-returns.csv"
OUT_JSON = OUT_DIR / "successor-share-post-conversion-audit.json"
END_DATE = date(2026, 12, 21)

# Independently observed corporate-action/suspension events that materially
# affect interpretation of two unusual successor-series price intervals.
KNOWN_SUCCESSOR_EVENTS = {
    "000931": {
        "event_type": "RIGHTS_ISSUE",
        "event_date": "1999-08-12",
        "record_date": "1999-08-11",
        "terms": "10 rights shares for every 10 existing shares at CNY 5.78 per rights share; subscription period 1999-08-16 to 1999-08-18; new shares listed 1999-09-13.",
        "return_treatment": "The HFQ close falls about 30.71% from 1999-08-11 to the 1999-08-12 ex-rights date. Rights entitlement and subscription cash are not separately reconstructed; do not interpret this price-only change as a clean realized shareholder loss.",
        "source_urls": [
            "https://static.cninfo.com.cn/finalpage/2015-05-08/1200979575.PDF",
            "https://static.cninfo.com.cn/finalpage/2007-11-29/35626626.PDF",
            "https://vip.stock.finance.sina.com.cn/corp/go.php?vISSUE_ShareBonus/stockid/000931.phtml"
        ],
        "source_grade": "A_CNINFO_ISSUER_REPORTS_AND_B_PROVIDER_EX_RIGHTS_DATE",
        "source_scope": "The 1:1 old-Qiongminyuan social-public-share exchange is confirmed by the issuer report; the later 1:1 rights issue is limited to holders on the 1999-08-11 record date and requires valid subscription at CNY 5.78/share; the ex-right date is cross-checked using the corporate-action schedule.",
    },
    "000792": {
        "event_type": "RESTRUCTURING_SHARE_ISSUANCE_AND_SUSPENSION",
        "restructuring_date": "2020-03-31",
        "capital_reserve_shares_per_10_old_shares": 9.5,
        "new_shares_issued": 2646786071,
        "pre_restructuring_total_shares": 2786090601,
        "post_restructuring_total_shares": 5432876672,
        "restructuring_shares_distributed_to_existing_shareholders": 0,
        "stock_price_ex_right_adjustment": False,
        "pro_rata_2017_shareholder_event": "2017-06-19: every 10 existing shares received 5 additional shares and CNY 0.20 cash dividend; record date 2017-06-16.",
        "restructuring_share_use": "All newly created shares were allocated to creditors for debt settlement and/or disposed of by the administrator; they were not distributed to existing shareholders as a conventional bonus issue.",
        "last_trading_date": "2020-04-29",
        "suspension_start_date": "2020-05-22",
        "resumption_date": "2021-08-10",
        "return_treatment": "The 2020-03-31 capital-reserve increase created 2,646,786,071 shares (9.5 per 10 existing shares), but none were distributed to existing shareholders; they were used for debt settlement/administrator disposal. The issuer stated that this restructuring issue would not be ex-right adjusted, so it did not add shares to the existing holder's quantity. The old holder's return still requires checking the HFQ factor against the 2017 pro-rata 10-for-5 stock distribution and CNY 0.20 per 10-share cash dividend. A 468-calendar-day no-trading interval also spans the last pre-suspension observation and first post-resumption observation. The approximately +200.83% HFQ change is a resumption-gap mark-to-market change, not a continuously tradable one-day return.",
        "source_urls": [
            "https://static.cninfo.com.cn/finalpage/2020-03-25/1207399015.PDF",
            "https://static.cninfo.com.cn/finalpage/2020-03-25/1207399016.PDF",
            "https://static.cninfo.com.cn/finalpage/2020-01-14/1207246209.PDF",
            "https://static.cninfo.com.cn/finalpage/2017-06-13/1203610904.PDF",
            "https://disc.static.szse.cn/download/disc/disk02/finalpage/2020-05-21/8fba7650-41c1-477d-8eda-7e92be248039.PDF",
            "https://static.cninfo.com.cn/finalpage/2021-08-10/1210709225.PDF",
            "https://www.nbd.com.cn/articles/2021-08-02/1862003.html"
        ],
        "source_grade": "A_CNINFO_SZSE_RESTRUCTURING_AND_SUSPENSION_NOTICES_WITH_LAST_TRADE_DATE_CROSS_CHECK",
    },
}

_original_session_request = requests.sessions.Session.request
def _request_with_timeout(self, method, url, **kwargs):
    timeout = kwargs.get("timeout")
    if timeout is None:
        kwargs["timeout"] = 20
    elif isinstance(timeout, (int, float)) and timeout > 20:
        kwargs["timeout"] = 20
    elif isinstance(timeout, tuple):
        kwargs["timeout"] = tuple(min(20, x) for x in timeout)
    return _original_session_request(self, method, url, **kwargs)
requests.sessions.Session.request = _request_with_timeout


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def to_ak_date(value: str) -> str:
    return value.replace("-", "")


def normalize_history(frame: pd.DataFrame) -> pd.DataFrame:
    if frame is None or frame.empty:
        raise RuntimeError("empty successor history")
    date_col = next((x for x in ("日期", "date", "trade_date") if x in frame.columns), None)
    close_col = next((x for x in ("收盘", "close", "收盘价") if x in frame.columns), None)
    if not date_col or not close_col:
        raise RuntimeError("unexpected columns: " + ",".join(str(x) for x in frame.columns))
    result = frame[[date_col, close_col]].copy()
    result.columns = ["date", "close"]
    result["date"] = pd.to_datetime(result["date"], errors="coerce").dt.strftime("%Y-%m-%d")
    result["close"] = pd.to_numeric(result["close"], errors="coerce")
    result = result.dropna(subset=["date", "close"]).sort_values("date").drop_duplicates("date")
    if result.empty:
        raise RuntimeError("no valid successor price observations")
    return result


def fetch_successor_history(code: str, start_date: str, end_date: str):
    prefix = "sh" if code.startswith(("6", "9")) else "sz"
    symbol = prefix + code
    errors = []
    providers = (
        ("Tencent via AKShare stock_zh_a_hist_tx (hfq)", lambda: ak.stock_zh_a_hist_tx(
            symbol=symbol, start_date=to_ak_date(start_date),
            end_date=to_ak_date(end_date), adjust="hfq"
        )),
        ("Eastmoney via AKShare stock_zh_a_hist_em (hfq fallback)", lambda: ak.stock_zh_a_hist_em(
            symbol=code, period="daily", start_date=to_ak_date(start_date),
            end_date=to_ak_date(end_date), adjust="hfq"
        )),
    )
    for label, getter in providers:
        try:
            frame = normalize_history(getter())
            return frame, label
        except Exception as exc:
            errors.append(label + ": " + repr(exc)[:600])
    raise RuntimeError("all successor history providers failed: " + " | ".join(errors))


def read_previous_cache():
    if not OUT_JSON.is_file():
        return {}
    try:
        audit = json.loads(OUT_JSON.read_text(encoding="utf-8"))
        return {row["successor_code"]: row for row in audit.get("price_files", [])}
    except Exception:
        return {}


def main():
    if not EVENT_LEDGER.is_file():
        raise SystemExit("Missing source-audited delisted event ledger.")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    RAW_DIR.mkdir(parents=True, exist_ok=True)

    with EVENT_LEDGER.open("r", encoding="utf-8-sig", newline="") as handle:
        ledger = list(csv.DictReader(handle))

    candidates = []
    for row in ledger:
        ratio = row.get("successor_shares_per_old_share", "")
        successor = row.get("successor_code", "")
        conversion = row.get("conversion_date", "")
        try:
            ratio_value = float(ratio)
        except (TypeError, ValueError):
            continue
        if successor and re.fullmatch(r"\d{6}", successor) and conversion and ratio_value > 0:
            candidates.append((row, ratio_value))

    previous = read_previous_cache()
    price_files = []
    outcomes = []
    failures = []

    for index, (event, ratio) in enumerate(candidates, 1):
        old_code = event["security_code"]
        successor_code = event["successor_code"]
        conversion_date = event["conversion_date"]
        raw_path = RAW_DIR / (successor_code + ".csv")
        source = ""
        frame = None
        cache_meta = previous.get(successor_code, {})
        try:
            if raw_path.is_file() and cache_meta.get("sha256") == sha(raw_path):
                cached = normalize_history(pd.read_csv(raw_path, dtype={"date": str}))
                last_cached = date.fromisoformat(cached["date"].iloc[-1])
                if last_cached >= END_DATE:
                    frame = cached
                    source = cache_meta.get("source", "verified prior HFQ cache")
            if frame is None:
                frame, source = fetch_successor_history(
                    successor_code, conversion_date, END_DATE.isoformat()
                )
                frame.to_csv(raw_path, index=False, encoding="utf-8-sig")

            dates = pd.to_datetime(frame["date"], errors="coerce").dt.date
            valid = frame.loc[dates >= date.fromisoformat(conversion_date)].copy()
            if valid.empty:
                raise RuntimeError("no successor observations on or after conversion date")
            valid_dates = pd.to_datetime(valid["date"]).dt.date
            positive_mask = valid["close"] > 0
            nonpositive_rows = int((~positive_mask).sum())
            special_event = KNOWN_SUCCESSOR_EVENTS.get(successor_code, {})
            start_row = valid.loc[positive_mask].iloc[0] if positive_mask.any() else None
            end_row = valid.loc[positive_mask].iloc[-1] if positive_mask.any() else None
            if start_row is None or end_row is None:
                quality_status = "INVALID_NO_POSITIVE_SUCCESSOR_PRICE"
                start_date_observed = ""
                end_date_observed = ""
                start_close = None
                end_close = None
                cumulative = None
                annualized = None
                years = None
                start_value = None
                end_value = None
            else:
                start_date_observed = start_row["date"]
                end_date_observed = end_row["date"]
                start_close = float(start_row["close"])
                end_close = float(end_row["close"])
                years = (date.fromisoformat(end_date_observed) - date.fromisoformat(start_date_observed)).days / 365.25
                if years > 0 and start_close > 0 and end_close > 0:
                    cumulative = end_close / start_close - 1
                    annualized = (end_close / start_close) ** (1 / years) - 1
                else:
                    cumulative = 0.0 if years == 0 else None
                    annualized = 0.0 if years == 0 else None
                start_value = ratio * start_close
                end_value = ratio * end_close
                quality_status = "VALID_SUCCESSOR_HFQ_PROXY" if nonpositive_rows == 0 else "NONPOSITIVE_ROWS_PRESENT_RETURN_WINDOW_FILTERED"
                if special_event.get("event_type") == "RIGHTS_ISSUE":
                    quality_status = "CORPORATE_ACTION_RIGHTS_ISSUE_REQUIRES_CASH_FLOW_RECONCILIATION"
                elif special_event.get("event_type") == "RESTRUCTURING_SHARE_ISSUANCE_AND_SUSPENSION":
                    quality_status = "RESTRUCTURING_AND_SUSPENSION_GAP_REQUIRES_PRICE_AND_CORPORATE_ACTION_RECONCILIATION"

            old_vendor_last = event.get("vendor_last_price_date", "")
            try:
                pre_conversion_gap = (
                    (date.fromisoformat(conversion_date) - date.fromisoformat(old_vendor_last)).days
                    if old_vendor_last else None
                )
            except ValueError:
                pre_conversion_gap = None

            outcomes.append({
                "old_security_code": old_code,
                "old_security_name": event.get("security_name", ""),
                "old_official_exit_date": event.get("official_exit_date", ""),
                "old_vendor_last_price_date": old_vendor_last,
                "calendar_days_from_vendor_last_price_to_conversion": pre_conversion_gap,
                "successor_code": successor_code,
                "successor_name": event.get("successor_name", ""),
                "successor_shares_per_old_share": ratio,
                "conversion_date": conversion_date,
                "first_successor_price_date_on_or_after_conversion": start_date_observed,
                "last_successor_price_date": end_date_observed,
                "calendar_days_to_first_successor_price": (
                    (date.fromisoformat(start_date_observed) - date.fromisoformat(conversion_date)).days
                    if start_date_observed else None
                ),
                "successor_hfq_close_at_first_observation": start_close,
                "successor_hfq_close_latest": end_close,
                "post_conversion_cumulative_wealth_growth_proxy": cumulative,
                "post_conversion_annualized_wealth_growth_proxy": annualized,
                "post_conversion_years": years,
                "successor_hfq_index_points_per_one_old_share_at_first_observation": start_value,
                "successor_hfq_index_points_per_one_old_share_latest": end_value,
                "value_proxy_treatment": "documented conversion ratio multiplied by successor HFQ adjusted-close index points; these are not actual CNY market values or cash recoveries. Later stock dividends, rights issues, non-pro-rata restructurings, cancellations and cash distributions are not individually bridged unless explicitly noted",
                "successor_nonpositive_hfq_rows": nonpositive_rows,
                "quality_status": quality_status,
                "known_successor_event_type": special_event.get("event_type", ""),
                "known_successor_event_date": special_event.get("event_date") or special_event.get("restructuring_date") or special_event.get("suspension_start_date", ""),
                "known_successor_event_details": special_event.get("terms") or special_event.get("return_treatment", ""),
                "known_successor_event_source_urls": "|".join(special_event.get("source_urls", [])),
                "known_successor_event_source_grade": special_event.get("source_grade", ""),
                "known_successor_event_restructuring_date": special_event.get("restructuring_date", ""),
                "known_successor_event_capital_reserve_shares_per_10_old_shares": special_event.get("capital_reserve_shares_per_10_old_shares"),
                "known_successor_event_new_shares_issued": special_event.get("new_shares_issued"),
                "known_successor_event_pre_restructuring_total_shares": special_event.get("pre_restructuring_total_shares"),
                "known_successor_event_post_restructuring_total_shares": special_event.get("post_restructuring_total_shares"),
                "known_successor_event_restructuring_shares_distributed_to_existing_shareholders": special_event.get("restructuring_shares_distributed_to_existing_shareholders"),
                "known_successor_event_stock_price_ex_right_adjustment": special_event.get("stock_price_ex_right_adjustment"),
                "known_successor_event_pro_rata_2017_shareholder_event": special_event.get("pro_rata_2017_shareholder_event", ""),
                "source": source,
                "raw_file": str(raw_path.relative_to(ROOT)),
                "raw_sha256": sha(raw_path),
                "full_old_to_successor_lifetime_return_reconstructed": False,
                "cash_option_or_tender_excluded": True,
                "notes": (
                    "Post-conversion successor segment only. Original-share last-trade price/date, pre-conversion suspension gap, shareholder-specific cash options and official total-return index are not included. "
                    + special_event.get("return_treatment", "")
                )
            })

            observation_dates = pd.to_datetime(frame["date"], errors="coerce")
            interval_days = observation_dates.diff().dt.days
            interval_returns = frame["close"].pct_change()
            valid_interval = interval_returns.notna() & interval_days.notna()
            short_gap_returns = interval_returns[valid_interval & (interval_days <= 4)]
            if valid_interval.any():
                max_interval_index = interval_returns[valid_interval].abs().idxmax()
                max_abs_interval_return = float(abs(interval_returns.loc[max_interval_index]))
                max_abs_interval_days = int(interval_days.loc[max_interval_index])
            else:
                max_abs_interval_return, max_abs_interval_days = None, None
            price_files.append({
                "successor_code": successor_code,
                "successor_name": event.get("successor_name", ""),
                "rows": int(len(frame)),
                "first_date": frame["date"].iloc[0],
                "last_date": frame["date"].iloc[-1],
                "min_close": float(frame["close"].min()),
                "max_close": float(frame["close"].max()),
                "nonpositive_rows": int((frame["close"] <= 0).sum()),
                "max_abs_return_between_observations": max_abs_interval_return,
                "calendar_days_for_max_abs_return": max_abs_interval_days,
                "max_abs_return_gap_le_4_calendar_days": (
                    float(short_gap_returns.abs().max()) if len(short_gap_returns) else None
                ),
                "return_gt_30pct_gap_le_4_calendar_days_count": int(
                    (short_gap_returns.abs() > 0.30).sum()
                ),
                "known_special_event_type": special_event.get("event_type", ""),
                "known_special_event_date": special_event.get("event_date") or special_event.get("restructuring_date") or special_event.get("suspension_start_date", ""),
                "known_special_event_details": special_event.get("terms") or special_event.get("return_treatment", ""),
                "known_special_event_source_urls": special_event.get("source_urls", []),
                "known_special_event_source_grade": special_event.get("source_grade", ""),
                "known_special_event_restructuring_date": special_event.get("restructuring_date", ""),
                "known_special_event_capital_reserve_shares_per_10_old_shares": special_event.get("capital_reserve_shares_per_10_old_shares"),
                "known_special_event_new_shares_issued": special_event.get("new_shares_issued"),
                "known_special_event_pre_restructuring_total_shares": special_event.get("pre_restructuring_total_shares"),
                "known_special_event_post_restructuring_total_shares": special_event.get("post_restructuring_total_shares"),
                "known_special_event_restructuring_shares_distributed_to_existing_shareholders": special_event.get("restructuring_shares_distributed_to_existing_shareholders"),
                "known_special_event_stock_price_ex_right_adjustment": special_event.get("stock_price_ex_right_adjustment"),
                "known_special_event_pro_rata_2017_shareholder_event": special_event.get("pro_rata_2017_shareholder_event", ""),
                "file": str(raw_path.relative_to(ROOT)),
                "sha256": sha(raw_path),
                "source": source,
            })
        except Exception as exc:
            failures.append({
                "old_security_code": old_code,
                "successor_code": successor_code,
                "conversion_date": conversion_date,
                "error": repr(exc)[:1000],
            })
        if index % 2 == 0:
            time.sleep(2)

    out_fields = list(outcomes[0].keys()) if outcomes else []
    with OUT_CSV.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=out_fields)
        writer.writeheader()
        writer.writerows(outcomes)

    audit = {
        "schema_version": "1.0.0",
        "status": "POST_CONVERSION_SUCCESSOR_HFQ_WEALTH_GROWTH_PROXY",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "data_cutoff_date": END_DATE.isoformat(),
        "source_event_ledger": str(EVENT_LEDGER.relative_to(ROOT)),
        "source_event_ledger_sha256": sha(EVENT_LEDGER),
        "documented_share_conversion_events": len(candidates),
        "successor_price_series_success": len(price_files),
        "successor_price_series_failures": failures,
        "cash_tenders_and_dissenting_shareholder_cash_options_excluded": True,
        "pre_conversion_price_bridge_reconstructed": False,
        "full_old_security_lifetime_returns_reconstructed": False,
        "return_method": "HFQ adjusted-close ratio from first observed successor trading price on/after conversion through latest available observation; wealth-growth proxy only, not an official exchange total-return index.",
        "results": outcomes,
        "price_files": price_files,
        "known_special_events": KNOWN_SUCCESSOR_EVENTS,
        "critical_limitations": [
            "The 000931 successor series crosses a 1-for-1 rights issue ex-date in August 1999; rights entitlement and subscription cash are not separately modeled, so its HFQ price-only return is not a clean shareholder total return.",
            "The 000792 successor series includes a 2020 restructuring capital-reserve increase of 9.5 shares per 10 existing shares, but new shares went to creditors/administrator rather than existing holders and the issuer said no ex-right adjustment should be made; verify the HFQ adjustment against this event and the 2017 pro-rata 10-for-5 plus cash dividend.",
            "The 000792 successor series also includes a 468-calendar-day suspension/relisting gap from 2020-04-29 to 2021-08-10; the large cross-observation change is not a one-day continuously tradable return.",
            "Only five documented share-exchange cases are included; the sample is not the full delisted universe.",
            "The return series starts at the first observed successor price on/after the legal conversion date and excludes the old share's final tradable price to conversion-price bridge.",
            "Vendor last-price date is not automatically the official last trading date; stale or incomplete old-security prices are not bridged.",
            "Share ratios apply to the shareholder classes and record-date registers described in the source announcements.",
            "Cash-option or cash-tender proceeds are excluded unless the individual holder's valid exercise and settlement are documented.",
            "HFQ adjusted close is a wealth-growth proxy and has not been reconciled to official total-return indices or all corporate-action cash flows.",
            "No successor return is inserted into the main 44-company forward-return panel.",
        ],
        "output_csv": str(OUT_CSV.relative_to(ROOT)),
        "output_csv_sha256": sha(OUT_CSV),
    }
    OUT_JSON.write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({
        "status": audit["status"],
        "conversion_events": len(candidates),
        "price_success": len(price_files),
        "failures": len(failures),
        "output_csv_sha256": audit["output_csv_sha256"],
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
