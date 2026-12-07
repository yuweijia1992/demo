#!/usr/bin/env python3
"""Import the licensed weekly Nasdaq-100 blended-forward P/E history.

The upstream historical series is NOT trailing P/E. It is a weekly terminal
12-month blended-forward consensus P/E series under CC BY 4.0. The page's
separate daily estimates are deliberately excluded because they use a
different calculation.
"""
from __future__ import annotations

import csv
import gzip
import hashlib
import io
import json
import math
import os
import re
import tempfile
from collections import Counter
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/index-pit/ndx"
VALUATION = ROOT / "data/index-valuation"
RAW_URL = "https://charts.allofthesewords.com/nasdaq100-fwdpe-data.json"
RAW_REL = "data/index-pit/ndx/forward-pe-weekly-source.json.gz"
MONTHLY_REL = "data/index-pit/ndx/forward-pe-monthly.csv"
AUDIT_PATH = OUT / "forward-pe-audit.json"
MATRIX_PATH = VALUATION / "valuation-monthly-partial.csv"
SOURCE_PAGE = "https://charts.allofthesewords.com/nasdaq100-fwdpe.html"

DATE_KEYS = {"date", "datetime", "time", "timestamp", "asof", "as_of", "week", "period", "x", "t"}
VALUE_KEYS = {"pe", "fwdpe", "forwardpe", "forward_pe", "pe_forward", "ratio", "value", "y", "v"}
EXCLUDED = {"daily", "estimate", "estimates", "own", "recent", "live"}

def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()

def atomic_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)

def to_date(value):
    if isinstance(value, (int, float)) and math.isfinite(float(value)):
        n = float(value)
        if n > 1e12:
            n /= 1000.0
        if n > 1e9:
            try:
                return datetime.fromtimestamp(n, tz=timezone.utc).date().isoformat()
            except (OverflowError, OSError, ValueError):
                return None
        return None
    if not isinstance(value, str):
        return None
    value = value.strip()
    if not value:
        return None
    if re.fullmatch(r"\d{4}-\d{2}", value):
        value += "-01"
    if re.fullmatch(r"\d{4}", value):
        value += "-01-01"
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).date().isoformat()
    except ValueError:
        match = re.search(r"(20\d{2}|19\d{2})[-/](\d{1,2})[-/](\d{1,2})", value)
        if match:
            try:
                return date(int(match.group(1)), int(match.group(2)), int(match.group(3))).isoformat()
            except ValueError:
                return None
    return None

def to_number(value):
    if isinstance(value, bool) or value is None:
        return None
    try:
        n = float(str(value).replace(",", "").replace("x", "").strip())
    except (TypeError, ValueError):
        return None
    return n if math.isfinite(n) and 0.5 <= n <= 1000 else None

def record_from_item(item):
    if isinstance(item, dict):
        lowered = {str(k).lower().replace("-", "_"): v for k, v in item.items()}
        date_key = next((k for k in DATE_KEYS if k in lowered), None)
        value_key = next((k for k in VALUE_KEYS if k in lowered), None)
        if date_key and value_key:
            dt, val = to_date(lowered[date_key]), to_number(lowered[value_key])
            if dt and val:
                return dt, val, f"{date_key}|{value_key}"
    if isinstance(item, (list, tuple)) and len(item) >= 2:
        for a, b in ((item[0], item[1]), (item[1], item[0])):
            dt, val = to_date(a), to_number(b)
            if dt and val:
                return dt, val, "array[date,value]"
    return None

def discover_series(obj):
    candidates = []
    paths = []
    def visit(node, path):
        if isinstance(node, dict):
            for key, val in node.items():
                visit(val, path + [str(key).lower()])
        elif isinstance(node, list):
            excluded = any(part in EXCLUDED for part in path)
            parsed = []
            field_counts = Counter()
            if not excluded:
                for item in node:
                    row = record_from_item(item)
                    if row:
                        parsed.append((row[0], row[1]))
                        field_counts[row[2]] += 1
                if len(parsed) >= 50:
                    path_text = ".".join(path)
                    preferred = sum(word in path_text for word in ("weekly", "history", "historical", "forward"))
                    candidates.append((len(parsed) * 100 + preferred, path_text, parsed, field_counts))
            for i, val in enumerate(node[:10]):
                if isinstance(val, (dict, list)):
                    visit(val, path + [f"item{i}"])
    visit(obj, ["root"])
    candidates.sort(key=lambda x: x[0], reverse=True)
    return candidates, [p[1] for p in candidates[:10]]

def percentile(values, current):
    if not values:
        return None
    return 100 * (sum(x < current for x in values) + 0.5 * sum(x == current for x in values)) / len(values)

