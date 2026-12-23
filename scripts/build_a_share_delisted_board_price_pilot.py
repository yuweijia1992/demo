#!/usr/bin/env python3
"""Audit raw daily-price coverage for verified 400xxx delisted-board securities.

Prices are unadjusted Eastmoney daily K-lines. This is a price-coverage audit
only: it does not estimate lifetime shareholder return, dividends, cash recovery,
individual sale proceeds, or corporate-action-adjusted wealth.
"""
from __future__ import annotations

import csv
import hashlib
import json
import re
import time
from datetime import date, datetime, timezone
from html.parser import HTMLParser
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "data/valuation-return-study"
LEDGER = BASE / "delisted-price-pilot" / "delisted-event-ledger.csv"
OUT_DIR = BASE / "delisted-board-price-pilot"
RAW_DIR = OUT_DIR / "raw"
AUDIT_JSON = OUT_DIR / "delisted-board-price-coverage-audit.json"
COVERAGE_CSV = OUT_DIR / "delisted-board-price-coverage.csv"
API_URL = "https://push2his.eastmoney.com/api/qt/stock/kline/get"
SECID_MARKETS = ("0", "90", "1", "47", "2")
MAX_CACHE_AGE_DAYS = 7
TIMEOUT_SECONDS = 15
PUBLIC_UT = "7eea3edcaed734bea9cbfc24409ed989"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def parse_klines(payload):
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, dict):
        return None
    lines = data.get("klines")
    if not isinstance(lines, list) or not lines:
        return None
    output = []
    for line in lines:
        parts = str(line).split(",")
        if len(parts) < 11:
            continue
        try:
            trade_date = date.fromisoformat(parts[0][:10])
            numbers = [float(x) if x not in ("", "-", "None") else None for x in parts[1:11]]
        except (TypeError, ValueError):
            continue
        output.append({
            "date": trade_date.isoformat(),
            "open": numbers[0],
            "close": numbers[1],
            "high": numbers[2],
            "low": numbers[3],
            "volume_provider_native": numbers[4],
            "amount_cny": numbers[5],
            "amplitude_pct": numbers[6],
            "change_pct": numbers[7],
            "change_cny": numbers[8],
            "turnover_pct": numbers[9],
        })
    return output or None


class HtmlTableRows(HTMLParser):
    """Extract simple table rows without assuming the page has a JS runtime."""
    def __init__(self):
        super().__init__()
        self.rows = []
        self._in_row = False
        self._in_cell = False
        self._cell = ""
        self._row = []

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag == "tr":
            self._in_row = True
            self._row = []
        elif self._in_row and tag in ("td", "th"):
            self._in_cell = True
            self._cell = ""

    def handle_data(self, data):
        if self._in_row and self._in_cell:
            self._cell += data

    def handle_endtag(self, tag):
        tag = tag.lower()
        if self._in_row and tag in ("td", "th") and self._in_cell:
            self._row.append(" ".join(self._cell.split()))
            self._in_cell = False
            self._cell = ""
        elif tag == "tr" and self._in_row:
            if self._row:
                self.rows.append(self._row)
            self._row = []
            self._in_row = False


def _number(value):
    value = str(value or "").strip().replace(",", "").replace("%", "")
    if value in ("", "-", "--", "—", "暂无", "None", "nan"):
        return None
    try:
        return float(value)
    except ValueError:
        return None


