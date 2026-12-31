#!/usr/bin/env python3
"""Independent QA for official ETF share observations, separate from margin-history QA.

The verified archive floor is an explicit source registry. Stale metadata labels are
reported as warnings and never used to inflate/deflate measured row coverage.
"""
from __future__ import annotations
import hashlib, json
from collections import Counter
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "contrarian"
SOURCE = DATA / "official-etf-shares-daily.json"
OUT = DATA / "official-etf-shares-qa.json"

LISTING_DATES = {
    "510050": "2005-02-23",
    "510300": "2012-05-28",
    "510500": "2013-03-15",
    "159915": "2011-09-20",
    "512100": "2016-11-04",
    "588000": "2020-11-16",
}
VERIFIED_ARCHIVE_FLOORS = {
    "510050": "2012-01-01",
    "510300": "2012-05-28",
    "510500": "2013-03-15",
    "159915": "2016-12-08",
    "512100": "2016-11-04",
    "588000": "2020-11-16",
}
EXPECTED_FIRST = {
    "510050": "2012-01-04",
    "510300": "2012-05-28",
    "510500": "2013-03-15",
    "159915": "2016-12-08",
    "512100": "2016-11-04",
    "588000": "2020-11-16",
}
EXPECTED_EXCHANGE = {
    "510050": "SSE", "510300": "SSE", "510500": "SSE",
    "159915": "SZSE", "512100": "SSE", "588000": "SSE",
}
ARCHIVE_FLOOR_EVIDENCE = {
    "512100": "https://www.sse.com.cn/disclosure/fund/announcement/c/new/2026-03-31/512100_20260331_H7TX.pdf"
}

def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()

def main() -> None:
    if not SOURCE.is_file():
        raise SystemExit(f"Missing required file: {SOURCE}")
    raw = SOURCE.read_bytes()
    obj = json.loads(raw.decode("utf-8"))
    rows = obj.get("rows", [])
    codes = set(LISTING_DATES)
    keys = [(str(x.get("date", "")), str(x.get("code", ""))) for x in rows]
    duplicates = [k for k, n in Counter(keys).items() if n > 1]
    bad = []
    prelisting = []
    unsourced = []
    for x in rows:
        code = str(x.get("code", ""))
        day = str(x.get("date", ""))
        try:
            date.fromisoformat(day)
            shares = float(x.get("shares"))
            if not (shares > 0 and shares < 1e14):
                raise ValueError("non-positive or implausible shares")
        except Exception as exc:
            bad.append([day, code, str(exc)])
            continue
        if code not in codes:
            bad.append([day, code, "unexpected ETF code"])
            continue
        if x.get("exchange") != EXPECTED_EXCHANGE[code]:
            bad.append([day, code, "exchange/code mismatch"])
        if day < LISTING_DATES[code]:
            prelisting.append([day, code])
        if not x.get("source_endpoint") or x.get("source_unit") != "10k_shares" or x.get("unit") != "shares":
            unsourced.append([day, code])

    by_code = {\n        code: sorted(\n            (x for x in rows if x.get("code") == code),\n            key=lambda row: (str(row.get("date", "")), str(row.get("code", ""))),\n        )\n        for code in codes\n    }
    calendar = sorted({str(x.get("date")) for x in rows if x.get("code") == "510050"})
    per_code = {}
    for code in sorted(codes):
        items = by_code[code]
        dates = [str(x.get("date")) for x in items]
        floor = VERIFIED_ARCHIVE_FLOORS[code]
        expected_days = [d for d in calendar if floor <= d <= (dates[-1] if dates else "0000-00-00")]
        observed = set(dates)
        coverage = len(observed.intersection(expected_days)) / len(expected_days) if expected_days else 0.0
        per_code[code] = {
            "rows": len(items),
            "first": dates[0] if dates else None,
            "last": dates[-1] if dates else None,
            "verified_official_archive_floor": floor,
            "expected_first_trading_day": EXPECTED_FIRST[code],
            "first_day_pass": bool(dates and dates[0] == EXPECTED_FIRST[code]),
            "trading_day_coverage": coverage,
            "expected_trading_days": len(expected_days),
            "exchange": EXPECTED_EXCHANGE[code],
        }

    reported_floors = obj.get("official_data_available_from", {})
    metadata_mismatches = {
        code: {"reported": reported_floors.get(code), "verified": floor}
        for code, floor in VERIFIED_ARCHIVE_FLOORS.items()
        if reported_floors.get(code) != floor
    }
    checks = {
        "all_six_expected_etfs_present": set(x for x in by_code if by_code[x]) == codes,
        "unique_date_code_keys": not duplicates,
        "chronological_order": keys == sorted(keys),
        "positive_share_counts_and_exchange_mapping": bool(rows) and not bad,
        "source_attribution_and_units": bool(rows) and not unsourced,
        "no_observations_before_listing": not prelisting,
        "first_observation_matches_verified_market_day": all(v["first_day_pass"] for v in per_code.values()),
        "trading_day_coverage_at_least_98_percent": all(v["trading_day_coverage"] >= 0.98 for v in per_code.values()),
        "official_rows_not_mixed_with_estimated_history": not any(
            x.get("data_tier") == "estimated" or x.get("quality") == "estimated" for x in rows
        ),
    }
    warnings = []
    if metadata_mismatches:
        warnings.append({
            "code": "STALE_OFFICIAL_ARCHIVE_FLOOR_METADATA",
            "detail": metadata_mismatches,
            "action": "Refresh official-etf-shares-daily.json metadata from the verified archive-floor registry; measured coverage below uses the verified registry, not stale metadata."
        })
    report = {
        "schema_version": "1.0",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "status": "PASS" if all(checks.values()) else "FAILED",
        "data_tier": "official_exchange",
        "source_file": "data/contrarian/official-etf-shares-daily.json",
        "source_sha256": sha(raw),
        "source_rows": len(rows),
        "source_range": [min((x[0] for x in keys), default=None), max((x[0] for x in keys), default=None)],
        "listing_dates": LISTING_DATES,
        "verified_official_archive_floors": VERIFIED_ARCHIVE_FLOORS,
        "archive_floor_evidence": ARCHIVE_FLOOR_EVIDENCE,
        "reported_official_archive_floors": reported_floors,
        "metadata_mismatches": metadata_mismatches,
        "per_code_coverage": per_code,
        "checks": checks,
        "warnings": warnings,
        "diagnostics": {
            "duplicate_keys": duplicates[:20],
            "bad_rows": bad[:20],
            "prelisting_rows": prelisting[:20],
            "missing_source_metadata": unsourced[:20],
        },
    }
    raw_report = (json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode()
    OUT.write_bytes(raw_report)
    report["qa_file_sha256"] = sha(raw_report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if report["status"] != "PASS":
        raise SystemExit(1)

if __name__ == "__main__":
    main()
