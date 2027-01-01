#!/usr/bin/env python3
"""Regression tests for the source-evidence closure builder."""
import csv, json, subprocess, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
run = subprocess.run([sys.executable, "scripts/build_research_evidence_closure.py"],
                     cwd=ROOT, text=True, capture_output=True)
if run.returncode:
    raise SystemExit(run.stdout + "\n" + run.stderr)

def load(path):
    return json.loads((ROOT / path).read_text(encoding="utf-8"))

official = load("data/contrarian/official-margin-daily.json")
progress = load("data/contrarian/official-margin-progress.json")
cal = load("data/contrarian/official-szse-margin-calibration-audit.json")
queue_audit = load("data/financial-standardized/financial-verification-queue-audit.json")
date_audit = load("data/financial-standardized/financial-announcement-date-audit.json")
foundation = load("data/index-pit/normalized/china-hk-financial-evidence-audit.json")

rows = official.get("rows", [])
assert rows, "No official SZSE query observations were preserved"
assert official.get("data_tier") == "official_exchange_query"
assert official.get("response_date_verified") is False
assert len(rows) == official.get("matched_official_query_rows")
assert len({x["date"] for x in rows}) == len(rows)
for row in rows:
    assert row.get("szse_is_official") is True
    assert row.get("szse_data_tier") == "official_exchange_query"
    assert row.get("szse_strategy_eligible") is False
    assert row.get("szse_date_binding", "").startswith("request_parameter_txtDate")
    assert row.get("szse_response_date_verified") is False
    assert "SZSE 1837_xxpl tab1" in row.get("szse_source_endpoint", "")
assert official.get("pending_dates_count", 0) >= 0
assert len(official.get("failures", [])) >= 0
# No missing SZSE day may be synthesized as a zero row.
matched = {x["date"] for x in rows}
assert not (set(official.get("pending_dates_sample", [])) & matched)

proxy = load("data/contrarian/market-margin-estimated-proxy.json")
proxy_dates = {x["date"] for x in proxy.get("rows", [])}
assert cal["proxy_exact_date_overlap_rows"] == len(matched & proxy_dates)
assert cal.get("proxy_is_official") is False
assert cal.get("proxy_strategy_eligible") is False
assert cal.get("status") == "REFERENCE_ONLY_CALIBRATION_SAMPLE"
for metric in cal["component_metrics"].values():
    assert metric["observations"] == len(matched & proxy_dates)
assert "not an independent third-party ground truth" in " ".join(cal["interpretation"])

with (ROOT / "data/financial-standardized/financial-verification-queue.csv").open(
        encoding="utf-8-sig", newline="") as fp:
    queue_rows = list(csv.DictReader(fp))
assert len(queue_rows) == 4577, f"Expected 4,577 pending items, found {len(queue_rows)}"
assert queue_audit["queue_rows"] == len(queue_rows)
assert queue_audit["queue_matches_pit_pending_count"] is True
assert queue_audit["verified_values_excluded_from_queue"] == 35
assert len({(x["code"], x["fiscal_year"], x["statement"], x["metric"]) for x in queue_rows}) == len(queue_rows)
assert all(x["source_verification"] == "pending" for x in queue_rows)
assert all(x["provider"] == "Sina Finance via AKShare" for x in queue_rows)
assert all(x["source_provider"] for x in queue_rows)
assert date_audit["metric_values"] == 4612
assert date_audit["official_report_index_dates"] == 4427
assert date_audit["provider_dates_matching_official"] == 468
assert date_audit["provider_dates_mismatching_official"] == 3505
assert date_audit["provider_only_dates_without_official_report_link"] == 185
assert date_audit["provider_dates_missing_but_official_present"] == 454
assert date_audit["counts_reconcile"] is True
assert all(x["strict_pit_known_at_source"] == "official_issuer_report_index" for x in queue_rows if x["official_announcement_date"])
assert all(not x["strict_pit_known_at"] for x in queue_rows if not x["official_announcement_date"])
assert sum(1 for x in queue_rows if x["official_report_pdf_url"]) > 0

members = foundation["china_hk_membership"]
assert members["historical_constituent_weights_available"] is False
assert members["historical_weight_rows"] == 0
assert members["effective_date_ledger_available"] is False
assert members["production_backtest_approved"] is False
assert members["monthly_snapshot_coverage"]["csi300"]["found_months"] >= 41
assert members["monthly_snapshot_coverage"]["csi300"]["found_months"] == members["monthly_snapshot_coverage"]["csi300"]["expected_months"]
assert members["monthly_snapshot_coverage"]["csi500"]["found_months"] >= 34
assert members["monthly_snapshot_coverage"]["csi500"]["found_months"] == members["monthly_snapshot_coverage"]["csi500"]["expected_months"]
assert members["monthly_snapshot_coverage"]["csi1000"]["found_months"] >= 20
assert members["monthly_snapshot_coverage"]["csi1000"]["found_months"] == members["monthly_snapshot_coverage"]["csi1000"]["expected_months"]
assert members["monthly_snapshot_coverage"]["hsi"]["found_months"] >= 41
assert members["monthly_snapshot_coverage"]["hsi"]["found_months"] == members["monthly_snapshot_coverage"]["hsi"]["expected_months"]
assert foundation["financial_source_verification"]["financial_metric_values"] == 4612
assert foundation["financial_source_verification"]["officially_verified_metric_values"] == 35
assert foundation["financial_source_verification"]["source_verification_pending"] == 4577
assert foundation["financial_source_verification"]["valuation_vintage_verified"] is False
print(json.dumps({
    "status": "PASS",
    "official_szse_query_rows": len(rows),
    "official_szse_date_gaps": official.get("pending_dates_count"),
    "proxy_calibration_overlap": cal.get("proxy_exact_date_overlap_rows"),
    "financial_queue_rows": len(queue_rows),
    "verified_financial_values": 35,
    "pending_financial_values": len(queue_rows),
    "membership_indexes": list(members["monthly_snapshot_coverage"]),
    "historical_weight_rows": members["historical_weight_rows"]
}, ensure_ascii=False, indent=2))
