#!/usr/bin/env python3
"""Acquire CSI total-return index candidates and SAFE USD/CNY history.

Only publishes normalized series when the response explicitly contains valid
daily observations. It never substitutes price-index codes for total-return codes.
"""
from pathlib import Path
from datetime import datetime
from urllib.request import Request, urlopen
from urllib.parse import urlencode
import csv, hashlib, json, re, sys

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data/research/dividend-low-vol/raw"
REPORTS = ROOT / "data/research/dividend-low-vol/reports"
RAW.mkdir(parents=True, exist_ok=True)
REPORTS.mkdir(parents=True, exist_ok=True)
START, END = "20060101", datetime.now().strftime("%Y%m%d")
UA = "Mozilla/5.0 (compatible; dividend-low-vol-research/1.0)"
HEADERS = {"User-Agent": UA, "Accept": "application/json,text/plain,*/*", "Referer": "https://www.csindex.com.cn/"}

INDEXES = {
    "csi_dividend_total_return": {"code": "H00922", "name": "中证红利全收益", "expected_launch": "2008-05-26"},
    "csi_dividend_lowvol_total_return": {"code": "H20269", "name": "中证红利低波全收益", "expected_launch": "2013-12-19"},
    "csi_dividend_lowvol100_total_return": {"code": "H20955", "name": "中证红利低波100全收益（代码待官方复核）", "expected_launch": "2017-05-26"},
    "csi300_total_return": {"code": "H00300", "name": "沪深300全收益", "expected_launch": "2005-04-08"},
}
CS_URL = "https://www.csindex.com.cn/csindex-home/perf/index-perf"
SAFE_URL = "https://www.safe.gov.cn/safe/file/file/20260106/0f147e5357eb4c12a6406fc575cc21e8.xlsx"

def get_bytes(url, headers=None, timeout=60):
    req = Request(url, headers=headers or {"User-Agent": UA})
    with urlopen(req, timeout=timeout) as resp:
        return resp.read()

def sha(data):
    return hashlib.sha256(data).hexdigest()

def parse_index_item(item):
    raw_date = str(item.get("tradeDate") or item.get("date") or item.get("日期") or "")
    raw_date = raw_date[:10].replace("-", "")
    if len(raw_date) != 8 or not raw_date.isdigit():
        return None
    dt = datetime.strptime(raw_date, "%Y%m%d").date()
    close = item.get("close", item.get("收盘", item.get("closePrice")))
    try:
        level = float(close)
    except (TypeError, ValueError):
        return None
    if level <= 0:
        return None
    return dt.isoformat(), level

index_audit = {}
index_failures = []
for key, meta in INDEXES.items():
    params = urlencode({"indexCode": meta["code"], "startDate": START, "endDate": END})
    url = CS_URL + "?" + params
    try:
        payload = get_bytes(url, HEADERS)
        (RAW / f"{key}_source_response.json").write_bytes(payload)
        body = json.loads(payload.decode("utf-8-sig"))
        items = body.get("data") or body.get("result") or [] if isinstance(body, dict) else body
        records = [x for x in (parse_index_item(i) for i in items) if x]
        records.sort(key=lambda x: x[0])
        dedup = {}
        for d, v in records:
            dedup[d] = v
        records = sorted(dedup.items())
        raw_sha = sha(payload)
        out = RAW / f"{key}.csv"
        if records:
            with out.open("w", encoding="utf-8", newline="") as f:
                w = csv.writer(f); w.writerow(["date", "level"]); w.writerows((d, f"{v:.10f}") for d, v in records)
        # A code that returns empty data is NOT silently accepted.
        status = "PASS_CANDIDATE" if records and records[0][0] <= meta["expected_launch"] else "FAIL_COVERAGE_OR_EMPTY"
        if not records:
            status = "FAIL_EMPTY_OR_SCHEMA"
            index_failures.append(key)
        elif records[0][0] > meta["expected_launch"]:
            status = "FAIL_START_AFTER_EXPECTED"
            index_failures.append(key)
        index_audit[key] = {
            **meta, "request_url": url, "http_payload_sha256": raw_sha,
            "payload_bytes": len(payload), "rows": len(records),
            "first_date": records[0][0] if records else None,
            "last_date": records[-1][0] if records else None,
            "duplicate_dates_removed": len(records) - len(set(d for d, _ in records)),
            "normalized_file": out.name if records else None, "status": status,
            "response_message": body.get("msg") if isinstance(body, dict) else None,
        }
    except Exception as e:
        index_audit[key] = {**meta, "request_url": url, "status": "ERROR", "error": repr(e)}
        index_failures.append(key)

