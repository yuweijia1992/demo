#!/usr/bin/env python3
"""Collect point-in-time issuer XBRL facts for the US earnings-event issuer universe.

Company Facts observations retain the SEC filed date, accession, form,
fiscal year/period and period start/end. The date-only filed field is used as
a conservative availability date; it is NOT a verified intraday release time.
The first implementation collects a curated set of audited US-GAAP concepts,
not every custom tag or every historical index constituent.
"""
from __future__ import annotations

import csv
import gzip
import hashlib
import io
import json
import os
import random
import tempfile
import time
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
EVENTS = ROOT / "data/index-pit/us/earnings-announcements.csv.gz"
OUT = ROOT / "data/index-pit/us"
CSV_PATH = OUT / "financial-facts-pit.csv.gz"
AUDIT_PATH = OUT / "financial-facts-pit-audit.json"
META_PATH = OUT / "companyfacts-source-metadata.json"
SEC_BASE = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"
SEC_CONTACT_EMAIL = os.environ.get("SEC_CONTACT_EMAIL", "").strip()
USER_AGENT = (
    f"InvestmentLabResearch/1.1 {SEC_CONTACT_EMAIL} (+https://github.com/yuweijia1992/demo)"
    if SEC_CONTACT_EMAIL
    else "InvestmentLabResearch/1.1 (+https://github.com/yuweijia1992/demo)"
)
MAX_WORKERS = 4
_REQUEST_LOCK = threading.Lock()
_LAST_REQUEST_MONO = 0.0
SEC_MIN_INTERVAL_SECONDS = 0.13
CONCEPTS = {
    "Revenue": ["RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues",
                "SalesRevenueNet", "SalesRevenueGoodsNet", "SalesRevenueServicesNet"],
    "NetIncome": ["NetIncomeLoss", "ProfitLoss"],
    "OperatingIncome": ["OperatingIncomeLoss"],
    "EPSBasic": ["EarningsPerShareBasic"],
    "EPSDiluted": ["EarningsPerShareDiluted"],
    "SharesBasic": ["WeightedAverageNumberOfSharesOutstandingBasic"],
    "SharesDiluted": ["WeightedAverageNumberOfDilutedSharesOutstanding",
                      "WeightedAverageNumberOfSharesOutstandingDiluted"],
    "Equity": ["StockholdersEquity"],
    "Assets": ["Assets"],
    "OperatingCashFlow": ["NetCashProvidedByUsedInOperatingActivities"],
    "Cash": ["CashAndCashEquivalentsAtCarryingValue"],
    "LongTermDebt": ["LongTermDebtCurrent", "LongTermDebtNoncurrent", "LongTermDebt"],
    "ShortTermBorrowings": ["ShortTermBorrowings"],
    "Dividends": ["PaymentsOfDividendsCommonStock"],
}
FIELDS = [
    "cik", "security_ticker_as_published", "company_name_as_published",
    "metric", "taxonomy", "concept", "value", "unit",
    "report_period_start", "report_period_end", "fiscal_year", "fiscal_period",
    "announcement_date", "announcement_time_local", "announcement_session", "announcement_date_uncertain", "announcement_event_form", "announcement_event_url", "available_at_date", "availability_precision",
    "filing_date", "accession_id", "form_type", "frame",
    "filing_url", "source_url", "source_sha256", "qa_flags",
]

def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()

def write_atomic(path: Path, data: bytes):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)

