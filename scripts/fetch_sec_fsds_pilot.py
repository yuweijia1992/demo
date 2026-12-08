#!/usr/bin/env python3
"""Pilot collector for SEC quarterly Financial Statement Data Sets (FSDS).

Downloads two pilot archives (first non-empty 2009Q2 and latest 2026Q3),
prefers SEC, uses a DoltHub CSV mirror for 2026Q3, and tries Wayback for 2009Q2,
filters to issuers already present in the earnings-event ledger, and writes a
compact, auditable as-filed extract. Raw ZIPs stay in the runner temp directory.
This is not a historical index-membership universe and does not capture custom
tags or all XBRL dimensions.
"""
from __future__ import annotations

import csv
import gzip
import hashlib
import io
import json
import os
import tempfile
import urllib.request
from urllib.parse import quote
from urllib.request import Request, urlopen
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVENTS = ROOT / "data/index-pit/us/earnings-announcements.csv.gz"
OUT = ROOT / "data/index-pit/us"
CSV_OUT = OUT / "sec-fsds-pilot.csv.gz"
AUDIT_OUT = OUT / "sec-fsds-pilot-audit.json"
CONTACT = os.environ.get("SEC_CONTACT_EMAIL", "").strip()
USER_AGENT = (
    f"InvestmentLabResearch/1.2 {CONTACT} (+https://github.com/yuweijia1992/demo)"
    if CONTACT else
    "InvestmentLabResearch/1.2 (+https://github.com/yuweijia1992/demo; public research dataset)"
)
ARCHIVES = [
    {"period": "2009Q2", "url": "https://www.sec.gov/files/dera/data/financial-statement-data-sets/2009q2.zip"},
    {"period": "2026Q3", "url": "https://www.sec.gov/files/dera/data/financial-statement-data-sets/2026q3.zip", "mirror_url": "https://www.dolthub.com/csv/timsehn/sec-fsds-2026q3/main"},
]
# Standard face-statement tags only; exact source tags are retained in output.
TAG_TO_METRIC = {
    "RevenueFromContractWithCustomerExcludingAssessedTax": "Revenue",
    "Revenues": "Revenue", "SalesRevenueNet": "Revenue",
    "SalesRevenueGoodsNet": "Revenue", "SalesRevenueServicesNet": "Revenue",
    "NetIncomeLoss": "NetIncome", "ProfitLoss": "NetIncome",
    "OperatingIncomeLoss": "OperatingIncome",
    "EarningsPerShareBasic": "EPSBasic", "EarningsPerShareDiluted": "EPSDiluted",
    "WeightedAverageNumberOfSharesOutstandingBasic": "SharesBasic",
    "WeightedAverageNumberOfDilutedSharesOutstanding": "SharesDiluted",
    "WeightedAverageNumberOfSharesOutstandingDiluted": "SharesDiluted",
    "StockholdersEquity": "Equity", "Assets": "Assets",
    "NetCashProvidedByUsedInOperatingActivities": "OperatingCashFlow",
    "CashAndCashEquivalentsAtCarryingValue": "Cash",
    "LongTermDebtCurrent": "LongTermDebt", "LongTermDebtNoncurrent": "LongTermDebt",
    "LongTermDebt": "LongTermDebt", "ShortTermBorrowings": "ShortTermBorrowings",
    "PaymentsOfDividendsCommonStock": "Dividends",
}
FIELDS = [
    "archive_period", "cik", "company_name_as_published", "sic",
    "accession_id", "form_type", "filing_date", "report_period_end", "fact_date",
    "fiscal_year", "fiscal_period", "tag", "version", "metric",
    "unit", "duration_quarters", "co_registrant", "value",
    "segments_present", "source_url", "source_archive_sha256",
]

def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()