def month_end_sample(rows, cutoff):
    by_month = {}
    for observed, value in rows:
        month = observed[:7]
        if month <= cutoff and (month not in by_month or observed > by_month[month][0]):
            by_month[month] = (observed, value)
    return [(month, by_month[month][0], by_month[month][1]) for month in sorted(by_month)]

def update_matrix(rows, source_hash):
    if not MATRIX_PATH.exists():
        raise RuntimeError("Existing valuation matrix is missing; refusing to create a partial replacement")
    with MATRIX_PATH.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        columns = list(reader.fieldnames or [])
        existing = list(reader)
    required = ["date", "asset", "metric", "value", "observed_date", "source", "source_url", "source_field",
                "method", "frequency", "raw_file", "raw_file_sha256", "5Y_n", "5Y_percentile", "5Y_min",
                "5Y_max", "10Y_n", "10Y_percentile", "10Y_min", "10Y_max"]
    for col in required:
        if col not in columns:
            columns.append(col)
    existing = [r for r in existing if not (r.get("asset") == "NASDAQ 100" and r.get("metric") == "PE_NTM")]
    source = "History of Market via charts.allofthesewords.com (CC BY 4.0)"
    method = "12-month blended-forward consensus P/E; weekly terminal series; last observed weekly point per completed month; daily estimates excluded."
    new_rows = []
    for month, observed, value, field in rows:
        new_rows.append({
            "date": month, "asset": "NASDAQ 100", "metric": "PE_NTM", "value": f"{value:.8g}",
            "observed_date": observed, "source": source, "source_url": SOURCE_PAGE, "source_field": field,
            "method": method, "frequency": "weekly_sampled_monthly",
            "raw_file": RAW_REL, "raw_file_sha256": source_hash,
        })
    combined = existing + new_rows
    combined.sort(key=lambda r: (r.get("asset", ""), r.get("metric", ""), r.get("date", "")))
    groups = {}
    for row in combined:
        groups.setdefault((row.get("asset", ""), row.get("metric", "")), []).append(row)
    for items in groups.values():
        items.sort(key=lambda r: r.get("date", ""))
        vals = []
        for item in items:
            try:
                cur = float(item["value"])
            except (KeyError, ValueError):
                continue
            vals.append(cur)
            for label, window in (("5Y", 60), ("10Y", 120)):
                sample = vals[-window:]
                item[f"{label}_n"] = len(sample)
                full = len(sample) == window
                item[f"{label}_percentile"] = f"{percentile(sample, cur):.4f}" if full else ""
                item[f"{label}_min"] = f"{min(sample):.8g}" if full else ""
                item[f"{label}_max"] = f"{max(sample):.8g}" if full else ""
    MATRIX_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = MATRIX_PATH.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=columns)
        writer.writeheader()
        writer.writerows(combined)
    os.replace(tmp, MATRIX_PATH)

    monthly_path = ROOT / MONTHLY_REL
    monthly_path.parent.mkdir(parents=True, exist_ok=True)
    with monthly_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["date", "asset", "metric", "value", "observed_date", "source_field"])
        writer.writeheader()
        for row in new_rows:
            writer.writerow({k: row.get(k, "") for k in ["date", "asset", "metric", "value", "observed_date", "source_field"]})

    audit_path = VALUATION / "valuation-source-audit.json"
    if audit_path.exists():
        audit = json.loads(audit_path.read_text(encoding="utf-8"))
        groups_now = {(r.get("asset"), r.get("metric")) for r in combined}
        audit.setdefault("supplemental_sources", {})["ndx_pe_ntm"] = {
            "status": "OK", "source": source, "license": "CC BY 4.0",
            "frequency": "weekly_sampled_monthly", "rows": len(new_rows),
            "first_month": new_rows[0]["date"], "last_month": new_rows[-1]["date"],
            "raw_file": RAW_REL, "raw_sha256": source_hash,
            "method": method,
        }
        latest = new_rows[-1]
        audit.setdefault("latest", {})["NASDAQ 100|PE_NTM"] = {
            "date": latest["date"], "value": latest["value"], "source": source,
            "source_url": SOURCE_PAGE, "raw_file_sha256": source_hash,
        }
        audit["coverage"]["assets_metrics"] = len(groups_now)
        audit["coverage"]["observations"] = len(combined)
        audit["coverage"]["start"] = min((r["date"] for r in combined), default=None)
        audit["coverage"]["end"] = max((r["date"] for r in combined), default=None)
        audit["generated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        audit.setdefault("limitations", []).append(
            "NASDAQ 100 PE_NTM is a distinct weekly blended-forward consensus source, monthly sampled; it is not PE_TTM. Missing months are not filled, and the historical upstream terminal vendor is unidentified."
        )
        audit_path.write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")