def parse_f10_trade_statistics(html):
    """Parse only actual dated daily rows in the Eastmoney F10 daily-statistics table."""
    parser = HtmlTableRows()
    parser.feed(html)
    rows = parser.rows
    header_index = None
    for i, row in enumerate(rows):
        cells = " ".join(row)
        if "日期" in cells and "收盘价" in cells and "成交量" in cells:
            header_index = i
            break
    if header_index is None:
        return None
    output = []
    for row in rows[header_index + 1:]:
        if len(row) < 10 or not re.fullmatch(r"\\d{4}-\\d{2}-\\d{2}", row[0].strip()):
            continue
        volume_10k_shares = _number(row[5])
        amount_10k_cny = _number(row[6])
        output.append({
            "date": row[0].strip(),
            "open": _number(row[7]),
            "close": _number(row[1]),
            "high": _number(row[8]),
            "low": _number(row[9]),
            "volume_provider_native": volume_10k_shares,
            "volume_unit": "10k_shares",
            "volume_10k_shares": volume_10k_shares,
            "volume_shares": volume_10k_shares * 10000 if volume_10k_shares is not None else None,
            "amount_cny": amount_10k_cny * 10000 if amount_10k_cny is not None else None,
            "amount_10k_cny": amount_10k_cny,
            "amplitude_pct": None,
            "change_pct": _number(row[4]),
            "change_cny": _number(row[3]),
            "turnover_pct": None,
        })
    output.sort(key=lambda x: x["date"])
    return output or None


def fetch_f10_statistics_page(code: str):
    url = f"https://xinsanban.eastmoney.com/F10/MarketQuotation/F10TradeStatistics/{code}.html"
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0 Safari/537.36",
        "Referer": f"https://xinsanban.eastmoney.com/QuoteCenter/{code}.html",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    }
    response = requests.get(url, headers=headers, timeout=TIMEOUT_SECONDS)
    response.raise_for_status()
    rows = parse_f10_trade_statistics(response.text)
    if rows:
        return rows, url, None
    raise RuntimeError("F10TradeStatistics page returned no parseable dated daily rows")


def fetch_board_history(code: str, start_date: str, end_date: str):
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0 Safari/537.36",
        "Referer": "https://xinsanban.eastmoney.com/",
        "Accept": "application/json, text/plain, */*",
    }
    errors = []
    for market in SECID_MARKETS:
        secid = f"{market}.{code}"
        params = {
            "secid": secid,
            "ut": PUBLIC_UT,
            "fields1": "f1,f2,f3,f4,f5,f6",
            "fields2": "f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61",
            "klt": "101",
            "fqt": "0",
            "beg": start_date.replace("-", ""),
            "end": end_date.replace("-", ""),
            "lmt": "1000000",
            "smplmt": "460",
        }
        try:
            response = requests.get(API_URL, params=params, headers=headers, timeout=TIMEOUT_SECONDS)
            response.raise_for_status()
            rows = parse_klines(response.json())
            if rows:
                return rows, secid, errors
            errors.append({"secid": secid, "error": "no daily k-lines in response"})
        except Exception as exc:
            errors.append({"secid": secid, "error": repr(exc)[:500]})
        time.sleep(0.25)

    # Fallback: Eastmoney's Xinsanban F10 daily-statistics page. This may only
    # expose a recent page window; the audit preserves exact first/last dates
    # instead of claiming the history starts on the original board-entry date.
    page_url = f"https://xinsanban.eastmoney.com/F10/MarketQuotation/F10TradeStatistics/{code}.html"
    try:
        page_rows, page_url, _ = fetch_f10_statistics_page(code)
        page_rows = [row for row in page_rows if start_date <= row["date"] <= end_date]
        if page_rows:
            errors.append({"fallback": "F10TradeStatistics HTML page used after push2his failures"})
            return page_rows, f"F10TradeStatistics:{code}", errors
    except Exception as exc:
        errors.append({"fallback": page_url, "error": repr(exc)[:500]})
    return None, "", errors


def load_recent_cache():
    if not AUDIT_JSON.is_file():
        return {}, None
    try:
        audit = json.loads(AUDIT_JSON.read_text(encoding="utf-8"))
        generated = datetime.fromisoformat(audit["generated_at_utc"].replace("Z", "+00:00"))
        age_days = (datetime.now(timezone.utc) - generated).total_seconds() / 86400
        if age_days < 0 or age_days > MAX_CACHE_AGE_DAYS:
            return {}, None
        return {str(x["otc_code"]): x for x in audit.get("series", [])}, audit.get("generated_at_utc")
    except Exception:
        return {}, None


