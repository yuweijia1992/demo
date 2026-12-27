#!/usr/bin/env python3
"""Acceptance checks for the consolidated investment research data foundation audit."""
import json, subprocess, sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
run=subprocess.run([sys.executable,"scripts/audit_research_data_foundation.py"],cwd=ROOT,capture_output=True,text=True)
if run.returncode:
    raise SystemExit(run.stdout+"\n"+run.stderr)
p=ROOT/"data/research-data-foundation-audit.json"
a=json.loads(p.read_text(encoding="utf-8"))
assert a["overall_status"]=="PARTIAL"
assert a["common_sample"]["common_observations"]==a["portfolio_return_matrix"]["observations"]
assert a["common_sample"]["segments"]==2
assert a["portfolio_return_matrix"]["recomputed_against_source_matrix"] is True
assert a["point_in_time_financials"]["annual_financial_metric_values"]==4612
pit=json.loads((ROOT/"data/financial-standardized/pit-panel-coverage-audit.json").read_text(encoding="utf-8"))
assert a["point_in_time_financials"]["annual_financial_metric_values"]==pit["annualFinancialMetricValues"]
assert a["point_in_time_financials"]["values_with_announcement_dates"]==pit["annualFinancialValuesWithAnnouncementDate"]
assert a["point_in_time_financials"]["values_missing_announcement_dates"]==pit["annualFinancialValuesMissingAnnouncementDate"]
assert a["historical_index_constituents"]["status"]=="PARTIAL_US_ONLY"
assert a["historical_index_constituents"]["normalized_schema"]["membership_rows"]==12955
assert a["historical_index_constituents"]["normalized_schema"]["sp500_interval_rows"]==1421
assert a["historical_index_constituents"]["normalized_schema"]["nasdaq100_snapshot_membership_rows"]==11534
assert a["historical_index_constituents"]["normalized_schema"]["weight_data_rows"]==0
assert a["official_index_total_returns"][2]["observations"]["count"]==0
assert a["official_index_total_returns"][2]["status"]=="SUBSCRIPTION_REQUIRED_NOT_ACQUIRED"
tri=a["csi_official_tri_candidate_acquisition"]
assert tri["coverage_gate"]=="PASS_CANDIDATE_SERIES_COLLECTED"
assert tri["publication_gate"]=="BLOCKED_RIGHTS_REVIEW"
assert tri["rights_review_status"]=="BLOCKED_PENDING_WRITTEN_CONFIRMATION"
assert tri["rights_review"]["written_confirmation_required"] is True
assert tri["candidate_files_committed"] is False and tri["live_matrix_promoted"] is False
assert set(tri["indexes"])=={"H00300","H00905","H00852","H00985"}
assert all(v["status"]=="CANDIDATE_READY" and len(v["candidate_sha256"])==64 for v in tri["indexes"].values())
assert all(v["monthly_sampling_quality"]=="PASS_CONSECUTIVE_MONTH_ENDS" and v["month_end_observations"]>=100 and v["monthly_return_observations"]==v["month_end_observations"]-1 and v["calendar_months_missing"]==[] and len(v["monthly_candidate_sha256"])==64 for v in tri["indexes"].values())
overlap=tri["h00300_overlap_reconciliation"]
assert overlap["status"]=="COMPARISON_COMPLETE_REVIEW_REQUIRED"
assert overlap["overlap_observations"]>=200
assert len(overlap["source_matrix_sha256"])==64
assert overlap["source_matrix_sha256"]==a["source_file_sha256"]["data/investment-monthly.csv"]
assert -1<=overlap["correlation"]<=1
assert overlap["mean_absolute_error_pp"]>=0 and overlap["rmse_pp"]>=0 and overlap["p95_absolute_error_pp"]>=0
assert overlap["independence_assessment"].startswith("NOT_PROVEN")
assert a["official_index_total_returns"][0]["overlap_reconciliation"]["overlap_observations"]==overlap["overlap_observations"]
assert len(a["source_file_sha256"])>=7
assert "data/index-pit/cn/csi-tri-source-audit.json" in a["source_file_sha256"]
assert "data/index-pit/cn/csi-tri-license-audit.md" in a["source_file_sha256"]
assert "data/research/hang_seng_tri_license_audit.md" in a["source_file_sha256"]
assert "data/research/index_data_acquisition_status.csv" in a["source_file_sha256"]
print(json.dumps({"status":"PASS","common_observations":a["common_sample"]["common_observations"],
 "segments":a["common_sample"]["segments"],"pit_dated":a["point_in_time_financials"]["values_with_announcement_dates"],
 "pit_total":a["point_in_time_financials"]["annual_financial_metric_values"],
 "membership":a["historical_index_constituents"]["status"],
 "normalized_membership_rows":a["historical_index_constituents"]["normalized_schema"]["membership_rows"],
 "historical_weight_rows":a["historical_index_constituents"]["normalized_schema"]["weight_data_rows"]},ensure_ascii=False,indent=2))