def load_issuers():
    if not EVENTS.exists():
        raise RuntimeError("Earnings announcement event ledger is missing")
    issuers = {}
    event_map = {}
    with gzip.open(EVENTS, "rt", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            cik = str(row.get("cik", "")).strip().zfill(10)
            accession = str(row.get("accession", "")).strip()
            if not cik.strip("0") or not accession:
                continue
            item = issuers.setdefault(cik, {
                "cik": cik, "tickers": set(), "companies": set(),
                "first_event": None, "last_event": None,
            })
            if row.get("ticker"):
                item["tickers"].add(row["ticker"].strip())
            if row.get("company"):
                item["companies"].add(row["company"].strip())
            d = row.get("announcement_date", "")
            if d:
                item["first_event"] = min(item["first_event"], d) if item["first_event"] else d
                item["last_event"] = max(item["last_event"], d) if item["last_event"] else d
            event_map[(cik, accession)] = {
                "announcement_date": row.get("announcement_date", ""),
                "announcement_time_local": row.get("time_et", ""),
                "announcement_session": row.get("session", ""),
                "announcement_date_uncertain": row.get("date_uncertain", ""),
                "announcement_event_form": row.get("form", ""),
                "announcement_event_url": row.get("sec_url", ""),
            }
    return issuers, event_map

def fetch_companyfacts(cik):
    global _LAST_REQUEST_MONO
    # SEC fair-access policy caps a client at 10 requests/second. Keep a
    # global throttle across the worker pool to stay below that limit.
    with _REQUEST_LOCK:
        now = time.monotonic()
        wait = SEC_MIN_INTERVAL_SECONDS - (now - _LAST_REQUEST_MONO)
        if wait > 0:
            time.sleep(wait)
        _LAST_REQUEST_MONO = time.monotonic()
    url = SEC_BASE.format(cik=cik)
    req = Request(url, headers={
        "User-Agent": USER_AGENT,
        "Accept": "application/json",
    })
    last_error = None
    for attempt in range(5):
        try:
            with urlopen(req, timeout=40) as response:
                raw = response.read()
            payload = json.loads(raw.decode("utf-8"))
            return cik, url, raw, payload, None
        except HTTPError as exc:
            last_error = f"HTTP {exc.code}"
            # A 403 usually means the SEC has not accepted the declared
            # User-Agent or has denied the request; retrying will not fix it.
            # Retry only transient throttling/server responses.
            if exc.code not in (408, 429, 500, 502, 503, 504):
                break
        except (URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
            last_error = f"{type(exc).__name__}: {exc}"
        time.sleep(min(12, (2 ** attempt) + random.random()))
    return cik, url, None, None, last_error

def extract_facts(cik, issuer, event_map, url, raw, payload):
    facts = payload.get("facts", {}).get("us-gaap", {})
    reverse = {}
    for metric, concepts in CONCEPTS.items():
        for concept in concepts:
            reverse.setdefault(concept, metric)
    rows, observed_tags = [], {}
    seen = set()
    for concept, metric in reverse.items():
        fact = facts.get(concept)
        if not fact:
            continue
        observed_tags[concept] = 0
        units = fact.get("units", {})
        for unit, observations in units.items():
            for obs in observations:
                filed = str(obs.get("filed", "")).strip()
                end = str(obs.get("end", "")).strip()
                start = str(obs.get("start", "")).strip()
                accn = str(obs.get("accn", "")).strip()
                form = str(obs.get("form", "")).strip()
                try:
                    value = float(obs.get("val"))
                except (TypeError, ValueError):
                    continue
                if not filed or not end or not accn:
                    continue
                key = (concept, unit, start, end, filed, accn, form, str(obs.get("fy", "")), str(obs.get("fp", "")))
                if key in seen:
                    continue
                seen.add(key)
                observed_tags[concept] += 1
                accession_nodash = accn.replace("-", "")
                filing_url = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accession_nodash}/{accn}-index.htm"
                qa = []
                if len(filed) == 10:
                    qa.append("DATE_ONLY_AVAILABILITY")
                if not start and metric not in {"EPSBasic", "EPSDiluted", "SharesBasic", "SharesDiluted", "Equity", "Assets", "Cash"}:
                    qa.append("INSTANT_FACT_OR_MISSING_START")
                if form not in {"10-K", "10-Q", "20-F", "40-F", "6-K"}:
                    qa.append("NON_STANDARD_PERIOD_FORM")
                event = event_map.get((cik, accn), {})
                rows.append({
                    "cik": cik,
                    "security_ticker_as_published": ";".join(sorted(issuer["tickers"])),
                    "company_name_as_published": ";".join(sorted(issuer["companies"])),
                    "metric": metric, "taxonomy": "us-gaap", "concept": concept,
                    "value": format(value, ".12g"), "unit": unit,
                    "report_period_start": start, "report_period_end": end,
                    "fiscal_year": obs.get("fy", ""), "fiscal_period": obs.get("fp", ""),
                    "announcement_date": event.get("announcement_date", ""),
                    "announcement_time_local": event.get("announcement_time_local", ""),
                    "announcement_session": event.get("announcement_session", ""),
                    "announcement_date_uncertain": event.get("announcement_date_uncertain", ""),
                    "announcement_event_form": event.get("announcement_event_form", ""),
                    "announcement_event_url": event.get("announcement_event_url", ""),
                    "available_at_date": filed,
                    "availability_precision": "date_only_SEC_filed; release time not verified",
                    "filing_date": filed, "accession_id": accn, "form_type": form,
                    "frame": obs.get("frame", ""), "filing_url": filing_url,
                    "source_url": url, "source_sha256": sha256(raw),
                    "qa_flags": "|".join(qa),
                })
    return rows, observed_tags

def main():
    OUT.mkdir(parents=True, exist_ok=True)
    started = datetime.now(timezone.utc)
    issuers, event_map = load_issuers()
    if not SEC_CONTACT_EMAIL:
        audit = {
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "source": "SEC EDGAR Company Facts API; us-gaap standard taxonomy only",
            "source_docs": "https://www.sec.gov/edgar/sec-api-documentation",
            "status": "BLOCKED_CONTACT_NOT_CONFIGURED",
            "issuers_requested": len(issuers), "issuers_fetched": 0,
            "issuers_with_errors": 0, "facts_rows": 0,
            "error": "SEC_CONTACT_EMAIL is not configured. The previous attempt returned HTTP 403 for all 808 CIKs. No requests were sent in this run.",
            "availability_rule": "When enabled, SEC filed date is date-only conservative availability; exact intraday release time is not inferred.",
            "required_configuration": "Add a non-personal project contact email as GitHub Actions repository secret SEC_CONTACT_EMAIL, then rerun the public valuation history workflow.",
        }
        AUDIT_PATH.write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(audit, ensure_ascii=False, indent=2))
        return
    results, errors = {}, {}
    rows, metadata = [], []
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        futures = {pool.submit(fetch_companyfacts, cik): cik for cik in issuers}
        for future in as_completed(futures):
            cik = futures[future]
            try:
                result = future.result()
            except Exception as exc:
                errors[cik] = f"{type(exc).__name__}: {exc}"
                continue
            cik, url, raw, payload, error = result
            if error or raw is None:
                errors[cik] = error or "No source response"
                continue
            issuer_rows, tags = extract_facts(cik, issuers[cik], event_map, url, raw, payload)
            rows.extend(issuer_rows)
            metadata.append({
                "cik": cik, "name_sec": payload.get("entityName"),
                "source_url": url, "http_payload_sha256": sha256(raw),
                "source_bytes": len(raw), "facts_rows_extracted": len(issuer_rows),
                "concept_counts": tags,
                "event_coverage_first": issuers[cik]["first_event"],
                "event_coverage_last": issuers[cik]["last_event"],
            })
            results[cik] = len(issuer_rows)
    rows.sort(key=lambda r: (r["cik"], r["metric"], r["report_period_end"], r["available_at_date"], r["accession_id"], r["concept"]))
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=FIELDS)
    writer.writeheader()
    writer.writerows(rows)
    normalized = output.getvalue().encode("utf-8")
    compressed = gzip.compress(normalized, compresslevel=9, mtime=0)
    write_atomic(CSV_PATH, compressed)
    metadata.sort(key=lambda x: x["cik"])
    metadata_bytes = json.dumps(metadata, ensure_ascii=False, indent=2).encode("utf-8")
    write_atomic(META_PATH, metadata_bytes)
    keys = [(r["cik"], r["accession_id"], r["taxonomy"], r["concept"],
             r["unit"], r["report_period_start"], r["report_period_end"],
             r["fiscal_year"], r["fiscal_period"]) for r in rows]
    duplicate_count = len(keys) - len(set(keys))
    metrics = {}
    for row in rows:
        metrics[row["metric"]] = metrics.get(row["metric"], 0) + 1
    audit = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "started_at": started.isoformat(timespec="seconds"),
        "source": "SEC EDGAR Company Facts API; us-gaap standard taxonomy only",
        "source_docs": "https://www.sec.gov/edgar/sec-api-documentation",
        "status": "OK" if not errors and len(results) == len(issuers) and rows else "PARTIAL" if rows else "ERROR",
        "issuer_universe_source": "Quant500 SEC 8-K earnings event ledger",
        "event_date_join": "Where CIK+accession matches, issuer announcement date, provisional time_et/session and date_uncertain flag are joined to SEC facts. SEC filed date remains the conservative availability date; event time is not assumed verified.",
        "issuers_requested": len(issuers), "issuers_fetched": len(results),
        "issuers_with_errors": len(errors), "facts_rows": len(rows),
        "unique_pit_fact_keys": len(set(keys)), "duplicate_pit_fact_keys": duplicate_count,
        "metrics": metrics,
        "availability_rule": "SEC Company Facts filed date is recorded as date-only availability; no intraday timestamp is inferred. For event studies, shift availability to the next verified market session unless exact acceptance/release time is available.",
        "limitations": [
            "Company Facts includes standard taxonomy facts, not all company-specific custom tags or all contexts/dimensions.",
            "Issuer list is drawn from an SEC 8-K event universe, not a point-in-time S&P 500 membership file.",
            "This does not provide analyst consensus revisions or restatement availability earlier than the SEC-reported filed date.",
            "No ROE field is directly imposed; calculate issuer ROE only after a consistent net income and average equity rule, retaining fiscal context and amendments.",
            "Raw SEC response bytes are represented by per-CIK source URLs, payload SHA256 and byte counts in companyfacts-source-metadata.json; the normalized observation table is stored as deterministic gzip.",
        ],
        "output_file": "data/index-pit/us/financial-facts-pit.csv.gz",
        "output_sha256": sha256(compressed),
        "metadata_file": "data/index-pit/us/companyfacts-source-metadata.json",
        "metadata_sha256": sha256(metadata_bytes),
        "errors": errors,
    }
    AUDIT_PATH.write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(audit, ensure_ascii=False, indent=2))
    if audit["status"] == "ERROR":
        raise RuntimeError("No SEC Company Facts observations extracted")

if __name__ == "__main__":
    main()