def load_candidates():
    if not LEDGER.is_file():
        raise SystemExit(f"Missing source ledger: {LEDGER}")
    with LEDGER.open("r", encoding="utf-8-sig", newline="") as handle:
        ledger_rows = list(csv.DictReader(handle))
    candidates = {}
    for row in ledger_rows:
        otc = str(row.get("otc_or_successor_code") or "").strip()
        start = str(row.get("board_start_date") or "").strip()
        if len(otc) != 6 or not otc.isdigit() or not otc.startswith("4") or not start:
            continue
        try:
            date.fromisoformat(start)
        except ValueError:
            continue
        candidates[otc] = {
            "security_code": row.get("security_code", ""),
            "security_name": row.get("security_name", ""),
            "otc_code": otc,
            "otc_name": row.get("otc_or_successor_name", ""),
            "board_start_date": start,
            "event_type": row.get("event_type", ""),
            "evidence_status": row.get("evidence_status", ""),
            "source_grade": row.get("source_grade", ""),
        }
    return sorted(candidates.values(), key=lambda x: (x["board_start_date"], x["otc_code"]))


def load_cached_rows(code, board_start, metadata):
    if not metadata or metadata.get("board_start_date") != board_start:
        return None
    raw_file = metadata.get("raw_file", "")
    raw_path = ROOT / raw_file
    if not raw_file or not raw_path.is_file():
        return None
    if sha256_file(raw_path) != metadata.get("raw_sha256"):
        return None
    try:
        with raw_path.open("r", encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.DictReader(handle))
        if not rows or any(row.get("date", "") < board_start for row in rows):
            return None
        return rows
    except Exception:
        return None


