#!/usr/bin/env python3
"""Repair stale ETF listing/archive metadata using the verified SSE launch date.

This script changes metadata only; it never edits or fills historical share observations.
"""
from __future__ import annotations
import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "data" / "contrarian" / "official-etf-shares-daily.json"
VERIFIED = "2016-11-04"
CODE = "512100"
EVIDENCE = "https://www.sse.com.cn/disclosure/fund/announcement/c/new/2026-03-31/512100_20260331_H7TX.pdf"
KNOWN_STALE = "2015-05-29"


def main() -> None:
    obj = json.loads(SOURCE.read_text(encoding="utf-8"))
    rows = [x for x in obj.get("rows", []) if str(x.get("code")) == CODE]
    if not rows:
        raise SystemExit(f"No observations found for {CODE}")
    dates = sorted(str(x.get("date", "")) for x in rows)
    if dates[0] != VERIFIED:
        raise SystemExit(f"Unexpected first {CODE} observation: {dates[0]!r}; expected {VERIFIED}")
    if any(day < VERIFIED for day in dates):
        raise SystemExit(f"Pre-listing {CODE} observations found")

    listing = obj.setdefault("listing_dates", {})
    archive = obj.setdefault("official_data_available_from", {})
    old_listing = listing.get(CODE)
    old_archive = archive.get(CODE)
    allowed_old = {None, KNOWN_STALE, VERIFIED}
    if old_listing not in allowed_old or old_archive not in allowed_old:
        raise SystemExit(
            f"Unexpected metadata values for {CODE}: listing={old_listing!r}, archive={old_archive!r}"
        )
    listing[CODE] = VERIFIED
    archive[CODE] = VERIFIED
    obj["metadata_repair_audit"] = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "code": CODE,
        "verified_listing_date": VERIFIED,
        "verified_official_archive_start": VERIFIED,
        "previous_listing_date": old_listing,
        "previous_official_archive_start": old_archive,
        "evidence_url": EVIDENCE,
        "observations_unchanged": True,
        "observation_count": len(rows),
        "first_observation": dates[0],
        "last_observation": dates[-1],
        "note": "Metadata-only correction; no historical share observations were created, removed, or modified.",
    }
    SOURCE.write_text(
        json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(obj["metadata_repair_audit"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