def issuer_ciks() -> set[str]:
    if not EVENTS.exists():
        raise RuntimeError(f"Missing issuer event ledger: {EVENTS}")
    ciks = set()
    with gzip.open(EVENTS, "rt", encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            cik = str(row.get("cik", "")).strip()
            if cik and cik.strip("0"):
                ciks.add(cik.zfill(10))
    return ciks

def download(url: str, dest: Path) -> tuple[str, int]:
    req = urllib.request.Request(url, headers={
        "User-Agent": USER_AGENT,
        "Accept": "application/zip,application/octet-stream;q=0.9,*/*;q=0.8",
    })
    h = hashlib.sha256()
    size = 0
    with urllib.request.urlopen(req, timeout=180) as response, dest.open("wb") as out:
        while True:
            block = response.read(1024 * 1024)
            if not block:
                break
            out.write(block)
            h.update(block)
            size += len(block)
    if size < 1000:
        raise RuntimeError(f"Unexpectedly small SEC archive ({size} bytes): {url}")
    return h.hexdigest(), size


def wayback_capture_url(original_url: str) -> tuple[str | None, str]:
    """Find the first successful archived ZIP capture for a SEC quarterly file."""
    cdx = "https://web.archive.org/cdx/search/cdx?url=" + quote(original_url, safe="") + "&output=json&filter=statuscode:200&filter=mimetype:application/zip&collapse=digest"
    try:
        payload = urlopen(Request(cdx, headers={"User-Agent": USER_AGENT}), timeout=45).read().decode("utf-8")
        records = json.loads(payload)
        captures = [row for row in records[1:] if len(row) >= 3 and str(row[1]).isdigit()]
        if not captures:
            return None, "No successful application/zip capture found in Wayback CDX"
        timestamp = captures[0][1]
        return f"https://web.archive.org/web/{timestamp}id_/{original_url}", ""
    except Exception as exc:
        return None, f"{type(exc).__name__}: {exc}"

def read_table(zf: zipfile.ZipFile, suffix: str) -> list[dict[str, str]]:
    stem = suffix.lower().removesuffix(".txt").removesuffix(".csv")
    name = next((n for n in zf.namelist() if Path(n).name.lower() in (stem + ".txt", stem + ".csv")), None)
    if not name:
        raise RuntimeError(f"Archive is missing {stem}.txt/.csv: {zf.namelist()}")
    delimiter = "\t" if name.lower().endswith(".txt") else ","
    with zf.open(name) as raw:
        text = io.TextIOWrapper(raw, encoding="utf-8-sig", newline="")
        return list(csv.DictReader(text, delimiter=delimiter))

def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    ciks = issuer_ciks()
    all_rows: list[dict[str, str]] = []
    archive_audits = []
    errors = []
    with tempfile.TemporaryDirectory(prefix="sec-fsds-pilot-") as tmp:
        for item in ARCHIVES:
            archive_path = Path(tmp) / f"{item['period']}.zip"
            source_url = item["url"]
            source_type = "SEC_OFFICIAL"
            primary_download_error = ""
            mirror_download_error = ""
            try:
                try:
                    digest, size = download(item["url"], archive_path)
                except Exception as primary_error:
                    primary_download_error = f"{type(primary_error).__name__}: {primary_error}"
                    mirror_url = item.get("mirror_url")
                    if mirror_url:
                        source_url = mirror_url
                        source_type = "DOLTHUB_MIRROR"
                        digest, size = download(mirror_url, archive_path)
                    else:
                        mirror_url, mirror_lookup_error = wayback_capture_url(item["url"])
                        if not mirror_url:
                            raise RuntimeError(f"SEC direct download failed; Wayback lookup failed: {mirror_lookup_error}")
                        source_url = mirror_url
                        source_type = "WAYBACK_MIRROR"
                        try:
                            digest, size = download(mirror_url, archive_path)
                        except Exception as mirror_error:
                            mirror_download_error = f"{type(mirror_error).__name__}: {mirror_error}"
                            raise
                with zipfile.ZipFile(archive_path) as zf:
                    sub = read_table(zf, "sub.txt")
                    selected = {}
                    for row in sub:
                        cik = str(row.get("cik", "")).strip().zfill(10)
                        if cik in ciks:
                            adsh = str(row.get("adsh", "")).strip()
                            if adsh:
                                selected[adsh] = row
                    if not selected:
                        raise RuntimeError("No SUB filings matched the 808-issuer event-ledger universe")
                    num_name = next((n for n in zf.namelist() if Path(n).name.lower() in ("num.txt", "num.csv")), None)
                    if not num_name:
                        raise RuntimeError("Archive is missing num.txt/num.csv")
                    num_delimiter = "\t" if num_name.lower().endswith(".txt") else ","
                    extracted = 0
                    with zf.open(num_name) as raw:
                        reader = csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig", newline=""), delimiter=num_delimiter)
                        for nrow in reader:
                            adsh = str(nrow.get("adsh", "")).strip()
                            subrow = selected.get(adsh)
                            tag = str(nrow.get("tag", "")).strip()
                            metric = TAG_TO_METRIC.get(tag)
                            if not subrow or not metric:
                                continue
                            all_rows.append({
                                "archive_period": item["period"],
                                "cik": str(subrow.get("cik", "")).strip().zfill(10),
                                "company_name_as_published": str(subrow.get("name", "")).strip(),
                                "sic": str(subrow.get("sic", "")).strip(),
                                "accession_id": adsh,
                                "form_type": str(subrow.get("form", "")).strip(),
                                "filing_date": str(subrow.get("filed", "")).strip(),
                                "report_period_end": str(subrow.get("period", "")).strip(),
                                "fact_date": str(nrow.get("ddate", "")).strip(),
                                "fiscal_year": str(subrow.get("fy", "")).strip(),
                                "fiscal_period": str(subrow.get("fp", "")).strip(),
                                "tag": tag,
                                "version": str(nrow.get("version", "")).strip(),
                                "metric": metric,
                                "unit": str(nrow.get("uom", "")).strip(),
                                "duration_quarters": str(nrow.get("qtrs", "")).strip(),
                                "co_registrant": str(nrow.get("coreg", "")).strip(),
                                "value": str(nrow.get("value", "")).strip(),
                                "segments_present": str(nrow.get("segments", "")).strip(),
                                "source_url": source_url,
                                "source_archive_sha256": digest,
                            })
                            extracted += 1
                archive_audits.append({
                    "period": item["period"], "url": source_url,
                    "official_url": item["url"], "source_type": source_type,
                    "primary_download_error": primary_download_error,
                    "mirror_download_error": mirror_download_error,
                    "archive_sha256": digest, "archive_bytes": size,
                    "sub_rows_total": len(sub), "matched_filings": len(selected),
                    "selected_standard_tag_rows": extracted,
                    "status": "PASS_ARCHIVE_AND_FILTER",
                })
            except Exception as exc:
                errors.append({"period": item["period"], "url": item["url"], "error": f"{type(exc).__name__}: {exc}"})
                archive_audits.append({
                    "period": item["period"], "url": source_url,
                    "official_url": item["url"], "source_type": source_type,
                    "status": "FAIL", "error": f"{type(exc).__name__}: {exc}",
                })

    all_rows.sort(key=lambda r: (r["cik"], r["filing_date"], r["accession_id"], r["fact_date"], r["tag"], r["version"], r["unit"], r["duration_quarters"], r["segments_present"]))
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=FIELDS)
    writer.writeheader()
    writer.writerows(all_rows)
    raw_csv = output.getvalue().encode("utf-8")
    compressed = gzip.compress(raw_csv, compresslevel=9, mtime=0)
    CSV_OUT.write_bytes(compressed)
    unique_keys = {(r["cik"], r["accession_id"], r["fact_date"], r["tag"], r["version"], r["unit"], r["duration_quarters"], r["co_registrant"], r["segments_present"]) for r in all_rows}
    audit = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": "US SEC DERA Financial Statement Data Sets (quarterly ZIP; as-filed primary-statement numeric facts)",
        "source_landing_page": "https://www.sec.gov/data-research/sec-markets-data/financial-statement-data-sets",
        "status": "PASS_PILOT" if len(archive_audits) == len(ARCHIVES) and not errors and all_rows else "PARTIAL" if all_rows else "BLOCKED_OR_FAILED",
        "issuer_universe": "CIKs present in Quant500 8-K event ledger; not a historical index membership universe",
        "issuer_ciks_in_universe": len(ciks),
        "archive_audits": archive_audits,
        "archives_passed": sum(1 for a in archive_audits if a.get("status") == "PASS_ARCHIVE_AND_FILTER"),
        "archives_expected": len(ARCHIVES),
        "rows": len(all_rows),
        "unique_fact_keys": len(unique_keys),
        "duplicate_fact_keys": len(all_rows) - len(unique_keys),
        "metrics": {m: sum(1 for r in all_rows if r["metric"] == m) for m in sorted({r["metric"] for r in all_rows})},
        "output_file": "data/index-pit/us/sec-fsds-pilot.csv.gz",
        "output_sha256": hashlib.sha256(compressed).hexdigest(),
        "limitations": [
            "Pilot uses only 2009Q2 and 2026Q3 archives; it is not a complete quarterly history.",
            "2009Q1 is intentionally excluded because SEC documentation says it contains headers only and no filing rows.",
            "When SEC direct download is blocked, the 2026Q3 archive may be sourced from the DoltHub mirror; mirror provenance is explicitly recorded and is not labeled as a direct SEC download.",
            "Only selected standard US-GAAP tags are extracted; custom tags and all presentation contexts are not modeled. Fact date (ddate), taxonomy version, duration, co-registrant and segments are preserved in the extract and duplicate key.",
            "The archive's filed date is date-only. It is not an exact public-release timestamp.",
            "The archive is as-filed, but this pilot does not yet resolve later amendments, comparative periods, or first-publication availability at the fact level.",
            "The issuer universe is the 8-K event-ledger CIK set, not historical S&P 500 membership.",
            "Raw ZIP files are hashed and discarded after extraction; they are not committed to Git history.",
            "SEC cautions that extracted datasets can contain errors and are not a substitute for the underlying filing."
        ],
        "errors": errors,
    }
    AUDIT_OUT.write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(audit, ensure_ascii=False, indent=2))
    if not all_rows:
        raise RuntimeError("SEC FSDS pilot produced no rows; inspect audit for source/access failure")

if __name__ == "__main__":
    main()