def main():
    OUT.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc)
    cutoff = (now.replace(day=1) - __import__("datetime").timedelta(days=1)).strftime("%Y-%m")
    audit = {
        "generated_at": now.isoformat(timespec="seconds"), "source_url": RAW_URL,
        "source_page": SOURCE_PAGE, "asset": "NASDAQ 100", "metric": "PE_NTM",
        "status": "ERROR", "cutoff_month": cutoff,
        "license_expected": "CC BY 4.0", "method_expected": "12-month blended-forward consensus P/E; weekly terminal data",
    }
    try:
        req = Request(RAW_URL, headers={"User-Agent": "Mozilla/5.0 (compatible; InvestmentLabResearch/1.0)", "Accept": "application/json"})
        with urlopen(req, timeout=50) as response:
            raw = response.read()
        if len(raw) < 1000:
            raise RuntimeError(f"Source response too short: {len(raw)} bytes")
        payload = json.loads(raw.decode("utf-8"))
        license_name = payload.get("license")
        methods = payload.get("sourceMethods", {}) if isinstance(payload, dict) else {}
        method_desc = str(methods.get("method", ""))
        if str(license_name).upper().replace("-", " ") != "CC BY 4.0":
            raise RuntimeError(f"Unexpected or missing upstream license: {license_name!r}")
        if not ("weekly" in method_desc.lower() and "forward" in method_desc.lower()):
            raise RuntimeError(f"Unexpected source methodology: {method_desc!r}")
        candidates, candidate_paths = discover_series(payload)
        if not candidates:
            raise RuntimeError("No weekly historical series parsed; candidate paths=" + repr(candidate_paths))
        _, selected_path, pairs, key_counts = candidates[0]
        # The source page states a daily estimate series starts 2026-08-05. We
        # deliberately use only the historical terminal series and never mix it.
        pairs = sorted(set(pairs), key=lambda x: x[0])
        if len(pairs) < 100:
            raise RuntimeError(f"Only {len(pairs)} raw observations parsed from {selected_path}")
        first, last = pairs[0][0], pairs[-1][0]
        if first > "2003-01-01":
            raise RuntimeError(f"Unexpectedly short history; starts {first}")
        monthly = month_end_sample(pairs, cutoff)
        if len(monthly) < 100:
            raise RuntimeError(f"Only {len(monthly)} monthly observations through {cutoff}")
        missing_months = []
        month_dates = [datetime.strptime(x[0], "%Y-%m") for x in monthly]
        for left, right in zip(month_dates, month_dates[1:]):
            delta = (right.year - left.year) * 12 + right.month - left.month
            if delta > 1:
                missing_months.extend(
                    (left.replace(day=1) + __import__("datetime").timedelta(days=31*i)).strftime("%Y-%m")
                    for i in range(1, delta)
                )
        raw_hash = sha256(raw)
        atomic_bytes(ROOT / RAW_REL, gzip.compress(raw, compresslevel=9, mtime=0))
        matrix_rows = [(m, observed, value, field) for m, observed, value in monthly
                       for field in [next((k for k in key_counts if k), "date|value")]]
        update_matrix(matrix_rows, raw_hash)
        audit.update({
            "status": "OK" if not missing_months else "PARTIAL_GAPS",
            "source_updated": payload.get("sourceUpdated"),
            "attribution": payload.get("attribution"),
            "license": license_name, "source_method": method_desc,
            "selected_json_path": selected_path, "record_field_pairs": dict(key_counts),
            "raw_observations": len(pairs), "monthly_observations": len(monthly),
            "first_observation": first, "last_observation": last,
            "first_month": monthly[0][0], "last_month": monthly[-1][0],
            "missing_months_count": len(missing_months), "missing_months_sample": missing_months[:40],
            "raw_sha256": raw_hash, "raw_file": RAW_REL, "monthly_file": MONTHLY_REL,
            "note": "PE_NTM is not PE_TTM. The historical weekly series only is used; separate daily estimates are excluded. No gaps are interpolated.",
        })
    except Exception as exc:
        audit["error"] = f"{type(exc).__name__}: {exc}"
        audit["candidate_paths"] = locals().get("candidate_paths", [])
        audit["status"] = "ERROR"
    AUDIT_PATH.write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(audit, ensure_ascii=False, indent=2))
    if audit["status"] == "ERROR":
        raise RuntimeError(audit["error"])

if __name__ == "__main__":
    main()
