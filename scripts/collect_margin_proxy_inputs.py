#!/usr/bin/env python3
"""Refresh SSE official margin data and a separately labelled residual proxy.

When a public endpoint is temporarily unavailable, a recent previously validated
source file may be reused. The exact cache/fetch status and source as-of dates are
written to an audit file; cached data are never presented as freshly retrieved.
"""
import hashlib
import json
from datetime import date, datetime, timedelta, timezone

from collect_official_exchange_data import OUT, sse_margin, write
from collect_free_crosschecks import eastmoney_margin, save, build_margin_proxy

MIN_ROWS = 3000
MAX_CACHE_AGE_DAYS = 7


def file_json(name):
    path = OUT / name
    raw = path.read_bytes()
    return json.loads(raw.decode("utf-8")), hashlib.sha256(raw).hexdigest()


def checked_dates(rows, label):
    dates = [str(x.get("date", "")) for x in rows]
    if len(rows) < MIN_ROWS:
        raise ValueError(f"{label} cached rows below minimum: {len(rows)}")
    if dates != sorted(set(dates)):
        raise ValueError(f"{label} cached dates are not unique and chronological")
    for day in dates:
        date.fromisoformat(day)
    cutoff = (datetime.now(timezone.utc).date() - timedelta(days=MAX_CACHE_AGE_DAYS)).isoformat()
    if dates[-1] < cutoff:
        raise ValueError(f"{label} cached data are stale: last={dates[-1]}, minimum={cutoff}")
    return dates


def cached_sse():
    obj, digest = file_json("sse-margin-daily.json")
    rows = obj.get("rows", [])
    dates = checked_dates(rows, "SSE")
    if (
        obj.get("data_tier") != "official_exchange"
        or obj.get("is_official") is not True
        or obj.get("strategy_eligible") is not False
        or "SSE" not in str(obj.get("source", "")).upper()
    ):
        raise ValueError("Existing SSE file does not carry the required official-source metadata")
    if obj.get("row_count") != len(rows) or obj.get("start") != dates[0] or obj.get("end") != dates[-1]:
        raise ValueError("Existing SSE file metadata does not reconcile with its observations")
    return obj, rows, digest


def cached_eastmoney():
    obj, digest = file_json("eastmoney-margin-crosscheck.json")
    rows = obj.get("rows", [])
    dates = checked_dates(rows, "Eastmoney")
    if (
        obj.get("status") != "SUCCESS"
        or obj.get("data_tier") != "third_party_cross_check"
        or len(str(obj.get("raw_payload_sha256", ""))) != 64
        or obj.get("row_count") != len(rows)
        or obj.get("first_date") != dates[0]
        or obj.get("last_date") != dates[-1]
    ):
        raise ValueError("Existing Eastmoney cross-check does not pass its source metadata gate")
    return obj, rows, digest


def main():
    refresh = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "cache_policy": f"Reuse only previously validated source files with at least {MIN_ROWS} unique sorted observations and latest observation within {MAX_CACHE_AGE_DAYS} calendar days.",
        "sse": {},
        "eastmoney": {},
    }

    # Try the live SSE source first; only fall back to an existing auditable official file.
    try:
        sse_rows = sse_margin()
        if not sse_rows or len(sse_rows) < MIN_ROWS:
            raise ValueError(f"Fresh SSE history below minimum coverage: {len(sse_rows) if sse_rows else 0}")
        sse_dates = checked_dates(sse_rows, "Fresh SSE")
        sse_meta = write("sse-margin-daily.json", {
            "schema_version": "1.0",
            "source": "SSE commonSoaQuery RZRQ_HZ_INFO official margin summary",
            "source_unit": "CNY_and_shares",
            "data_tier": "official_exchange",
            "is_official": True,
            "strategy_eligible": False,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "row_count": len(sse_rows),
            "start": sse_dates[0],
            "end": sse_dates[-1],
            "rows": sse_rows,
        })
        sse_obj, sse_file_sha = file_json("sse-margin-daily.json")
        refresh["sse"] = {
            "status": "FRESH",
            "rows": len(sse_rows),
            "first": sse_dates[0],
            "last": sse_dates[-1],
            "file_sha256": sse_file_sha,
        }
    except Exception as exc:
        try:
            sse_obj, sse_rows, sse_file_sha = cached_sse()
        except Exception as cache_exc:
            raise SystemExit(
                f"Live SSE collection failed ({exc}); no acceptable official cache exists ({cache_exc})."
            )
        refresh["sse"] = {
            "status": "REUSED_VERIFIED_CACHE",
            "rows": len(sse_rows),
            "first": sse_obj["start"],
            "last": sse_obj["end"],
            "source_generated_at": sse_obj.get("generated_at"),
            "file_sha256": sse_file_sha,
            "live_fetch_error": str(exc),
        }

    # Try Eastmoney; if blocked, reuse its previous raw-payload-audited cross-check.
    try:
        east = eastmoney_margin()
        if east.get("status") != "SUCCESS":
            raise ValueError(f"Fresh Eastmoney status is {east.get('status')!r}")
        east_dates = checked_dates(east.get("rows", []), "Fresh Eastmoney")
        save("eastmoney-margin-crosscheck.json", east)
        east_obj, east_file_sha = file_json("eastmoney-margin-crosscheck.json")
        refresh["eastmoney"] = {
            "status": "FRESH",
            "rows": len(east_dates),
            "first": east_dates[0],
            "last": east_dates[-1],
            "raw_payload_sha256": east.get("raw_payload_sha256"),
            "file_sha256": east_file_sha,
        }
    except Exception as exc:
        try:
            east, east_rows, east_file_sha = cached_eastmoney()
        except Exception as cache_exc:
            raise SystemExit(
                f"Live Eastmoney collection failed ({exc}); no acceptable audited cache exists ({cache_exc})."
            )
        refresh["eastmoney"] = {
            "status": "REUSED_VERIFIED_CACHE",
            "rows": len(east_rows),
            "first": east["first_date"],
            "last": east["last_date"],
            "source_retrieved_at": east.get("retrieved_at_utc"),
            "raw_payload_sha256": east.get("raw_payload_sha256"),
            "file_sha256": east_file_sha,
            "live_fetch_error": str(exc),
        }

    proxy = build_margin_proxy(east)
    proxy["source_refresh"] = refresh
    proxy_sha = save("market-margin-estimated-proxy.json", proxy)
    audit = {k: v for k, v in proxy.items() if k != "rows"}
    audit["proxy_file_sha256"] = proxy_sha
    audit["sse_file_sha256"] = sse_file_sha
    audit["eastmoney_file_sha256"] = east_file_sha
    audit_sha = save("market-margin-estimated-proxy-audit.json", audit)
    refresh["proxy"] = {
        "status": proxy.get("status"),
        "rows": proxy.get("row_count"),
        "first": proxy.get("first_date"),
        "last": proxy.get("last_date"),
        "reconciled_rows": proxy.get("component_reconciled_rows"),
        "flagged_rows": proxy.get("flagged_rows"),
        "sha256": proxy_sha,
        "audit_sha256": audit_sha,
    }
    write("market-margin-proxy-refresh-audit.json", refresh)

    print(json.dumps(refresh, ensure_ascii=False, indent=2))
    if proxy.get("status") != "SUCCESS":
        raise SystemExit("Residual proxy was not rebuilt successfully from same-date source inputs.")


if __name__ == "__main__":
    main()
