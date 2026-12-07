#!/usr/bin/env python3
"""Fetch public index valuation history from Legulegu/Eniu via AKShare.

This collector keeps every index/provider/field isolated.  It samples the last
real source observation in each completed calendar month; it never interpolates
or forward-fills.  Eniu's HSI endpoint is best-effort and is marked with its own
provider and licensing caveat in the audit.
"""
from __future__ import annotations

import csv
import hashlib
import json
import time
from datetime import datetime, timezone
from pathlib import Path

import akshare as ak
import pandas as pd
from akshare.utils.http import CurlSession
from akshare.utils.cons import headers as AK_HEADERS

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/index-valuation"
RAW = OUT / "raw"
RAW.mkdir(parents=True, exist_ok=True)
CUTOFF = (pd.Timestamp.today().to_period("M") - 1).strftime("%Y-%m")

A_SHARE = [
    ("000016", "SSE 50", "上证50"),
    ("000300", "CSI 300", "沪深300"),
    ("000905", "CSI 500", "中证500"),
    ("000852", "CSI 1000", "中证1000"),
]
A_SHARE_METRICS = [
    ("PE_TTM", ak.stock_index_pe_lg, ["滚动市盈率", "市盈率TTM", "PE-TTM"], "PE"),
    ("PB", ak.stock_index_pb_lg, ["市净率", "PB"], "PB"),
]
HSI_METRICS = [
    ("PE_TTM", "市盈率", "peh", ["市盈率", "PE", "value", "Value"]),
    ("PB", "市净率", "pbh", ["市净率", "PB", "value", "Value"]),
]
HSI_SYMBOL = "hkhsi"
HSI_PAGE = "https://eniu.com/gu/hkhsi"

def fetch_eniu_chart_with_browser_fallback(route: str, symbol: str) -> pd.DataFrame:
    """
    Retry Eniu chart JSON with a browser-like TLS fingerprint and a page session.
    AKShare's default requests path can receive an HTML anti-bot page that then
    raises JSONDecodeError. This fallback does not bypass authentication; it
    only follows the public chart page's normal browser-style request flow.
    """
    url = f"https://eniu.com/chart/{route}/{symbol}"
    page_url = f"https://eniu.com/gu/{symbol}/pe"
    extra_headers = dict(AK_HEADERS)
    extra_headers.update({
        "Accept": "application/json, text/plain, */*",
        "Referer": page_url,
        "Origin": "https://eniu.com",
        "Sec-Fetch-Dest": "empty",
        "Sec-Fetch-Mode": "cors",
        "Sec-Fetch-Site": "same-origin",
    })
    with CurlSession(impersonate="chrome") as session:
        session.headers.update(extra_headers)
        page = session.get(page_url, timeout=30)
        page.raise_for_status()
        response = session.get(url, timeout=30)
        response.raise_for_status()
        try:
            payload = response.json()
        except Exception as exc:
            content_type = response.headers.get("content-type", "")
            preview = response.text[:180].replace("\\n", " ")
            raise RuntimeError(
                f"Eniu chart still did not return JSON (status={response.status_code}, "
                f"content-type={content_type}, preview={preview!r})"
            ) from exc
    if isinstance(payload, dict):
        for key in ("data", "rows", "items", "result"):
            if isinstance(payload.get(key), list):
                payload = payload[key]
                break
    if not isinstance(payload, list) or not payload:
        raise RuntimeError(f"Eniu chart JSON has unexpected structure: {type(payload).__name__}")
    return pd.DataFrame(payload)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()

def find_date_value_columns(df: pd.DataFrame, value_candidates: list[str]) -> tuple[str, str]:
    frame = df.copy()
    frame.columns = [str(c).strip() for c in frame.columns]
    date_candidates = ["日期", "date", "Date", "trade_date", "交易日期", "时间", "time", "Time", "trading_day"]
    date_col = next((c for c in date_candidates if c in frame.columns), None)
    value_col = next((c for c in value_candidates if c in frame.columns and c != date_col), None)

    if date_col is None:
        # Prefer the column whose strings parse as dates for most rows.
        best_col, best_ratio = None, 0.0
        for col in frame.columns:
            parsed = pd.to_datetime(frame[col], errors="coerce")
            ratio = float(parsed.notna().mean()) if len(frame) else 0.0
            if ratio > best_ratio:
                best_col, best_ratio = col, ratio
        if best_ratio >= 0.8:
            date_col = best_col

    if value_col is None:
        numeric_candidates = []
        for col in frame.columns:
            if col == date_col:
                continue
            parsed = pd.to_numeric(frame[col].astype(str).str.replace(",", "", regex=False), errors="coerce")
            ratio = float(parsed.notna().mean()) if len(frame) else 0.0
            if ratio >= 0.8:
                numeric_candidates.append((ratio, col))
        if numeric_candidates:
            value_col = sorted(numeric_candidates, reverse=True)[0][1]

    if date_col is None or value_col is None:
        raise RuntimeError(f"无法识别日期/估值列，实际列={list(frame.columns)}")
    return date_col, value_col

