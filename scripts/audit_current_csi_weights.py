#!/usr/bin/env python3
"""Audit official CSI latest close-weight XLS files without republishing constituents.

The CSI public file is a latest/current snapshot endpoint, not a documented
historical-weight archive. Raw rows are never written to the repository.
"""
from __future__ import annotations
import hashlib, json, math, time
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
import xlrd

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/index-pit/normalized/current-csi-weights-audit.json"
BASE = ("https://oss-ch.csindex.com.cn/static/html/csindex/public/"
        "uploads/file/autofile/closeweight/")
INDEXES = {
    "000300": "沪深300",
    "000905": "中证500",
    "000852": "中证1000",
    "000985": "中证全指",
}
UA = "InvestmentResearchDataAudit/1.0 (public-source metadata only)"
EXPECTED_HEADERS = ["日期", "指数代码", "指数名称", "指数英文名称",
                    "成分券代码", "成分券名称", "成分券英文名称",
                    "交易所", "交易所英文名称", "权重"]

def fetch(code):
    url = f"{BASE}{code}closeweight.xls"
    request = Request(url, headers={"User-Agent": UA, "Accept": "application/vnd.ms-excel,*/*"})
    last = None
    for attempt in range(3):
        try:
            with urlopen(request, timeout=35) as response:
                raw = response.read()
                status = response.status
            return url, status, raw, None
        except HTTPError as exc:
            if exc.code == 404:
                return url, 404, b"", "HTTP 404"
            last = exc
        except (URLError, TimeoutError, OSError) as exc:
            last = exc
        if attempt < 2:
            time.sleep(1.5 * (attempt + 1))
    return url, None, b"", repr(last)

def parse(code, raw):
    book = xlrd.open_workbook(file_contents=raw, on_demand=True)
    sheet = book.sheet_by_index(0)
    if sheet.nrows < 2 or sheet.ncols < 10:
        raise ValueError(f"Unexpected workbook dimensions {sheet.nrows}x{sheet.ncols}")
    headers = [str(x).strip() for x in sheet.row_values(0)[:10]]
    normalized_headers = ["".join(x.split()).lower() for x in headers]
    # CSIndex's official workbook uses bilingual Chinese/English headers.
    # Validate the Chinese field identity and the English field mnemonic while
    # allowing the provider to add/remove spacing in the English translation.
    expected_prefixes = [
        ("日期", "date"), ("指数代码", "indexcode"), ("指数名称", "indexname"),
        ("指数英文名称", "indexname(eng)"), ("成份券代码", "constituentcode"),
        ("成份券名称", "constituentname"), ("成份券英文名称", "constituentname(eng)"),
        ("交易所", "exchange"), ("交易所英文名称", "exchange(eng)"),
        ("权重(%)", "weight"),
    ]
    if len(headers) != 10 or any(
        not normalized_headers[i].startswith(cn) or en not in normalized_headers[i]
        for i, (cn, en) in enumerate(expected_prefixes)
    ):
        raise ValueError(f"Unexpected CSIndex bilingual headers: {headers}")
    dates, codes, weights, bad_weights = set(), set(), [], []
    for ridx in range(1, sheet.nrows):
        row = sheet.row_values(ridx)
        if len(row) < 10:
            continue
        raw_day = row[0]
        if isinstance(raw_day, (int, float)) and raw_day > 10000000:
            day = str(int(raw_day))
        else:
            day = str(raw_day).strip().replace("-", "")[:8]
        if len(day) == 8 and day.isdigit():
            dates.add(f"{day[:4]}-{day[4:6]}-{day[6:8]}")
        code_cell = row[4]
        security = str(int(code_cell)).zfill(6) if isinstance(code_cell, (int, float)) and float(code_cell).is_integer() else str(code_cell).strip()
        if security:
            codes.add(security)
        weight = row[9]
        try:
            value = float(weight)
            if math.isfinite(value) and value >= 0:
                weights.append(value)
            else:
                bad_weights.append(ridx + 1)
        except (TypeError, ValueError):
            bad_weights.append(ridx + 1)
    if len(dates) != 1:
        raise ValueError(f"Snapshot must contain one as-of date; found {sorted(dates)[:5]}")
    total = sum(weights)
    return {
        "index_code": code, "index_name": INDEXES[code],
        "as_of_date": next(iter(dates)),
        "rows": len(weights), "unique_constituents": len(codes),
        "duplicate_constituents": len(weights) - len(codes),
        "invalid_weight_rows": len(bad_weights),
        "weight_sum_pct": total,
        "weight_sum_abs_error_pp": abs(total - 100.0),
        "minimum_weight_pct": min(weights) if weights else None,
        "maximum_weight_pct": max(weights) if weights else None,
        "sha256": hashlib.sha256(raw).hexdigest(),
        "raw_file_retained": False,
        "data_tier": "official_provider_latest_snapshot",
        "historical_weight_coverage": False,
    }

def main():
    results = {}
    failures = {}
    for code in INDEXES:
        url, http_status, raw, error = fetch(code)
        if error or http_status != 200:
            failures[code] = {"url": url, "http_status": http_status, "error": error}
            continue
        try:
            results[code] = {"url": url, **parse(code, raw)}
        except Exception as exc:
            failures[code] = {"url": url, "http_status": http_status,
                              "sha256": hashlib.sha256(raw).hexdigest(),
                              "error": repr(exc)}
    complete = len(results) == len(INDEXES)
    quality_pass = complete and all(
        x["rows"] > 0 and x["duplicate_constituents"] == 0
        and x["invalid_weight_rows"] == 0 and x["weight_sum_abs_error_pp"] <= 0.5
        for x in results.values()
    )
    output = {
        "schema_version": "1.0.0",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "status": "PASS_CURRENT_SNAPSHOT_AUDIT" if quality_pass else (
            "PARTIAL_SOURCE_UNAVAILABLE" if not results else "PARTIAL_QUALITY_REVIEW_REQUIRED"
        ),
        "provider": "China Securities Index Company (CSIndex)",
        "endpoint_template": BASE + "{indexCode}closeweight.xls",
        "endpoint_semantics": "Official latest/current constituent closing-weight spreadsheet; the endpoint does not establish a complete historical weight archive.",
        "indexes_expected": list(INDEXES),
        "indexes": results,
        "failures": failures,
        "raw_rows_redistributed": False,
        "redistribution_status": "NOT_REPUBLISHED_LICENSE_OR_TERMS_REVIEW_REQUIRED",
        "historical_weights_available": False,
        "historical_weights_note": "This audit fetches only the current/latest snapshot. Historical constituent weights, effective-date events and point-in-time constituent changes remain unavailable from this endpoint alone.",
        "source_file_sha256": {code: item.get("sha256") for code, item in results.items()},
    }
    OUT.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(output, ensure_ascii=False, indent=2))
    # Connectivity and source-format changes are warnings, not fake PASS results.
    # The regression test always checks the shape and truthful status.
if __name__ == "__main__":
    main()
