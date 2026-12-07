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

def normalize_field(name):
    value = str(name or "").replace("\ufeff", "").strip().strip('"').strip("'").lower()
    value = value.lstrip("#").strip().replace(" ", "_").replace("-", "_")
    aliases = {
        "announcementdate": "announcement_date",
        "announcement": "announcement_date",
        "filingdate": "filing_date",
        "filed_date": "filing_date",
        "accession_number": "accession",
        "accessionnumber": "accession",
        "sec_filing_url": "sec_url",
        "filing_url": "sec_url",
        "url": "sec_url",
        "symbol": "ticker",
        "issuer_name": "company",
        "form_type": "form",
    }
    return aliases.get(value, value)

def parse_source(raw: bytes):
    text = raw.decode("utf-8-sig", "replace")
    lines = text.splitlines()
    header_index = None
    delimiter = ","
    expected = {"cik", "announcement_date", "accession", "filing_date"}
    for i, line in enumerate(lines[:500]):
        for candidate_delimiter in (",", ";", "\t", "|"):
            try:
                parts = next(csv.reader([line], delimiter=candidate_delimiter))
            except Exception:
                continue
            lowered = {normalize_field(x) for x in parts}
            if expected.issubset(lowered):
                header_index, delimiter = i, candidate_delimiter
                break
        if header_index is not None:
            break
    if header_index is None:
        preview = "\n".join(lines[:12])[:2500]
        raise RuntimeError("Could not find CSV header; first_lines=" + repr(preview))
    reader = csv.DictReader(io.StringIO("\n".join(lines[header_index:])), delimiter=delimiter)
    original_fields = reader.fieldnames or []
    field_map = {field: normalize_field(field) for field in original_fields if field is not None}
    rows = []
    for original in reader:
        row = {field_map.get(k, normalize_field(k)): v for k, v in original.items() if k is not None}
        rows.append(row)
    fieldnames = list(dict.fromkeys(field_map.values()))
    required = {"cik", "ticker", "company", "announcement_date", "filing_date", "accession", "form", "sec_url"}
    missing = sorted(required - set(fieldnames))
    if missing:
        raise RuntimeError(f"Source schema missing required fields: {missing}; actual={fieldnames}; preview=" + repr(lines[:8]))
    if len(rows) < 30000:
        raise RuntimeError(f"Source appears truncated: only {len(rows)} data rows")
    return fieldnames, rows, lines[:header_index], delimiter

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
        source_hash = sha256(raw)
        raw_gz = gzip.compress(raw, compresslevel=9, mtime=0)
        atomic_write(ROOT / RAW_REL, raw_gz)
        audit["source_sha256"] = source_hash
        audit["raw_file"] = RAW_REL
        fieldnames, rows, comments, delimiter = parse_source(raw)
        audit["delimiter"] = repr(delimiter)
        accessions = [r.get("accession", "").strip() for r in rows]
        accession_groups = {}
        issuer_event_keys = set()
        accession_url_mismatches = []
        for row in rows:
            accession = row.get("accession", "").strip()
            cik = row.get("cik", "").strip().zfill(10)
            accession_groups.setdefault(accession, set()).add(cik)
            issuer_event_keys.add((cik, accession))
            sec_url = row.get("sec_url", "").strip()
            if accession and sec_url and accession.lower() not in sec_url.lower():
                accession_url_mismatches.append({
                    "cik": cik, "ticker": row.get("ticker", ""),
                    "accession": accession, "sec_url": sec_url,
                })
        multi_cik_accessions = {
            accession: sorted(ciks) for accession, ciks in accession_groups.items()
            if len(ciks) > 1
        }
        audit["duplicate_qa"] = {
            "source_rows": len(rows),
            "unique_accessions": len(accession_groups),
            "unique_cik_accession_keys": len(issuer_event_keys),
            "multi_cik_accession_groups": len(multi_cik_accessions),
            "multi_cik_accession_examples": [
                {"accession": acc, "ciks": ciks}
                for acc, ciks in list(multi_cik_accessions.items())[:12]
            ],
            "accession_url_mismatch_rows": len(accession_url_mismatches),
            "accession_url_mismatch_examples": accession_url_mismatches[:12],
            "deduplicated_rows": 0,
            "key_definition": "CIK + accession; raw issuer rows are preserved because an accession may be associated with more than one issuer in the publisher dataset.",
        }
        # The source may map a single filing accession to more than one CIK.
        # Retain all issuer rows and use the composite CIK/accession event key.
        # Repeated composite keys are the actual duplicate condition.
        if len(issuer_event_keys) != len(rows):
            seen = set()
            repeats = []
            for row in rows:
                key = (row.get("cik", "").strip().zfill(10), row.get("accession", "").strip())
                if key in seen and len(repeats) < 12:
                    repeats.append({"cik": key[0], "accession": key[1], "ticker": row.get("ticker", "")})
                seen.add(key)
            raise RuntimeError(
                f"Repeated CIK+accession event keys: rows={len(rows)}, unique={len(issuer_event_keys)}, sample={repeats}"
            )
        unique_accessions = len(accession_groups)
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
        output_fields = ["event_id"] + list(fieldnames) + EXTRA
        output = io.StringIO(newline="")
        writer = csv.DictWriter(output, fieldnames=output_fields, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            enriched = dict(row)
            enriched["event_id"] = row.get("cik", "").strip().zfill(10) + "|" + row.get("accession", "").strip()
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
            "unique_cik_accession_events": len(issuer_event_keys),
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