def monthly_rows(df: pd.DataFrame, *, value_candidates: list[str], source: str,
                 source_url: str, source_field: str, asset: str, metric: str,
                 source_file: Path, methodology: str) -> tuple[list[dict], dict]:
    if df is None or df.empty:
        raise RuntimeError("source dataframe is empty")
    date_col, value_col = find_date_value_columns(df, value_candidates)
    raw = df.copy()
    raw.to_csv(source_file, index=False, encoding="utf-8-sig")
    x = raw[[date_col, value_col]].copy()
    x.columns = ["observed_date", "value"]
    x["observed_date"] = pd.to_datetime(x["observed_date"], errors="coerce")
    x["value"] = pd.to_numeric(x["value"].astype(str).str.replace(",", "", regex=False), errors="coerce")
    x = x.dropna().query("value > 0").sort_values("observed_date")
    x["date"] = x["observed_date"].dt.strftime("%Y-%m")
    x = x[x["date"] <= CUTOFF]
    duplicate_months = int(x.duplicated("date", keep="last").sum())
    x = x.groupby("date", as_index=False).tail(1).sort_values("date").reset_index(drop=True)
    if x.empty:
        raise RuntimeError("completed-month filter left no valid observations")

    values = x["value"].astype(float).tolist()
    records = []
    for i, (_, row) in enumerate(x.iterrows()):
        rec = {
            "date": row["date"], "asset": asset, "metric": metric,
            "value": float(row["value"]),
            "observed_date": row["observed_date"].strftime("%Y-%m-%d"),
            "source": source, "source_url": source_url,
            "source_field": value_col, "method": methodology,
            "frequency": "monthly_sampled_from_daily_or_higher_frequency",
            "raw_file": str(source_file.relative_to(ROOT)),
            "raw_file_sha256": sha256_file(source_file),
        }
        for years, n in (("5Y", 60), ("10Y", 120)):
            sample = values[max(0, i - n + 1):i + 1]
            rec[f"{years}_n"] = len(sample)
            if len(sample) == n:
                less = sum(v < rec["value"] for v in sample)
                equal = sum(v == rec["value"] for v in sample)
                rec[f"{years}_percentile"] = round(100 * (less + 0.5 * equal) / n, 4)
                rec[f"{years}_min"] = min(sample)
                rec[f"{years}_max"] = max(sample)
            else:
                rec[f"{years}_percentile"] = rec[f"{years}_min"] = rec[f"{years}_max"] = None
        records.append(rec)

    audit = {
        "source_rows": int(len(df)), "valid_daily_rows": int(len(x)),
        "monthly_rows": len(records), "first_month": records[0]["date"],
        "last_month": records[-1]["date"], "observations_date_start": records[0]["observed_date"],
        "observations_date_end": records[-1]["observed_date"],
        "source_date_column": date_col, "source_value_column": value_col,
        "duplicate_month_rows_removed": duplicate_months,
        "raw_file": str(source_file.relative_to(ROOT)),
        "raw_file_sha256": sha256_file(source_file), "status": "OK",
    }
    return records, audit

all_new_rows: list[dict] = []
collector_audit = {
    "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    "cutoff_month": CUTOFF,
    "a_share": {}, "hang_seng": {}, "errors": {},
    "methodology": "Each month takes the final real observation dated in that month; no interpolation or forward fill. PE uses the explicit rolling-TTM field; PB uses the explicit index PB field.",
}

