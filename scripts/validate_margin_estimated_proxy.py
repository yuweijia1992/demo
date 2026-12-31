#!/usr/bin/env python3
"""Independent checks for the non-official Eastmoney-derived SZSE margin proxy."""
import hashlib
import json
from collections import Counter
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "contrarian"
OUT = DATA / "market-margin-estimated-proxy-qa.json"


def load(name):
    path = DATA / name
    raw = path.read_bytes()
    return json.loads(raw.decode("utf-8")), hashlib.sha256(raw).hexdigest()


def close(a, b, tolerance=1.0):
    return a is not None and b is not None and abs(float(a) - float(b)) <= tolerance


def main():
    report = {
        "schema_version": "1.0",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "status": "FAILED",
        "checks": {},
    }
    sse, sse_sha = load("sse-margin-daily.json")
    east, east_sha = load("eastmoney-margin-crosscheck.json")
    proxy, proxy_sha = load("market-margin-estimated-proxy.json")
    sse_rows = sse.get("rows", [])
    east_rows = east.get("rows", [])
    rows = proxy.get("rows", [])

    sse_by_date = {x.get("date"): x for x in sse_rows}
    east_by_date = {x.get("date"): x for x in east_rows}
    dates = [str(x.get("date", "")) for x in rows]
    duplicates = [d for d, n in Counter(dates).items() if n > 1]
    bad_dates = []
    bad_fields = []
    bad_formula = []
    bad_tier = []
    non_null_volume = []
    for row in rows:
        day = str(row.get("date", ""))
        try:
            date.fromisoformat(day)
        except ValueError:
            bad_dates.append(day)
        s = sse_by_date.get(day)
        e = east_by_date.get(day)
        if s is None or e is None:
            bad_formula.append([day, "missing same-date SSE or Eastmoney input"])
            continue

        if (
            row.get("data_tier") != "third_party_derived_estimate"
            or row.get("is_official") is not False
            or row.get("strategy_eligible") is not False
        ):
            bad_tier.append(day)

        if row.get("szse_short_volume_est") is not None or row.get("szse_short_sell_volume_est") is not None:
            non_null_volume.append(day)

        fields = (
            "szse_financing_balance_cny_est",
            "szse_financing_buy_cny_est",
            "szse_short_balance_cny_est",
            "szse_total_margin_balance_cny_est",
        )
        for field in fields:
            value = row.get(field)
            if value is not None:
                try:
                    if float(value) < 0:
                        bad_fields.append([day, field, value])
                except (TypeError, ValueError):
                    bad_fields.append([day, field, value])

        try:
            e_fin = float(e["eastmoney_financing_balance_cny"])
            e_total = float(e["eastmoney_total_margin_balance_cny"])
            s_fin = float(s["sse_financing_balance_cny"])
            s_buy = float(s["sse_financing_buy_cny"])
            s_short = float(s["sse_short_balance_cny"])
            s_total = float(s["sse_total_margin_balance_cny"])

            expected = {
                "szse_financing_balance_cny_est": e_fin - s_fin,
                "szse_total_margin_balance_cny_est": e_total - s_total,
                "szse_short_balance_cny_est": (e_total - e_fin) - s_short,
            }
            e_buy = e.get("eastmoney_financing_buy_cny")
            expected_buy = float(e_buy) - s_buy if e_buy is not None else None
            if expected_buy is not None and expected_buy < 0:
                expected_buy = None
            expected["szse_financing_buy_cny_est"] = expected_buy

            for field, value in expected.items():
                observed = row.get(field)
                wanted = value if value is None or value >= 0 else None
                if wanted is None:
                    if observed is not None:
                        bad_formula.append([day, field, "expected null for negative residual", observed])
                elif not close(observed, wanted, 1.0):
                    bad_formula.append([day, field, wanted, observed])

            expected_status = "ESTIMATE_FLAGGED" if row.get("quality_flags") else "ESTIMATE_RECONCILED"
            if row.get("quality_status") != expected_status:
                bad_formula.append([day, "quality_status", expected_status, row.get("quality_status")])
        except (KeyError, TypeError, ValueError) as exc:
            bad_formula.append([day, str(exc)])

    input_sources = proxy.get("input_sources", {})
    report.update({
        "status": "PASS",
        "source_refresh": proxy.get("source_refresh", {}),
        "proxy": {
            "rows": len(rows),
            "first": min(dates) if dates else None,
            "last": max(dates) if dates else None,
            "reconciled_rows": sum(1 for x in rows if x.get("quality_status") == "ESTIMATE_RECONCILED"),
            "flagged_rows": sum(1 for x in rows if x.get("quality_status") == "ESTIMATE_FLAGGED"),
            "strategy_eligible": proxy.get("strategy_eligible"),
            "data_tier": proxy.get("data_tier"),
            "sha256": proxy_sha,
        },
        "source_hashes": {
            "sse_file_sha256": sse_sha,
            "eastmoney_file_sha256": east_sha,
            "proxy_input_sse_sha256": input_sources.get("sse_sha256"),
            "proxy_input_eastmoney_raw_sha256": input_sources.get("eastmoney_raw_payload_sha256"),
        },
        "checks": {
            "sse_official_history_minimum_3000_rows": len(sse_rows) >= 3000,
            "eastmoney_crosscheck_minimum_3000_rows": len(east_rows) >= 3000 and east.get("status") == "SUCCESS",
            "proxy_minimum_3000_rows": len(rows) >= 3000,
            "proxy_unique_dates": not duplicates,
            "proxy_chronological_order": dates == sorted(dates),
            "proxy_only_same_date_source_joins": not bad_formula,
            "proxy_tier_not_official_or_strategy_eligible": bool(rows) and not bad_tier
                and proxy.get("data_tier") == "third_party_derived_estimate"
                and proxy.get("is_official") is False
                and proxy.get("strategy_eligible") is False,
            "proxy_estimated_values_nonnegative_or_null": not bad_fields,
            "short_volume_fields_left_null": not non_null_volume,
            "proxy_sse_hash_matches_input": input_sources.get("sse_sha256") == sse_sha,
            "proxy_eastmoney_raw_hash_present": bool(input_sources.get("eastmoney_raw_payload_sha256")),
            "valid_dates": not bad_dates,
        },
        "diagnostics": {
            "duplicate_dates": duplicates[:20],
            "bad_dates": bad_dates[:20],
            "bad_fields": bad_fields[:20],
            "bad_formula_examples": bad_formula[:20],
            "bad_tier_dates": bad_tier[:20],
            "non_null_volume_dates": non_null_volume[:20],
        },
    })
    report["status"] = "PASS" if all(report["checks"].values()) else "FAILED"
    raw = (json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode()
    OUT.write_bytes(raw)
    report["sha256"] = hashlib.sha256(raw).hexdigest()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if report["status"] != "PASS":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