def save_raw(code, rows):
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    path = RAW_DIR / f"{code}.csv"
    columns = [
        "date", "open", "close", "high", "low", "volume_provider_native",
        "volume_unit", "volume_10k_shares", "volume_shares",
        "amount_cny", "amount_10k_cny", "amplitude_pct", "change_pct",
        "change_cny", "turnover_pct",
    ]
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)
    return path


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    candidates = load_candidates()
    previous, previous_generated = load_recent_cache()
    today = date.today()
    end_date = today.isoformat()

    series = []
    failures = []
    reused = 0
    fetched = 0
    for candidate in candidates:
        code = candidate["otc_code"]
        board_start = candidate["board_start_date"]
        cached_rows = load_cached_rows(code, board_start, previous.get(code))
        source_secid = ""
        request_errors = []
        if cached_rows is not None:
            rows = cached_rows
            source_secid = previous[code].get("source_sec_id", "")
            reused += 1
        else:
            rows, source_secid, request_errors = fetch_board_history(code, board_start, end_date)
            fetched += 1

        if not rows:
            failures.append({
                **candidate,
                "status": "NO_HISTORY_RETURNED",
                "attempted_secids": [f"{m}.{code}" for m in SECID_MARKETS],
                "errors": request_errors,
            })
            time.sleep(0.3)
            continue

        rows = [x for x in rows if board_start <= x["date"] <= end_date]
        if not rows:
            failures.append({
                **candidate,
                "status": "NO_KLINE_ON_OR_AFTER_BOARD_START",
                "source_sec_id": source_secid,
                "errors": request_errors,
            })
            time.sleep(0.3)
            continue

        raw_path = save_raw(code, rows)
        closes = [float(x["close"]) for x in rows if x.get("close") not in (None, "")]
        nonpositive = sum(1 for x in closes if x <= 0)
        first_date = rows[0]["date"]
        last_date = rows[-1]["date"]
        first_gap = (date.fromisoformat(first_date) - date.fromisoformat(board_start)).days
        last_lag = (today - date.fromisoformat(last_date)).days
        source_label = (
            "Eastmoney F10TradeStatistics HTML daily table; page-window only"
            if str(source_secid).startswith("F10TradeStatistics:")
            else "Eastmoney push2his daily K-line; fqt=0 unadjusted"
        )
        status = "RAW_BOARD_HISTORY_FROM_ENTRY"
        if nonpositive:
            status = "INVALID_NONPOSITIVE_RAW_PRICE"
        elif first_gap > 10:
            status = "RAW_RECENT_WINDOW_ONLY"
        series.append({
            **candidate,
            "source_sec_id": source_secid,
            "first_price_date": first_date,
            "last_price_date": last_date,
            "rows": len(rows),
            "board_start_to_first_price_calendar_days": first_gap,
            "as_of_to_last_price_calendar_days": last_lag,
            "min_close_cny": min(closes) if closes else None,
            "max_close_cny": max(closes) if closes else None,
            "nonpositive_close_rows": nonpositive,
            "status": status,
            "raw_file": str(raw_path.relative_to(ROOT)),
            "raw_sha256": sha256_file(raw_path),
            "cache_reused": cached_rows is not None,
            "source": source_label,
            "source_page_url": source_secid if str(source_secid).startswith("https://") else "",
            "coverage_window_calendar_days": (date.fromisoformat(last_date) - date.fromisoformat(first_date)).days,
        })
        time.sleep(0.3)

    output_csv = OUT_DIR / "delisted-board-price-coverage.csv"
    fields = [
        "security_code", "security_name", "otc_code", "otc_name", "board_start_date",
        "source_sec_id", "source_page_url", "first_price_date", "last_price_date", "rows",
        "board_start_to_first_price_calendar_days", "as_of_to_last_price_calendar_days",
        "coverage_window_calendar_days", "min_close_cny", "max_close_cny",
        "nonpositive_close_rows", "status", "raw_file", "raw_sha256", "cache_reused", "source",
    ]
    with output_csv.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for item in series:
            writer.writerow({key: item.get(key, "") for key in fields})

    audit = {
        "schema_version": "1.0.0",
        "status": "POST_DELISTING_BOARD_PRICE_COVERAGE_PILOT_ONLY",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "as_of_date": today.isoformat(),
        "source_ledger": str(LEDGER.relative_to(ROOT)),
        "source_ledger_sha256": sha256_file(LEDGER),
        "source": "Eastmoney push2his daily K-line (primary) and Xinsanban F10 daily-statistics HTML table (fallback); all unadjusted raw prices",
        "source_fallback_policy": "If all secid variants of push2his fail, parse only dated daily rows present in the F10TradeStatistics page. The F10 table may be a recent window and is never promoted to full listing history without matching first-date coverage.",
        "price_semantics": "Raw OTC board trading-price coverage only. No HFQ/QFQ adjustment, dividends, actual holder sale prices, cash recovery or corporate-action-adjusted wealth.",
        "confirmed_otc_codes_with_board_start_date": len(candidates),
        "price_series_success": len(series),
        "price_series_failed": len(failures),
        "cached_series_reused": reused,
        "series_refetched": fetched,
        "status_counts": {
            status: sum(1 for row in series if row["status"] == status)
            for status in sorted({row["status"] for row in series})
        },
        "failures": failures,
        "series": series,
        "previous_cache_generated_at_utc": previous_generated,
        "output_csv": str(output_csv.relative_to(ROOT)),
        "output_csv_sha256": sha256_file(output_csv),
        "admissible_as_lifetime_total_return": False,
        "admissible_for_main_forward_return_panel": False,
        "caveats": [
            "Only ledger rows with an actual board_start_date are included; expected-only board dates are excluded.",
            "The quote provider is third-party market data, not a NEEQ official execution file.",
            "The price series is unadjusted and is not a shareholder total-return series.",
            "F10TradeStatistics fallback rows may only cover a recent display window; start-date gap and exact row count are retained in the audit.",
            "F10 fallback volume is parsed in 10k shares and normalized to shares; turnover amount in 10k CNY is normalized to CNY, while raw source units are retained.",
            "A quoted close or first trading date does not prove that a particular shareholder could sell at that price.",
            "No-trade days, transfer-frequency changes, custody restrictions and corporate actions require a separate event-level review.",
            "No unsupported code, missing bar or cash amount is imputed.",
        ],
    }
    AUDIT_JSON.write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({
        "status": audit["status"],
        "as_of_date": audit["as_of_date"],
        "candidate_codes": len(candidates),
        "price_series_success": len(series),
        "price_series_failed": len(failures),
        "cached_series_reused": reused,
        "series_refetched": fetched,
        "status_counts": audit["status_counts"],
        "output_csv_sha256": audit["output_csv_sha256"],
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
