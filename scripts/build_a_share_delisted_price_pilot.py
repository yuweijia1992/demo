#!/usr/bin/env python3
"""Pilot-check adjusted daily price coverage for officially delisted SZSE A-shares.

The sample is stratified across exit dates. This script is a price-availability
audit only; it does not compute strategy returns or infer post-delisting recovery.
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

import pandas as pd
import requests
import akshare as ak

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "data/valuation-return-study"
REGISTER = BASE / "historical-security-master.csv"
OUT_DIR = BASE / "delisted-price-pilot"
RAW_DIR = OUT_DIR / "raw"
SAMPLE_SIZE = 24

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
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def choose_stratified_sample(rows, sample_size):
    rows = sorted(rows, key=lambda x: (x["exit_date"], x["security_code"]))
    if len(rows) <= sample_size:
        return rows
    indexes = []
    for i in range(sample_size):
        index = round(i * (len(rows) - 1) / (sample_size - 1))
        if index not in indexes:
            indexes.append(index)
    return [rows[i] for i in indexes]


def normalize_history(frame):
    if frame is None or frame.empty:
        raise RuntimeError("Tencent returned empty daily history")
    rename = {}
    for candidate in ("日期", "date", "trade_date"):
        if candidate in frame.columns:
            rename[candidate] = "date"
    for candidate in ("收盘", "close", "收盘价"):
        if candidate in frame.columns:
            rename[candidate] = "close"
    frame = frame.rename(columns=rename)
    if "date" not in frame.columns or "close" not in frame.columns:
        raise RuntimeError(f"unexpected columns: {list(frame.columns)}")
    result = frame[["date", "close"]].copy()
    result["date"] = pd.to_datetime(result["date"], errors="coerce").dt.strftime("%Y-%m-%d")
    result["close"] = pd.to_numeric(result["close"], errors="coerce")
    result = result.dropna(subset=["date", "close"]).sort_values("date").drop_duplicates("date")
    if result.empty:
        raise RuntimeError("no valid date/close observations")
    return result


def main():
    if not REGISTER.exists():
        raise SystemExit("Missing historical-security-master.csv; run security register step first.")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    RAW_DIR.mkdir(parents=True, exist_ok=True)

    with REGISTER.open("r", encoding="utf-8-sig", newline="") as handle:
        master = list(csv.DictReader(handle))

    # Use only securities with an explicitly labelled legal termination date.
    # SSE rows whose source has only suspension_date are deliberately excluded.
    candidates = [
        row for row in master
        if row.get("record_type") == "officially_delisted"
        and row.get("exchange") == "SZSE"
        and row.get("exit_date")
        and re.fullmatch(r"\d{6}", row.get("security_code", ""))
    ]
    candidates = choose_stratified_sample(candidates, SAMPLE_SIZE)

    previous_rows = {}
    previous_csv = OUT_DIR / "delisted-price-pilot.csv"
    if previous_csv.is_file():
        try:
            with previous_csv.open("r", encoding="utf-8-sig", newline="") as handle:
                previous_rows = {row.get("security_code"): row for row in csv.DictReader(handle)}
        except Exception:
            previous_rows = {}

    results = []
    failures = []
    reused_series = 0
    fetched_series = 0
    for i, security in enumerate(candidates, 1):
        code = security["security_code"]
        exit_date = date.fromisoformat(security["exit_date"][:10])
        listing_date = security.get("listing_date") or ""
        start_date = (listing_date[:4] + listing_date[5:7] + listing_date[8:10]) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", listing_date) else "19900101"
        end_date = exit_date.strftime("%Y%m%d")
        symbol = "sz" + code
        raw_path = RAW_DIR / f"{code}.csv"
        try:
            cached = previous_rows.get(code, {})
            cached_ok = False
            if raw_path.is_file() and cached.get("official_exit_date") == exit_date.isoformat():
                current_hash = sha(raw_path)
                if current_hash == cached.get("raw_sha256"):
                    cached_frame = normalize_history(pd.read_csv(raw_path, dtype={"date": str}))
                    cached_dates = pd.to_datetime(cached_frame["date"]).dt.date
                    if not cached_dates.empty and max(cached_dates) <= exit_date:
                        frame = cached_frame
                        cached_ok = True
                        reused_series += 1
            if not cached_ok:
                frame = normalize_history(ak.stock_zh_a_hist_tx(
                    symbol=symbol, start_date=start_date, end_date=end_date, adjust="hfq"
                ))
                fetched_series += 1
            nonpositive = int((frame["close"] <= 0).sum())
            after_exit = int((pd.to_datetime(frame["date"]).dt.date > exit_date).sum())
            eligible = frame[pd.to_datetime(frame["date"]).dt.date <= exit_date]
            if eligible.empty:
                raise RuntimeError("no observations on or before official exit date")
            last_date = date.fromisoformat(eligible["date"].iloc[-1])
            lag_days = (exit_date - last_date).days
            frame.to_csv(raw_path, index=False, encoding="utf-8-sig")
            if nonpositive > 0:
                coverage_status = "INVALID_NONPOSITIVE_HFQ_PRICE"
            elif after_exit > 0:
                coverage_status = "OBSERVATIONS_AFTER_EXIT_DATE"
            elif lag_days > 10:
                coverage_status = "PRICE_ENDS_MORE_THAN_10_DAYS_BEFORE_EXIT"
            else:
                coverage_status = "PRICE_COVERAGE_WITHIN_10_DAYS"
            results.append({
                "exchange": security["exchange"],
                "security_code": code,
                "security_name": security.get("security_name", ""),
                "listing_date": listing_date,
                "official_exit_date": exit_date.isoformat(),
                "price_first_date": frame["date"].iloc[0],
                "price_last_date": frame["date"].iloc[-1],
                "last_price_date_on_or_before_exit": last_date.isoformat(),
                "calendar_days_from_last_price_to_exit": lag_days,
                "rows": int(len(frame)),
                "nonpositive_price_rows": nonpositive,
                "observations_after_exit_date": after_exit,
                "status": coverage_status,
                "raw_file": str(raw_path.relative_to(ROOT)),
                "raw_sha256": sha(raw_path),
                "price_source": "Tencent via AKShare stock_zh_a_hist_tx (hfq)",
            })
        except Exception as exc:
            failures.append({
                "security_code": code,
                "security_name": security.get("security_name", ""),
                "official_exit_date": exit_date.isoformat(),
                "error": repr(exc)[:1000],
            })
        if i % 3 == 0:
            time.sleep(1)

    csv_path = OUT_DIR / "delisted-price-pilot.csv"
    fields = [
        "exchange", "security_code", "security_name", "listing_date", "official_exit_date",
        "price_first_date", "price_last_date", "last_price_date_on_or_before_exit",
        "calendar_days_from_last_price_to_exit", "rows", "nonpositive_price_rows",
        "observations_after_exit_date", "status", "raw_file", "raw_sha256", "price_source",
    ]
    with csv_path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(results)

    summary = {
        "schema_version": "1.0.0",
        "status": "PILOT_PRICE_COVERAGE_ONLY_NOT_INCLUDED_IN_FORWARD_RETURN_PANEL",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "source_register": str(REGISTER.relative_to(ROOT)),
        "source_register_sha256": sha(REGISTER),
        "source_scope": "SZSE officially delisted securities with an explicit termination date; SSE suspension dates are not treated as exit dates.",
        "stratification": "Evenly spaced order statistics over official exit date, spanning earliest to latest available event.",
        "candidate_count": sum(
            1 for row in master
            if row.get("record_type") == "officially_delisted" and row.get("exchange") == "SZSE" and row.get("exit_date")
        ),
        "sample_size": len(candidates),
        "successful_price_series": len(results),
        "failed_price_series": len(failures),
        "cached_price_series_reused": reused_series,
        "price_series_refetched": fetched_series,
        "coverage_status_counts": {status: sum(x["status"] == status for x in results) for status in sorted({x["status"] for x in results})},
        "covered_within_10_calendar_days": sum(x["status"] == "PRICE_COVERAGE_WITHIN_10_DAYS" for x in results),
        "rows_with_nonpositive_prices": sum(x["nonpositive_price_rows"] for x in results),
        "security_series_with_nonpositive_prices": sum(x["nonpositive_price_rows"] > 0 for x in results),
        "rows_with_observations_after_exit": sum(x["observations_after_exit_date"] for x in results),
        "median_last_price_lag_days": (
            float(pd.Series([x["calendar_days_from_last_price_to_exit"] for x in results]).median())
            if results else None
        ),
        "failures": failures,
        "post_delisting_cash_or_shareholder_recovery": "NOT_RESEARCHED",
        "valuation_history_for_delisted_securities": "NOT_LINKED",
        "admissible_for_full_historical_strategy_backtest": False,
        "output_file": str(csv_path.relative_to(ROOT)),
        "output_sha256": sha(csv_path),
        "interpretation": "This pilot only checks whether a vendor HFQ price series reaches near the official termination date. It does not establish total shareholder return, recoveries, merger consideration, bankruptcy proceeds, or PIT valuation availability.",
    }
    audit_path = OUT_DIR / "delisted-price-pilot-audit.json"
    audit_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
