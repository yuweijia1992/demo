#!/usr/bin/env python3
"""Extract official Hang Seng Indexes Monthly Roundup PE and dividend-yield rows.

The report labels the field only as "PE Ratio (Times)". We preserve it as
PE_REPORTED, never relabel it PE_TTM. The PDF's explicit as-of date is required.
Only the first 10 calendar days of each month are probed for the monthly report.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import tempfile
import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/index-pit/hk"
AUDIT_PATH = OUT / "hsi-monthly-roundup-audit.json"
CSV_PATH = OUT / "hsi-monthly-roundup-values.csv"
MATRIX_PATH = ROOT / "data/index-valuation/valuation-monthly-partial.csv"
BASE_URL = "https://www.hsi.com.hk/content/dam/wpb/hsil/en_hk/monthly_roundup/content/"
START_MONTH = "2020-07"
END_MONTH = (datetime.now(timezone.utc).date().replace(day=1) - __import__("datetime").timedelta(days=1)).strftime("%Y-%m")

INDEX_SPECS = [
    ("Hang Seng", "Hang Seng Index"),
    ("Hang Seng TECH", "Hang Seng TECH Index"),
    ("Hang Seng China Enterprises", "Hang Seng China Enterprises Index"),
]
NUMBER = r"(?:[-—–]|[-+]?\d[\d,]*(?:\.\d+)?%?)"
ROW_PATTERNS = {
    asset: re.compile(re.escape(label) + r"\s+" + r"\s+".join([f"({NUMBER})"] * 6), re.I)
    for asset, label in INDEX_SPECS
}

def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()

def atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)

def months_between(start: str, end: str):
    y, m = map(int, start.split("-"))
    ey, em = map(int, end.split("-"))
    while (y, m) <= (ey, em):
        yield f"{y:04d}-{m:02d}"
        m += 1
        if m == 13:
            y, m = y + 1, 1

def parse_num(token: str):
    token = token.strip().replace(",", "")
    if token in {"-", "—", "–", ""}:
        return None
    token = token.rstrip("%")
    try:
        return float(token)
    except ValueError:
        return None

def parse_asof(all_text: str):
    patterns = [
        r"(?:all\s+information\s+as\s+at|information\s+as\s+at|data\s+as\s+at|as\s+at)\s+(\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4})",
        r"(?:as\s+of|data\s+as\s+of)\s+(\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4})",
    ]
    for pattern in patterns:
        m = re.search(pattern, all_text, re.I)
        if m:
            for fmt in ("%d %B %Y", "%d %b %Y"):
                try:
                    return datetime.strptime(m.group(1), fmt).date().isoformat()
                except ValueError:
                    pass
    return None

def parse_pdf(pdf_bytes: bytes, report_url: str, report_date: str, month: str):
    reader = PdfReader(io.BytesIO(pdf_bytes), strict=False)
    page_texts = []
    for page in reader.pages:
        try:
            page_texts.append(page.extract_text() or "")
        except Exception:
            page_texts.append("")
    all_text = "\n".join(page_texts)
    asof = parse_asof(all_text)
    rows = []
    matched_pages = {}
    for asset, label in INDEX_SPECS:
        match_info = None
        for page_no, page_text in enumerate(page_texts, start=1):
            normalized = re.sub(r"\s+", " ", page_text)
            if "PE Ratio" not in normalized and "PE Ratio (Times)" not in normalized:
                continue
            match = ROW_PATTERNS[asset].search(normalized)
            if match:
                values = [parse_num(x) for x in match.groups()]
                # The table columns are 1M, 3M, 12M, YTD, PE Ratio, Dividend Yield.
                pe, dividend = values[4], values[5]
                match_info = {"page": page_no, "tokens": list(match.groups()), "pe": pe, "dividend_yield": dividend}
                break
        if match_info:
            matched_pages[asset] = match_info
            if asof:
                if match_info["pe"] is not None:
                    rows.append({
                        "date": asof[:7], "observed_date": asof, "asset": asset,
                        "metric": "PE_REPORTED", "value": f'{match_info["pe"]:.10g}',
                        "report_date": report_date, "source_url": report_url,
                        "source_field": "Official Monthly Roundup table: PE Ratio (Times)",
                        "page": match_info["page"],
                    })
                if match_info["dividend_yield"] is not None:
                    rows.append({
                        "date": asof[:7], "observed_date": asof, "asset": asset,
                        "metric": "DIVIDEND_YIELD", "value": f'{match_info["dividend_yield"]:.10g}',
                        "report_date": report_date, "source_url": report_url,
                        "source_field": "Official Monthly Roundup table: Dividend Yield (%)",
                        "page": match_info["page"],
                    })
    return {
        "report_date": report_date, "as_of_date": asof, "source_url": report_url,
        "pdf_sha256": sha256(pdf_bytes), "pdf_bytes": len(pdf_bytes),
        "pages": len(reader.pages), "matched_pages": matched_pages, "rows": rows,
        "status": "OK" if rows and asof else "PARSE_GAP",
        "parse_note": None if rows and asof else "Could not identify at least one index row and explicit valuation as-of date; no observations admitted.",
    }

def fetch_month(month: str):
    y, m = map(int, month.split("-"))
    errors = []
    for day in range(1, 11):
        try:
            candidate = date(y, m, day)
        except ValueError:
            continue
        report_date = candidate.strftime("%Y%m%d")
        # Most reports use T000000, but older releases were published with
        # a non-midnight timestamp (e.g. 20210105T140100). Probe known
        # official suffix variants before declaring the month missing.
        for suffix in ("T000000", "T140100"):
            url = f"{BASE_URL}{report_date}{suffix}.pdf"
            req = Request(url, headers={
                "User-Agent": "Mozilla/5.0 (compatible; InvestmentLabResearch/1.1)",
                "Accept": "application/pdf,*/*",
            })
            try:
                with urlopen(req, timeout=12) as resp:
                    data = resp.read()
                if not data.startswith(b"%PDF"):
                    errors.append({"date": report_date, "suffix": suffix, "reason": "response is not PDF", "bytes": len(data)})
                    continue
                return parse_pdf(data, url, report_date, month)
            except HTTPError as exc:
                if exc.code not in (404, 403):
                    errors.append({"date": report_date, "suffix": suffix, "reason": f"HTTP {exc.code}"})
            except (URLError, TimeoutError, OSError) as exc:
                errors.append({"date": report_date, "suffix": suffix, "reason": type(exc).__name__})
    return {"status": "NO_REPORT_FOUND", "report_month": month, "errors": errors[:5]}

def write_values_csv(rows):
    fields = ["date", "observed_date", "asset", "metric", "value", "report_date", "source_url",
              "source_field", "page", "pdf_sha256"]
    target = io.StringIO(newline="")
    writer = csv.DictWriter(target, fieldnames=fields)
    writer.writeheader()
    writer.writerows(rows)
    content = target.getvalue().encode("utf-8")
    atomic_write(CSV_PATH, content)
    return sha256(content)

def merge_matrix(rows):
    if not MATRIX_PATH.exists():
        raise RuntimeError("Unified monthly valuation matrix does not exist")
    with MATRIX_PATH.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        fields = list(reader.fieldnames or [])
        existing = list(reader)
    required = ["date", "asset", "metric", "value", "observed_date", "source", "source_url",
                "source_field", "method", "frequency", "raw_file", "raw_file_sha256", "report_date", "page", "pdf_sha256"]
    for field in required:
        if field not in fields:
            fields.append(field)
    # Replace only observations previously produced by this official monthly-report source.
    existing = [
        r for r in existing
        if not (r.get("asset") in {x[0] for x in INDEX_SPECS}
                and r.get("metric") in {"PE_REPORTED", "DIVIDEND_YIELD"}
                and "Hang Seng Indexes Monthly Roundup" in (r.get("source") or ""))
    ]
    new = []
    for row in rows:
        new.append({
            **row,
            "source": "Hang Seng Indexes Monthly Roundup (official monthly PDF)",
            "method": "Official report's published PE Ratio (Times); source does not specify PE-TTM. Dividend yield as explicitly reported.",
            "frequency": "official_monthly_report",
            "raw_file": "Official PDF URL; byte-level SHA256 recorded in hsi-monthly-roundup-audit.json",
            "raw_file_sha256": row.get("pdf_sha256", ""),
        })
    combined = existing + new
    combined.sort(key=lambda x: (x.get("asset", ""), x.get("metric", ""), x.get("date", "")))
    tmp = MATRIX_PATH.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(combined)
    os.replace(tmp, MATRIX_PATH)
    return combined

def update_valuation_audit(combined, hsi_audit):
    path = ROOT / "data/index-valuation/valuation-source-audit.json"
    if not path.exists():
        return
    audit = json.loads(path.read_text(encoding="utf-8"))
    groups = {}
    for row in combined:
        groups.setdefault((row.get("asset", ""), row.get("metric", "")), []).append(row)
    audit.setdefault("supplemental_sources", {})["hsi_official_monthly_roundup"] = {
        "status": hsi_audit["status"],
        "reports_found": hsi_audit["reports_found"],
        "reports_expected": hsi_audit["reports_expected"],
        "rows": hsi_audit["rows"],
        "csv_file": hsi_audit["csv_file"],
        "csv_sha256": hsi_audit["csv_sha256"],
        "coverage": hsi_audit["coverage"],
        "method": hsi_audit["important_method_note"],
        "source_page": hsi_audit["source_page"],
    }
    latest = audit.setdefault("latest", {})
    for (asset, metric), items in groups.items():
        if asset not in {spec[0] for spec in INDEX_SPECS}:
            continue
        items.sort(key=lambda x: (x.get("date", ""), x.get("observed_date", "")))
        row = items[-1]
        latest[f"{asset}|{metric}"] = {
            "date": row.get("date"), "observed_date": row.get("observed_date"),
            "value": row.get("value"), "source": row.get("source"),
            "source_url": row.get("source_url"),
            "raw_file_sha256": row.get("raw_file_sha256"),
            "metric_definition": "PE_REPORTED is the provider's published PE Ratio (Times), not assumed to be PE-TTM."
                if metric == "PE_REPORTED" else "Dividend yield as reported by official monthly PDF.",
        }
    audit["coverage"]["assets_metrics"] = len(groups)
    audit["coverage"]["observations"] = len(combined)
    audit["coverage"]["start"] = min((r.get("date", "") for r in combined), default=None)
    audit["coverage"]["end"] = max((r.get("date", "") for r in combined), default=None)
    missing = set(audit.get("missing_index_metrics", []))
    for asset in ("Hang Seng TECH", "Hang Seng China Enterprises"):
        missing.add(f"{asset}|PE_TTM")
        missing.add(f"{asset}|PB")
    audit["missing_index_metrics"] = sorted(missing)
    limitation = "Hang Seng Indexes Monthly Roundup values are stored as PE_REPORTED; the official PDF does not label them PE-TTM. Coverage has explicit monthly gaps and no gap filling."
    audit.setdefault("limitations", [])
    if limitation not in audit["limitations"]:
        audit["limitations"].append(limitation)
    audit["generated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    path.write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")

def main():
    OUT.mkdir(parents=True, exist_ok=True)
    previous = {}
    if AUDIT_PATH.exists():
        try:
            previous = json.loads(AUDIT_PATH.read_text(encoding="utf-8"))
        except Exception:
            previous = {}
    previous_reports = previous.get("reports", {})
    reusable_months = {}
    for m, r in previous_reports.items():
        if r.get("status") == "OK" and r.get("as_of_date") and r.get("rows"):
            reusable_months[m] = r

    all_months = list(months_between(START_MONTH, END_MONTH))
    missing_months = [m for m in all_months if m not in reusable_months]
    fetched = {}
    with ThreadPoolExecutor(max_workers=6) as pool:
        futures = {pool.submit(fetch_month, month): month for month in missing_months}
        for future in as_completed(futures):
            month = futures[future]
            try:
                fetched[month] = future.result()
            except Exception as exc:
                fetched[month] = {"status": "ERROR", "report_month": month,
                                  "error": f"{type(exc).__name__}: {exc}"}

    reports = {**reusable_months, **fetched}
    rows = []
    for report in reports.values():
        if report.get("status") == "OK":
            rows.extend(report.get("rows", []))
    rows.sort(key=lambda x: (x["asset"], x["metric"], x["date"]))
    # Add the PDF hash to each row for traceability.
    report_by_url = {
        r.get("source_url"): r for r in reports.values() if r.get("source_url")
    }
    for row in rows:
        report = report_by_url.get(row.get("source_url"), {})
        row["pdf_sha256"] = report.get("pdf_sha256", "")

    csv_hash = write_values_csv(rows)
    by_asset = {}
    asof_start_month = "2020-06"  # first observed month-end is in the July 2020 report
    asof_end_month = (datetime.strptime(END_MONTH, "%Y-%m") - __import__("datetime").timedelta(days=1)).strftime("%Y-%m")
    expected_asof_months = list(months_between(asof_start_month, asof_end_month))
    for asset, _ in INDEX_SPECS:
        asset_rows = [r for r in rows if r["asset"] == asset and r["metric"] == "PE_REPORTED"]
        months = sorted(set(r["date"] for r in asset_rows))
        gaps = []
        for m in expected_asof_months:
            if m not in months:
                gaps.append(m)
        by_asset[asset] = {
            "pe_observations": len(asset_rows),
            "first_month": months[0] if months else None,
            "last_month": months[-1] if months else None,
            "missing_months_count": len(gaps),
            "missing_months_sample": gaps[:30],
            "continuous_monthly": bool(months) and not gaps,
        }
    successful = sum(1 for r in reports.values() if r.get("status") == "OK")
    audit = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": "Hang Seng Indexes Monthly Roundup official PDF",
        "source_page": "https://www.hsi.com.hk/en-hk/index-resources/index-reports/",
        "status": "OK" if successful == len(all_months) and successful else ("PARTIAL_GAPS" if successful else "ERROR"),
        "report_start_month": START_MONTH, "report_end_month": END_MONTH,
        "expected_asof_start_month": asof_start_month, "expected_asof_end_month": asof_end_month,
        "candidate_rule": "Monthly PDF URL uses YYYYMMDD plus known official time suffixes T000000/T140100; each month probes day 1 through day 10. A row is admitted only if the PDF contains an explicit as-of date and parseable index table row.",
        "metrics": ["PE_REPORTED", "DIVIDEND_YIELD"],
        "important_method_note": "Official report labels the metric PE Ratio (Times), not PE-TTM. Values remain PE_REPORTED and are not mixed with TTM or forward PE series.",
        "rights_note": "Official report PDFs are publicly accessible. Bulk redistribution rights are not separately asserted here; store report URL and PDF SHA256, not the PDFs themselves.",
        "reports_found": successful, "reports_expected": len(all_months),
        "rows": len(rows), "csv_sha256": csv_hash, "csv_file": "data/index-pit/hk/hsi-monthly-roundup-values.csv",
        "coverage": by_asset, "reports": reports,
    }
    AUDIT_PATH.write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    combined = merge_matrix(rows)
    update_valuation_audit(combined, audit)
    print(json.dumps({k: v for k, v in audit.items() if k != "reports"}, ensure_ascii=False, indent=2))
    if not rows:
        raise RuntimeError("No official Hang Seng monthly roundup valuation observations were parsed")

if __name__ == "__main__":
    main()