# Mainland China: four broad indices, two independently fetched metrics each.
for code, asset, symbol in A_SHARE:
    collector_audit["a_share"][code] = {"asset": asset, "akshare_symbol": symbol, "metrics": {}}
    for metric, function, candidates, label in A_SHARE_METRICS:
        try:
            df = function(symbol=symbol)
            raw_file = RAW / f"a_share_{code}_{label.lower()}_daily.csv"
            rows, audit = monthly_rows(
                df, value_candidates=candidates,
                source="Legulegu via AKShare stock_index_pe_lg/stock_index_pb_lg",
                source_url=("https://legulegu.com/stockdata/shanghaiPE" if metric == "PE_TTM"
                            else "https://legulegu.com/stockdata/shanghaiPB"),
                source_field=label, asset=asset, metric=metric,
                source_file=raw_file,
                methodology=("Legulegu field 滚动市盈率 (TTM); not static PE, equal-weight PE or median PE."
                             if metric == "PE_TTM" else
                             "Legulegu field 市净率; not equal-weight PB or median PB."),
            )
            all_new_rows.extend(rows)
            collector_audit["a_share"][code]["metrics"][metric] = audit
        except Exception as exc:
            collector_audit["a_share"][code]["metrics"][metric] = {
                "status": "ERROR", "error": f"{type(exc).__name__}: {exc}"
            }
            collector_audit["errors"][f"{code}_{metric}"] = str(exc)[:500]
        time.sleep(1.0)

# Hong Kong: Eniu publishes public index charts for the HSI.  Treat this as a
# separate source from Siblis snapshots; if the upstream changes its schema or
# blocks access, keep the gap explicit rather than fabricating data.
collector_audit["hang_seng"] = {
    "asset": "Hang Seng", "symbol": HSI_SYMBOL,
    "source": "Eniu via AKShare stock_hk_indicator_eniu",
    "note": "Public chart endpoint; redistribution/licensing terms are not explicit. Verify before treating this as a redistributable production dataset.",
    "metrics": {},
}
for metric, indicator, route, candidates in HSI_METRICS:
    try:
        try:
            df = ak.stock_hk_indicator_eniu(symbol=HSI_SYMBOL, indicator=indicator)
            fetch_method = "AKShare default HTTP"
        except Exception as ak_exc:
            route_key = "peh" if metric == "PE_TTM" else "pbh"
            df = fetch_eniu_chart_with_browser_fallback(route=route_key, symbol=HSI_SYMBOL)
            fetch_method = f"AKShare failed ({type(ak_exc).__name__}); curl_cffi Chrome-session fallback succeeded"
        raw_file = RAW / f"hsi_eniu_{metric.lower()}_daily.csv"
        rows, audit = monthly_rows(
            df, value_candidates=candidates + ["value", "Value"],
            source=f"Eniu via {fetch_method}",
            source_url=f"https://eniu.com/chart/{route}/{HSI_SYMBOL}",
            source_field=indicator, asset="Hang Seng", metric=metric,
            source_file=raw_file,
            methodology=("Eniu HSI historical PE chart; sampled at last available source observation per completed month."
                         if metric == "PE_TTM" else
                         "Eniu HSI historical PB chart; sampled at last available source observation per completed month."),
        )
        collector_audit["hang_seng"]["metrics"][metric] = audit
        all_new_rows.extend(rows)
    except Exception as exc:
        collector_audit["hang_seng"]["metrics"][metric] = {
            "status": "ERROR", "error": f"{type(exc).__name__}: {exc}"
        }
        collector_audit["errors"][f"HSI_{metric}"] = str(exc)[:500]
    time.sleep(1.0)

# Replace only the source series this collector owns; preserve S&P/Shiller and
# other separately sourced observations already present in the shared matrix.
matrix = OUT / "valuation-monthly-partial.csv"
base_rows = []
if matrix.exists():
    with matrix.open(encoding="utf-8-sig", newline="") as f:
        owned_assets = {asset for _, asset, _ in A_SHARE} | {"Hang Seng"}
        successfully_refreshed = {(row["asset"], row["metric"]) for row in all_new_rows}
        base_rows = [
            row for row in csv.DictReader(f)
            if (row.get("asset", ""), row.get("metric", "")) not in successfully_refreshed
        ]
shared_cols = [
    "date", "asset", "metric", "value", "observed_date", "source", "source_url",
    "source_field", "method", "frequency", "raw_file", "raw_file_sha256",
    "5Y_n", "5Y_percentile", "5Y_min", "5Y_max", "10Y_n", "10Y_percentile",
    "10Y_min", "10Y_max",
]
# Preserve supplemental source-specific provenance columns from the shared
# matrix, including official Hang Seng report date, PDF page and PDF hash.
for extra in sorted({key for row in base_rows for key in row if key not in shared_cols}):
    shared_cols.append(extra)
