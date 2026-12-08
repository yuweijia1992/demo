#!/usr/bin/env python3
"""Fetch and audit the public Shiller monthly US stock-market history mirror."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import urllib.request
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data/index-pit/us"
RAW_URL = "https://raw.githubusercontent.com/datasets/s-and-p-500/master/data/data.csv"
EXPECTED = [
    "Date", "SP500", "Dividend", "Earnings", "Consumer Price Index",
    "Long Interest Rate", "Real Price", "Real Dividend", "Real Earnings", "PE10",
]


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def main() -> None:
    req = urllib.request.Request(
        RAW_URL,
        headers={"User-Agent": "InvestmentLabResearch/1.0 (public-data collector)"},
    )
    with urllib.request.urlopen(req, timeout=60) as response:
        raw = response.read()
        source_url = response.geturl()
    text = raw.decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(text))
    if reader.fieldnames != EXPECTED:
        raise SystemExit(f"Unexpected Shiller CSV schema: {reader.fieldnames!r}")

    rows = list(reader)
    dates = [date.fromisoformat(row["Date"]) for row in rows]
    if not rows or dates != sorted(dates) or len(set(dates)) != len(dates):
        raise SystemExit("Date QA failed: empty, unsorted or duplicate monthly dates")
    if dates[0] != date(1871, 1, 1):
        raise SystemExit(f"Unexpected first date: {dates[0]}")
    if any(d.day != 1 for d in dates):
        raise SystemExit("Date QA failed: non-month-start observation")

    # Keep the source CSV byte-for-byte. It is a public mirror of Shiller's
    # monthly workbook; the audit distinguishes source provenance from the
    # underlying Yale compilation.
    DATA.mkdir(parents=True, exist_ok=True)
    output = DATA / "shiller-sp500-monthly.csv"
    output.write_bytes(raw)

    audit = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "status": "PASS_SOURCE_AND_SCHEMA_QA",
        "primary_compilation": "Robert J. Shiller, Yale University, US Stock Markets 1871-Present",
        "transport_mirror": "datasets/s-and-p-500 GitHub repository",
        "source_url": source_url,
        "source_sha256": sha256(raw),
        "stored_file": str(output.relative_to(ROOT)),
        "stored_sha256": sha256(output.read_bytes()),
        "rows": len(rows),
        "first_month": dates[0].isoformat(),
        "last_month": dates[-1].isoformat(),
        "duplicate_months": 0,
        "monthly_date_rule": "All observations are dated on the first calendar day of each month.",
        "columns": EXPECTED,
        "methodology_caveats": [
            "This is an index-level historical compilation, not constituent-level point-in-time financial data.",
            "Monthly earnings and dividends are interpolated from quarterly S&P four-quarter totals since 1926; earlier values are reconstructed from historical sources.",
            "The modern S&P 500 began in 1957; earlier observations are predecessor US market index history and must be flagged in analysis.",
            "Shiller's real series are rebased at each update and may change when the source workbook is refreshed.",
            "No exact historical public-release timestamp is supplied for earnings. For PIT tests, apply a conservative explicit reporting lag and sensitivity analysis; never assume the month-start date is the publication date.",
            "The source mirror may update; preserve each downloaded source hash in the audit.",
        ],
        "point_in_time_policy": {
            "earnings_and_dividend_availability": "NOT_PROVIDED_BY_SOURCE",
            "default_conservative_lag_months_for_initial_sensitivity": 4,
            "lag_is_assumption_not_observed_release_timestamp": True,
        },
    }
    audit_path = DATA / "shiller-sp500-monthly-audit.json"
    audit_path.write_text(json.dumps(audit, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: audit[k] for k in ("status", "rows", "first_month", "last_month", "source_sha256")}, indent=2))


if __name__ == "__main__":
    main()