# SAFE official historic workbook (1994-2025). Keep original bytes regardless of parser outcome.
fx_audit = {"source_url": SAFE_URL, "publisher": "国家外汇管理局", "coverage_claim": "1994-2025"}
try:
    xlsx = get_bytes(SAFE_URL, {"User-Agent": UA, "Referer": "https://www.safe.gov.cn/"})
    xlsx_path = RAW / "safe_usdcny_historical_1994_2025.xlsx"
    xlsx_path.write_bytes(xlsx)
    fx_audit.update({"file": xlsx_path.name, "bytes": len(xlsx), "sha256": sha(xlsx)})
    sheets = pd.read_excel(xlsx_path, sheet_name=None, header=None)
    diagnostics = {}
    candidates = []
    for sheet_name, df in sheets.items():
        diagnostics[sheet_name] = {"shape": list(df.shape), "preview": df.head(12).fillna("").astype(str).values.tolist()}
        # Scan for an explicit date + USD/CNY pair in any header row.
        for hr in range(min(12, len(df))):
            vals = [str(x).strip() for x in df.iloc[hr].tolist()]
            date_col = next((i for i, x in enumerate(vals) if any(t in x.lower() for t in ["日期", "date", "时间"])), None)
            usd_col = next((i for i, x in enumerate(vals) if ("美元" in x and ("人民币" in x or "中间价" in x)) or "usd/cny" in x.lower() or "美元汇率中间价" in x), None)
            if date_col is not None and usd_col is not None:
                candidates.append((sheet_name, hr, date_col, usd_col, df))
    (REPORTS / "safe_fx_workbook_structure.json").write_text(json.dumps(diagnostics, ensure_ascii=False, indent=2), encoding="utf-8")
    fx_records = []
    for sheet_name, hr, dc, uc, df in candidates:
        for _, row in df.iloc[hr+1:].iterrows():
            raw_d, raw_v = row.iloc[dc], row.iloc[uc]
            dt = pd.to_datetime(raw_d, errors="coerce")
            val = pd.to_numeric(raw_v, errors="coerce")
            if pd.notna(dt) and pd.notna(val) and float(val) > 0:
                fx_records.append((dt.date().isoformat(), float(val)))
    fx_records = sorted({d: v for d, v in fx_records}.items())
    if fx_records:
        fx_path = RAW / "usd_cny_midpoint_daily_1994_2025.csv"
        with fx_path.open("w", encoding="utf-8", newline="") as f:
            w = csv.writer(f); w.writerow(["date", "usd_cny"]); w.writerows((d, f"{v:.6f}") for d, v in fx_records)
        fx_audit.update({"status": "PASS_PARSE_CANDIDATE", "rows": len(fx_records), "first_date": fx_records[0][0], "last_date": fx_records[-1][0], "normalized_file": fx_path.name})
    else:
        fx_audit.update({"status": "RAW_SAVED_PARSE_PENDING", "sheets": diagnostics})
except Exception as e:
    fx_audit.update({"status": "DOWNLOAD_OR_PARSE_ERROR", "error": repr(e)})

report = {
    "run_at_utc": datetime.utcnow().isoformat() + "Z",
    "start_date_requested": START, "end_date_requested": END,
    "index_source": CS_URL, "indexes": index_audit,
    "fx": fx_audit,
    "limitations": [
        "CSIndex index-perf endpoint is an official publisher endpoint but its public interface documentation describes OHLC/index close fields; whether a requested H-code is a valid total-return index must be verified from returned indexCode/name and official index methodology.",
        "The 1994-2025 SAFE workbook does not include 2026; 2026 must be appended from ChinaMoney official historical query or another separately labeled source.",
        "A non-empty response is only a candidate until indexCode/name, publication date, coverage, duplicates, gaps and return-series behavior are verified."
    ]
}
(REPORTS / "first_csi_fx_acquisition_diagnostics.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps({"indexes": {k: {"status":v["status"],"rows":v.get("rows"),"first":v.get("first_date"),"last":v.get("last_date")} for k,v in index_audit.items()}, "fx": {k:v for k,v in fx_audit.items() if k != "sheets"}, "diagnostics": "reports/first_csi_fx_acquisition_diagnostics.json"}, ensure_ascii=False))
# Do not fail the whole workflow merely because one candidate code is unavailable;
# the diagnostics preserve failures for the next source-discovery iteration.