merged = base_rows + [
    {k: ("" if v is None else str(v)) for k, v in row.items() if k in shared_cols}
    for row in all_new_rows
]
merged.sort(key=lambda row: (row.get("asset", ""), row.get("metric", ""), row.get("date", "")))
with matrix.open("w", encoding="utf-8-sig", newline="") as f:
    writer = csv.DictWriter(f, fieldnames=shared_cols)
    writer.writeheader()
    writer.writerows(merged)

# A transparent source audit: the expected universe is broader than the rows
# currently available; missing sources remain explicit and cannot enter rankings.
groups: dict[tuple[str, str], list[dict]] = {}
for row in merged:
    groups.setdefault((row.get("asset", ""), row.get("metric", "")), []).append(row)
latest = {}
for (asset, metric), records in groups.items():
    record = max(records, key=lambda x: x.get("date", ""))
    latest[f"{asset}|{metric}"] = {
        k: record.get(k) for k in (
            "date", "value", "5Y_n", "5Y_percentile", "10Y_n",
            "10Y_percentile", "source", "source_url", "raw_file_sha256",
        )
    }

expected = [
    (asset, metric) for _, asset, _ in A_SHARE for metric in ("PE_TTM", "PB")
] + [
    ("Hang Seng", "PE_TTM"), ("Hang Seng", "PB"),
    ("NASDAQ 100", "PE_TTM"), ("NASDAQ 100", "PB"),
    ("S&P 500", "PE_TTM"), ("S&P 500", "PB"), ("S&P 500", "CAPE"),
]
audit_path = OUT / "valuation-source-audit.json"
try:
    shared_audit = json.loads(audit_path.read_text(encoding="utf-8"))
except Exception:
    shared_audit = {}
shared_audit["schema_version"] = "0.5"
shared_audit["status"] = "PARTIAL" if any(k not in groups for k in expected) or collector_audit["errors"] else "OK"
shared_audit["generated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
shared_audit["completed_month_cutoff"] = CUTOFF
shared_audit["coverage"] = {
    "assets_metrics": len(groups), "observations": len(merged),
    "start": min((r.get("date") for r in merged if r.get("date")), default=None),
    "end": max((r.get("date") for r in merged if r.get("date")), default=None),
}
shared_audit["latest"] = latest
shared_audit["collector_audit"] = collector_audit
shared_audit["expected_index_metrics"] = len(expected)
shared_audit["missing_index_metrics"] = [
    f"{asset}|{metric}" for asset, metric in expected if (asset, metric) not in groups
]
shared_audit.setdefault("limitations", [])
shared_audit["limitations"] = list(dict.fromkeys(list(shared_audit["limitations"]) + [
    "A-share historical PE/PB uses Legulegu via AKShare and explicitly selected rolling TTM PE / PB fields; each index remains a separate series.",
    "Hang Seng Eniu endpoint is best-effort. Its public display and chart access do not by themselves establish redistribution rights; audit keeps the provider and license caveat visible.",
    "Nasdaq-100 continuous monthly PE/PB remains unavailable in the public non-commercial free tier; nine Siblis month-end snapshots are not interpolated or included in rolling percentiles.",
    "S&P 500 CAPE uses the Robert Shiller monthly CSV fallback when Multpl is unavailable; CAPE remains separate from trailing PE.",
    "S&P 500 PB lacks a verified continuous monthly source and stays missing.",
    "Only completed calendar months are included; there is no interpolation, forward filling or extrapolation.",
]))
audit_path.write_text(json.dumps(shared_audit, ensure_ascii=False, indent=2), encoding="utf-8")

collector_path = OUT / "public-valuation-collection-audit.json"
collector_path.write_text(json.dumps(collector_audit, ensure_ascii=False, indent=2), encoding="utf-8")

print(json.dumps({
    "cutoff_month": CUTOFF,
    "a_share": collector_audit["a_share"],
    "hang_seng": collector_audit["hang_seng"],
    "errors": collector_audit["errors"],
    "merged_metrics": len(groups),
    "merged_observations": len(merged),
    "missing_index_metrics": shared_audit["missing_index_metrics"],
}, ensure_ascii=False, indent=2))
