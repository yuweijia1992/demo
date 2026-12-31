#!/usr/bin/env python3
"""Build a reproducible status summary separating official exchange data from estimates."""
from __future__ import annotations
import hashlib, json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "contrarian"
OUT = DATA / "official-exchange-status-summary.json"

def load(name):
    path = DATA / name
    if not path.exists():
        return {}, None, None
    raw = path.read_bytes()
    return json.loads(raw.decode("utf-8")), hashlib.sha256(raw).hexdigest(), len(raw)

def count_items_or_value(value):
    """Checkpoint fields may be a numeric counter or a list, depending on schema version."""
    if isinstance(value, (list, tuple, set, dict)):
        return len(value)
    if isinstance(value, (int, float)):
        return int(value)
    return 0

def main():
    names = {
        "sse": "sse-margin-daily.json",
        "official_margin": "official-margin-daily.json",
        "progress": "official-margin-progress.json",
        "eastmoney": "eastmoney-margin-crosscheck.json",
        "proxy": "market-margin-estimated-proxy.json",
        "proxy_qa": "market-margin-estimated-proxy-qa.json",
        "etf": "official-etf-shares-daily.json",
        "etf_qa": "official-etf-shares-qa.json",
        "bulk_alignment": "szse-margin-bulk-alignment-audit.json",
    }
    objects, hashes, sizes = {}, {}, {}
    for key, filename in names.items():
        objects[key], hashes[key], sizes[key] = load(filename)
    if any(not hashes[k] for k in names):
        missing = [names[k] for k in names if not hashes[k]]
        raise RuntimeError(f"Missing required exchange evidence files: {missing}")

    sse = objects["sse"]; official = objects["official_margin"]
    progress = objects["progress"]; proxy = objects["proxy"]
    proxy_qa = objects["proxy_qa"]; etf = objects["etf"]
    etf_qa = objects["etf_qa"]; east = objects["eastmoney"]
    bulk = objects["bulk_alignment"]
    sse_rows = sse.get("rows", []) or []
    official_rows = official.get("rows", []) or []
    proxy_rows = proxy.get("rows", []) or []
    etf_rows = etf.get("rows", []) or []
    official_szse_rows = [x for x in official_rows if x.get("szse_financing_balance_cny") is not None]
    paired_rows = [x for x in official_rows if x.get("market_financing_balance_cny") is not None]
    proxy_checks = proxy_qa.get("checks", {})
    etf_checks = etf_qa.get("checks", {})
    proxy_pass = proxy_qa.get("status") == "PASS" and bool(proxy_checks) and all(proxy_checks.values())
    etf_pass = etf_qa.get("status") == "PASS" and bool(etf_checks) and all(etf_checks.values())
    bulk_sample = bulk.get("sample_validation", {})
    szse_complete = len(official_szse_rows) >= len(sse_rows) and len(sse_rows) >= 3000 and len(paired_rows) >= 3000
    safe_bulk = bool(bulk_sample.get("ascending_alignment_safe") or bulk_sample.get("descending_alignment_safe"))
    if safe_bulk:
        raise RuntimeError("Bulk alignment audit unexpectedly reports safe; require manual code review before promotion.")

    out = {
        "schema_version": "1.0",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "overall_status": "PASS_OFFICIAL_SSE_SZSE_AND_PROXY_VALIDATED" if szse_complete else "PARTIAL_OFFICIAL_SZSE_MISSING_ESTIMATED_PROXY_VALIDATED",
        "methodology": "Official exchange records, third-party cross-checks and derived residual estimates remain separate data tiers. A proxy QA pass does not turn a residual estimate into an official observation.",
        "official_margin": {
            "sse": {
                "status": "PASS" if len(sse_rows) >= 3000 and sse.get("is_official") is True else "FAILED",
                "rows": len(sse_rows), "start": sse.get("start"), "end": sse.get("end"),
                "data_tier": sse.get("data_tier"), "is_official": sse.get("is_official"),
                "strategy_eligible": sse.get("strategy_eligible"), "sha256": hashes["sse"],
            },
            "szse": {
                "status": "COMPLETE" if len(official_szse_rows) >= len(sse_rows) and len(sse_rows) else "NOT_COMPLETE",
                "matched_official_rows": len(official_szse_rows),
                "sse_calendar_rows": len(sse_rows),
                "daily_paired_market_rows": len(paired_rows),
                "legacy_official_file_rows": len(official_rows),
                "legacy_failures": len(official.get("failures", []) or []),
                "progress_checkpoint_rows": len(progress.get("rows", []) or []),
                "progress_checkpoint_failures": len(progress.get("failures", []) or []),
                "progress_checkpoint_pending": count_items_or_value(progress.get("pending_dates", 0)),
                "source_status": "Official SZSE history is incomplete; unmatched dates are missing, not zeros.",
                "sha256": hashes["official_margin"], "progress_sha256": hashes["progress"],
            },
            "bulk_alignment": {
                "status": bulk.get("decision", "UNREVIEWED"),
                "sse_calendar_rows": bulk.get("sse_calendar", {}).get("rows"),
                "szse_bulk_rows": bulk.get("szse_bulk", {}).get("rows"),
                "sample_count": bulk_sample.get("sample_count"),
                "same_position_matches": bulk_sample.get("same_position_matches"),
                "same_position_mismatches": bulk_sample.get("same_position_mismatches"),
                "safe_to_align": safe_bulk, "sha256": hashes["bulk_alignment"],
            },
        },
        "margin_residual_estimate": {
            "status": "PASS" if proxy_pass and proxy.get("status") == "SUCCESS" else "FAILED",
            "rows": len(proxy_rows), "first": proxy.get("first_date"), "last": proxy.get("last_date"),
            "same_date_overlap_rows": proxy.get("same_date_overlap_rows"),
            "component_reconciled_rows": proxy.get("component_reconciled_rows"),
            "flagged_rows": proxy.get("flagged_rows"),
            "data_tier": proxy.get("data_tier"), "is_official": proxy.get("is_official"),
            "strategy_eligible": proxy.get("strategy_eligible"),
            "source_method": proxy.get("source_method"),
            "source_refresh": proxy.get("source_refresh", {}),
            "volume_fields_remain_null": all(
                x.get("szse_short_volume_est") is None and x.get("szse_short_sell_volume_est") is None
                for x in proxy_rows
            ),
            "qa_status": proxy_qa.get("status"), "qa_checks": proxy_checks,
            "source_sha256": hashes["proxy"], "qa_sha256": hashes["proxy_qa"],
            "eastmoney_sha256": hashes["eastmoney"],
            "eastmoney_rows": east.get("row_count"),
        },
        "official_etf_shares": {
            "status": "PASS" if etf_pass else "FAILED",
            "rows": len(etf_rows),
            "codes": sorted({str(x.get("code")) for x in etf_rows}),
            "first": min((x.get("date") for x in etf_rows), default=None),
            "last": max((x.get("date") for x in etf_rows), default=None),
            "per_code_coverage": etf_qa.get("per_code_coverage", {}),
            "metadata_mismatches": etf_qa.get("metadata_mismatches", {}),
            "qa_status": etf_qa.get("status"), "source_sha256": hashes["etf"],
            "qa_sha256": hashes["etf_qa"],
        },
        "source_hashes_sha256": hashes,
        "source_file_bytes": sizes,
    }
    raw = (json.dumps(out, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")
    OUT.write_bytes(raw)
    out["summary_file_sha256"] = hashlib.sha256(raw).hexdigest()
    print(json.dumps(out, ensure_ascii=False, indent=2))
    if not proxy_pass or not etf_pass or len(sse_rows) < 3000:
        raise SystemExit(1)
    if out["official_margin"]["szse"]["status"] != "COMPLETE":
        print("PARTIAL: official SZSE paired history remains incomplete; validated residual proxy is separate and not strategy eligible.")

if __name__ == "__main__":
    main()
