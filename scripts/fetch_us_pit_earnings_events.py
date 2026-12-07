#!/usr/bin/env python3
"""Build a reproducible US issuer earnings-announcement event ledger.

Source: Quant500's SEC-filing-derived CSV, labelled CC0 1.0 by its publisher.
The dataset is an event universe, not a historical S&P 500 membership file.
The EDGAR acceptance time/session fields remain provisional, as documented
by the source publisher; announcement_date and SEC accession are the primary
event anchors.
"""
from __future__ import annotations

import csv
import gzip
import hashlib
import io
import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/index-pit/us"
RAW_URL = "https://quant500.com/api/descarga/anuncios.csv"
SOURCE_PAGE = "https://quant500.com/data"
RAW_REL = "data/index-pit/us/raw/quant500_earnings_announcements.csv.gz"
EVENT_REL = "data/index-pit/us/earnings-announcements.csv.gz"
AUDIT_PATH = OUT / "earnings-events-audit.json"

EXTRA = ["source_name", "source_license", "source_url"]

def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()

def atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix=path.name + ".", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)

def parse_source(raw: bytes):
    text = raw.decode("utf-8-sig", "replace")
    lines = text.splitlines()
    header_index = None
    for i, line in enumerate(lines[:100]):
        parts = next(csv.reader([line]))
        lowered = {x.strip().lower() for x in parts}
        if {"cik", "announcement_date", "accession", "filing_date"}.issubset(lowered):
            header_index = i
            break
    if header_index is None:
        raise RuntimeError("Could not find expected CSV header (cik, announcement_date, accession, filing_date)")
    reader = csv.DictReader(io.StringIO("\n".join(lines[header_index:])))
    fieldnames = reader.fieldnames or []
    required = {"cik", "ticker", "company", "announcement_date", "filing_date", "accession", "form", "sec_url"}
    missing = sorted(required - set(fieldnames))
    if missing:
        raise RuntimeError(f"Source schema missing required fields: {missing}; actual={fieldnames}")
    rows = list(reader)
    if len(rows) < 30000:
        raise RuntimeError(f"Source appears truncated: only {len(rows)} data rows")
    return fieldnames, rows, lines[:header_index]

def main():
    OUT.mkdir(parents=True, exist_ok=True)
    audit = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source_url": RAW_URL, "source_page": SOURCE_PAGE,
        "publisher_license": "CC0 1.0", "status": "ERROR",
    }
    try:
        req = Request(RAW_URL, headers={
            "User-Agent": "InvestmentLabResearch/1.0 (public dataset ingestion; contact: research@example.invalid)",
            "Accept": "text/csv,*/*",
        })
        with urlopen(req, timeout=90) as response:
            raw = response.read()
        if len(raw) < 2_000_000:
            raise RuntimeError(f"Source payload too small to be complete: {len(raw)} bytes")
        fieldnames, rows, comments = parse_source(raw)
        accessions = [r.get("accession", "").strip() for r in rows]
        unique_accessions = len(set(accessions))
        if unique_accessions != len(accessions):
            raise RuntimeError(f"Duplicate accession numbers: rows={len(rows)}, unique={unique_accessions}")
        dates = []
        ciks = set()
        uncertain = 0
        for row in rows:
            ann = row.get("announcement_date", "").strip()
            filing = row.get("filing_date", "").strip()
            datetime.strptime(ann, "%Y-%m-%d")
            datetime.strptime(filing, "%Y-%m-%d")
            ciks.add(row.get("cik", "").strip().zfill(10))
            dates.append(ann)
            uncertain += row.get("date_uncertain", "").strip().lower() == "yes"
        if min(dates) > "2003-05-01":
            raise RuntimeError(f"Unexpectedly short event coverage: earliest={min(dates)}")
        # Save exact source bytes and a normalized compressed copy, deterministically.
        source_hash = sha256(raw)
        raw_gz = gzip.compress(raw, compresslevel=9, mtime=0)
        atomic_write(ROOT / RAW_REL, raw_gz)
        output_fields = list(fieldnames) + EXTRA
        output = io.StringIO(newline="")
        writer = csv.DictWriter(output, fieldnames=output_fields, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            enriched = dict(row)
            enriched.update({
                "source_name": "Quant500 SEC 8-K Item 2.02 earnings announcement ledger",
                "source_license": "CC0 1.0",
                "source_url": RAW_URL,
            })
            writer.writerow(enriched)
        normalized = output.getvalue().encode("utf-8")
        atomic_write(ROOT / EVENT_REL, gzip.compress(normalized, compresslevel=9, mtime=0))
        audit.update({
            "status": "OK",
            "rows": len(rows), "unique_accessions": unique_accessions,
            "unique_ciks": len(ciks), "first_announcement_date": min(dates),
            "last_announcement_date": max(dates),
            "uncertain_announcement_dates": uncertain,
            "source_bytes": len(raw), "source_sha256": source_hash,
            "raw_file": RAW_REL, "normalized_file": EVENT_REL,
            "normalized_sha256": sha256(normalized),
            "source_header": fieldnames, "leading_comment_lines": comments[:15],
            "field_quality_note": "announcement_date and SEC accession are primary anchors. time_et/session are provisional EDGAR-processing bounds; date_uncertain=yes must be retained as a QA flag.",
            "scope_note": "This is an issuer event ledger from a publisher-described S&P 500 research universe. It is NOT proof that every issuer was an S&P 500 constituent on each event date. Join CIK/security identifiers to a separately verified point-in-time membership table before index-level analysis.",
        })
    except Exception as exc:
        audit["error"] = f"{type(exc).__name__}: {exc}"
    AUDIT_PATH.write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(audit, ensure_ascii=False, indent=2))
    if audit["status"] != "OK":
        raise RuntimeError(audit["error"])

if __name__ == "__main__":
    main()
