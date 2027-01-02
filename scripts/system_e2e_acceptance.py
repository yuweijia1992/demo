#!/usr/bin/env python3
"""Consolidated end-to-end acceptance report for the investment research site."""
from __future__ import annotations
import csv, hashlib, json, re, sys, subprocess
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
checks = []
failures = []
warnings = []

def load_json(rel):
    return json.loads((ROOT / rel).read_text(encoding="utf-8"))

def digest(rel):
    return hashlib.sha256((ROOT / rel).read_bytes()).hexdigest()

def add(name, status, detail):
    item = {"name": name, "status": status, "detail": detail}
    checks.append(item)
    if status == "FAIL": failures.append(name)
    if status == "WARN": warnings.append(name)

# 1. Raw data and provenance
manifest = load_json("data/investment-monthly-manifest.json")
matrix_path = "data/investment-monthly.csv"
with (ROOT / matrix_path).open(encoding="utf-8-sig", newline="") as f:
    matrix = list(csv.DictReader(f))
dates = [r["date"] for r in matrix]
add("raw_monthly_matrix", "PASS" if len(matrix) == manifest.get("row_count") and dates == sorted(set(dates)) else "FAIL",
    f"rows={len(matrix)}; manifest={manifest.get('row_count')}; range={dates[0]}..{dates[-1]}; unique_sorted={len(dates)==len(set(dates)) and dates==sorted(dates)}")
macro = load_json("data/macro-dashboard.json")
macro_ok = macro.get("status") == "ok" and not macro.get("errors")
add("macro_source_snapshot", "PASS" if macro_ok else "FAIL",
    f"generated_at={macro.get('generated_at')}; source={macro.get('source')}; series={len(macro.get('series',{}))}; errors={macro.get('errors')}")
macro_dates = [v.get("date") for v in macro.get("series", {}).values() if isinstance(v, dict) and v.get("date")]
add("macro_observation_dates", "PASS" if macro_dates and all(re.match(r"^\d{4}-\d{2}-\d{2}$", str(x)) or "/" in str(x) for x in macro_dates) else "FAIL",
    f"dated_series={len(macro_dates)}; latest={max(macro_dates)}")

# 2. Cleaning and common-sample reconstruction
backtest = load_json("data/investment-portfolio-backtest.json")
portfolio_rel = "data/investment-portfolio-monthly.csv"
portfolio_sha = digest(portfolio_rel)
matrix_sha = digest(matrix_path)
hash_ok = backtest.get("matrix_sha256") == matrix_sha and backtest.get("portfolio_monthly_sha256") == portfolio_sha
add("source_and_output_hashes", "PASS" if hash_ok else "FAIL",
    f"matrix_sha_match={backtest.get('matrix_sha256')==matrix_sha}; portfolio_sha_match={backtest.get('portfolio_monthly_sha256')==portfolio_sha}")
weights = {
    "csi300_total_return_pct": .20,
    "cn_dividend_etf_510880_total_return_cny_pct": .14,
    "hang_seng_etf_2800_total_return_cny_pct": .08,
    "sp500_total_return_cny_pct": .10,
    "china_bond_wealth_return_cny_pct": .28,
    "gold_cny_return_pct": .10,
    "cny_cash_return_pct": .10,
}
quarantine = {"2016-09"}
expected = []
for row in matrix:
    if row["date"] in quarantine:
        continue
    try:
        legs = {k: float(row[k]) for k in weights}
        cpi = float(row["china_cpi_mom_pct"])
    except (TypeError, ValueError, KeyError):
        continue
    nominal = sum(weights[k] * legs[k] / 100 for k in weights)
    real = ((1 + nominal) / (1 + cpi / 100) - 1) * 100
    expected.append((row["date"], nominal * 100, cpi, real))
with (ROOT / portfolio_rel).open(encoding="utf-8-sig", newline="") as f:
    actual = list(csv.DictReader(f))
reproduced = len(expected) == len(actual)
if reproduced:
    for e, a in zip(expected, actual):
        try:
            vals = [float(a["nominal_return_cny_pct"]), float(a["china_cpi_mom_pct"]), float(a["real_return_cny_pct"])]
        except (TypeError, ValueError):
            reproduced = False; break
        if e[0] != a["month"] or any(abs(e[i+1] - vals[i]) > 1e-7 for i in range(3)):
            reproduced = False; break
segments = []
for item in expected:
    if not segments or (int(item[0][:4])*12+int(item[0][5:7])-1) != (int(segments[-1][-1][:4])*12+int(segments[-1][-1][5:7])-1) + 1:
        segments.append([])
    segments[-1].append(item[0])
add("cleaned_portfolio_reconstruction", "PASS" if reproduced else "FAIL",
    f"complete_cases={len(expected)}; output_rows={len(actual)}; segments={len(segments)}; weights_sum={sum(weights.values()):.2f}; formula_reproduced={reproduced}")
add("sample_interpretation", "PASS" if len(expected) == 215 and len(segments) == 2 else "WARN",
    f"strict common sample={len(expected)} months in {len(segments)} segments; no compounding across gaps")

# 3. Valuation and financial quality
a = load_json("data/a-share-valuation-v2/all-a-share-snapshot-audit.json")
snap_rel = a.get("output_file")
snap_ok = bool(snap_rel and digest(snap_rel) == a.get("output_sha256"))
with (ROOT / snap_rel).open(encoding="utf-8-sig", newline="") as f:
    snap_rows = sum(1 for _ in csv.DictReader(f))
add("all_a_share_valuation_snapshot", "PASS" if snap_ok and snap_rows == a.get("rows") else "FAIL",
    f"as_of={a.get('as_of_date')}; rows={snap_rows}; audit_rows={a.get('rows')}; output_sha_match={snap_ok}")
fq = load_json("data/a-share-valuation-v2/all-a-share-financial-quality-audit.json")
fq_rel = fq.get("output_file")
fq_ok = bool(fq_rel and digest(fq_rel) == fq.get("output_sha256"))
with (ROOT / fq_rel).open(encoding="utf-8-sig", newline="") as f:
    fq_rows = sum(1 for _ in csv.DictReader(f))
add("all_a_share_financial_quality", "PASS" if fq_ok and fq_rows == fq.get("rows") else "FAIL",
    f"generated_at={fq.get('generated_at_utc')}; rows={fq_rows}; unique_codes={fq.get('unique_codes')}; sha_match={fq_ok}")
fq_coverage = fq.get("field_coverage") or {}
fq_missing_audit = not bool(fq_coverage)
fq_roic_coverage = (fq_coverage.get("roic_pct") or {}).get("coverage_ratio")
fq_quality_status = "WARN" if fq_missing_audit or fq.get("data_quality_status") != "AUDITED_COVERAGE_MEETS_FLOOR" else "PASS"
add("all_a_share_financial_metric_coverage", fq_quality_status,
    f"data_quality_status={fq.get('data_quality_status')}; field_coverage_audit_present={not fq_missing_audit}; ROIC_coverage={fq_roic_coverage}; "
    f"f10_status={(fq.get('f10_mainfinadata') or {}).get('status')}; "
    f"sector_specific_metrics_audited={bool(fq.get('sector_specific_metric_coverage'))}; "
    "A coverage audit is a data-quality disclosure, not a claim that missing metrics have been populated.")
sw = load_json("data/a-share-valuation-v2/sw-industry-current-audit.json")
sw_status = str(sw.get("status", "UNKNOWN")).upper()
sw_fallback_rel = sw.get("aggregated_output") or "data/a-share-valuation-v2/sw-industry-aggregated-current.csv"
sw_fallback_path = ROOT / sw_fallback_rel
sw_rows = []
sw_dates = []
sw_sha_match = False
sw_expected_sha = sw.get("aggregated_output_sha256")
if sw_fallback_path.is_file():
    with sw_fallback_path.open(encoding="utf-8-sig", newline="") as f:
        sw_rows = list(csv.DictReader(f))
    sw_dates = sorted({str(r.get("snapshot_date") or "") for r in sw_rows if r.get("snapshot_date")})
    sw_sha_match = bool(sw_expected_sha and digest(sw_fallback_rel) == sw_expected_sha)
if sw_status == "OK":
    sw_ok = bool(sw_expected_sha and sw_sha_match and len(sw_rows) == (sw.get("sws_aggregation") or {}).get("rows"))
    add("sw_industry_valuation", "PASS" if sw_ok else "FAIL",
        f"status=OK; date={sw.get('snapshot_date')}; rows={len(sw_rows)}; expected_rows={(sw.get('sws_aggregation') or {}).get('rows')}; sha_match={sw_sha_match}")
elif sw_status == "PARTIAL":
    # A fresh SWS aggregate can still be current when only the independent Legulegu
    # cross-check fails. Keep the overall source PARTIAL, but do not mislabel the
    # newly rebuilt SWS aggregate as a stale prior snapshot.
    sw_agg = sw.get("sws_aggregation") or {}
    sw_aggregate_current = (
        sw.get("aggregate_is_current") is True
        and sw.get("sws_aggregation_status") == "OK"
        and bool(sw_expected_sha) and sw_sha_match
        and len(sw_rows) == sw_agg.get("rows")
        and bool(sw_agg.get("spot_snapshot_date"))
        and sw_dates == [str(sw_agg.get("spot_snapshot_date"))]
    )
    if sw_aggregate_current:
        add("sw_industry_valuation", "WARN",
            f"source_status=PARTIAL; sws_aggregate=CURRENT_MODEL_ESTIMATE; spot_date={sw_agg.get('spot_snapshot_date')}; "
            f"rows={len(sw_rows)}; sha_match={sw_sha_match}; "
            f"legulegu_crosscheck={ (sw.get('legulegu_l1') or {}).get('status') }; "
            f"last_good_legulegu_reference={(sw.get('legulegu_l1') or {}).get('last_good_is_stale_reference')}; "
            "SWS current-constituent aggregation is available as a model estimate; direct Legulegu L1 comparison remains unavailable.")
    else:
        add("sw_industry_valuation", "WARN",
            f"source_status=PARTIAL; generated_at={sw.get('generated_at_utc')}; error={(sw.get('errors') or {}).get('collection', 'not recorded')}; "
            f"fallback_file={sw_fallback_rel if sw_fallback_path.is_file() else None}; fallback_rows={len(sw_rows)}; "
            f"fallback_snapshot_dates={sw_dates}; fallback_sha256={digest(sw_fallback_rel) if sw_fallback_path.is_file() else None}; "
            "Prior aggregate snapshot is reference-only and must be labelled stale in the UI; it is not counted as a successful refresh.")
else:
    add("sw_industry_valuation", "FAIL",
        f"unrecognised_status={sw_status}; audit_file=data/a-share-valuation-v2/sw-industry-current-audit.json")
pit = load_json("data/financial-standardized/pit-panel-coverage-audit.json")
pit_total = pit.get("annualFinancialMetricValues", 0)
pit_dated = pit.get("annualFinancialValuesWithAnnouncementDate", 0)
pit_missing = pit.get("annualFinancialValuesMissingAnnouncementDate", 0)
pit_ok = pit_dated + pit_missing == pit_total and pit.get("companyCount") == 49
add("pit_financial_date_reconciliation", "PASS" if pit_ok else "FAIL",
    f"companies={pit.get('companyCount')}; dated={pit_dated}/{pit_total}; missing_dates={pit_missing}; source_verification_pending={sum(v.get('financialMetricAudit',{}).get('financialSourceStatusPending',0) for v in pit.get('perCompany',{}).values())}")

# 3A. Valuation readiness and PIT source-version gates
valuation_ready = load_json("data/valuation-model/valuation-readiness-audit.json")
valuation_records = valuation_ready.get("records", [])
valuation_gates_ok = (valuation_ready.get("company_count") == 49 and len(valuation_records) == 49 and valuation_ready.get("ready_companies", 0) + valuation_ready.get("blocked_companies", 0) == 49 and all((r.get("status") == "READY") == all((r.get("gates") or {}).values()) for r in valuation_records))
add("49_company_valuation_readiness_gates", "PASS" if valuation_gates_ok else "FAIL", f"companies={len(valuation_records)}; ready={valuation_ready.get('ready_companies')}; blocked={valuation_ready.get('blocked_companies')}; every_ready_requires_all_gates={valuation_gates_ok}")
pit_version = load_json("data/financial-standardized/pit-version-audit.json")
pit_ledger_rel = pit_version.get("ledger_file")
pit_ledger_ok = bool(pit_ledger_rel and digest(pit_ledger_rel) == pit_version.get("ledger_sha256") and pit_version.get("issuer_count") == 49 and pit_version.get("record_count", 0) > 0 and pit_version.get("backtest_eligible_count") == 0)
add("pit_source_version_lineage", "PASS" if pit_ledger_ok else "FAIL", f"records={pit_version.get('record_count')}; issuers={pit_version.get('issuer_count')}; candidate_announcement_dates={pit_version.get('candidate_announcement_date_count')}; verified_first_available={pit_version.get('verified_first_available_at_count')}; historical_backtest_eligible={pit_version.get('backtest_eligible_count')}; conservative_blocked_until_vintage_proven=True")
add("pit_historical_availability_readiness", "WARN" if pit_version.get("backtest_eligible_count", 0) < pit_version.get("record_count", 0) else "PASS", f"eligible={pit_version.get('backtest_eligible_count')}/{pit_version.get('record_count')}; vendor_vintage_status={pit_version.get('version_fields_present', {}).get('provider_vintage_status')}; no_unproven_vintage_promoted")

# 4. Risk and FIRE engines
fire = load_json("data/investment-portfolio-stress-fire.json")
fire_ok = fire.get("matrix_sha256") == matrix_sha and fire.get("status") == "PASS_COMMON_SAMPLE_PROXY"
cmp = fire.get("fire_comparison_42_45_52_common_paths", {})
blocks = cmp.get("blocks", {})
plans_ok = set(blocks) == {"12", "24", "36"} and all(
    b.get("same_paths_verified") is True and b.get("same_paths_across_allocations") is True
    and set(b.get("allocations", {})) == {"42_equity", "45_equity", "52_equity"}
    for b in blocks.values()
)
legacy_fire_status = "PASS" if fire_ok and plans_ok else "WARN"
add("legacy_raw_fire_common_path_integrity", legacy_fire_status,
    f"current_raw_matrix_sha_match={fire.get('matrix_sha256')==matrix_sha}; status={fire.get('status')}; blocks={sorted(blocks)}; paths_per_cell={cmp.get('paths_per_cell')}; common_paths={plans_ok}; active_estimated_fire_layer_is_validated_separately")

# 4A. Separate estimated/alternate-source data layer and its production outputs
estimated_audit = load_json("data/investment-estimation-audit.json")
estimated_matrix_rel = "data/investment-monthly-estimated.csv"
with (ROOT / estimated_matrix_rel).open(encoding="utf-8-sig", newline="") as f:
    estimated_matrix = list(csv.DictReader(f))
estimated_dates = [r["date"] for r in estimated_matrix]
estimated_matrix_sha = digest(estimated_matrix_rel)
estimated_contiguous = bool(estimated_dates) and all(
    (int(b[:4]) * 12 + int(b[5:7]) - 1) == (int(a[:4]) * 12 + int(a[5:7]) - 1) + 1
    for a, b in zip(estimated_dates, estimated_dates[1:])
)
estimated_matrix_ok = (
    estimated_audit.get("status") == "PASS_WITH_MODELLED_PROXY"
    and estimated_audit.get("classification") == "ESTIMATED_AND_ALTERNATE_SOURCE_NOT_OFFICIAL_COMPLETE_HISTORY"
    and estimated_audit.get("estimated_matrix_sha256") == estimated_matrix_sha
    and estimated_audit.get("raw_matrix_sha256") == matrix_sha
    and estimated_audit.get("row_count") == len(estimated_matrix) == 249
    and estimated_dates[0] == "2006-02" and estimated_dates[-1] == "2026-10"
    and estimated_contiguous
)
add("estimated_monthly_matrix", "PASS" if estimated_matrix_ok else "FAIL",
    f"rows={len(estimated_matrix)}; range={estimated_dates[0]}..{estimated_dates[-1]}; continuous={estimated_contiguous}; raw_unchanged={estimated_audit.get('raw_matrix_sha256') == matrix_sha}; sha_match={estimated_audit.get('estimated_matrix_sha256') == estimated_matrix_sha}; cash_proxy_months={estimated_audit.get('cash_fallback_months')}")

# Historical risk outputs are checked only after the estimated matrix and SHA are established.
risk = load_json("data/research/portfolio-risk-dashboard-estimated.json")
risk_time = risk.get("generated_at")
risk_fresh = bool(
    risk_time and risk.get("sample", {}).get("months", 0) == 249
    and risk.get("sample", {}).get("segments") == 1
    and risk.get("matrix_sha256") == estimated_matrix_sha
    and risk.get("classification") == "ESTIMATED_AND_ALTERNATE_SOURCE_NOT_OFFICIAL_COMPLETE_HISTORY"
    and abs(sum(risk.get("target_weights", {}).values()) - 1.0) < 1e-10
)
add("estimated_portfolio_risk_engine", "PASS" if risk_fresh else "FAIL",
    f"generated_at={risk_time}; sample={risk.get('sample')}; status={risk.get('status')}; matrix_sha_match={risk.get('matrix_sha256') == estimated_matrix_sha}; weights_sum={sum(risk.get('target_weights', {}).values())}")

tail_metrics = risk.get("strategies", {}).get("annual", {})
risk_contribution = risk.get("risk_contribution", {})
liquidity_stress = risk.get("liquidity_stress", {})
advanced_risk_ok = (
    all(tail_metrics.get(k) is not None for k in (
        "historical_var_95_loss", "historical_cvar_95_loss",
        "historical_var_99_loss", "historical_cvar_99_loss"))
    and risk_contribution.get("status") == "PASS_ESTIMATED_SAMPLE_COVARIANCE"
    and len(risk_contribution.get("assets", [])) == 7
    and abs(risk_contribution.get("contribution_pct_sum", 0) - 100.0) < 1e-6
    and liquidity_stress.get("status") == "ILLUSTRATIVE_PROXY_STRESS"
    and len(liquidity_stress.get("scenarios", [])) == 4
)
add("historical_var_cvar_risk_contribution_liquidity", "PASS" if advanced_risk_ok else "FAIL",
    f"VaR95={tail_metrics.get('historical_var_95_loss')}; CVaR95={tail_metrics.get('historical_cvar_95_loss')}; "
    f"VaR99={tail_metrics.get('historical_var_99_loss')}; CVaR99={tail_metrics.get('historical_cvar_99_loss')}; "
    f"risk_contribution={risk_contribution.get('status')}/{len(risk_contribution.get('assets', []))}; "
    f"liquidity_scenarios={len(liquidity_stress.get('scenarios', []))}")

product_cost = (risk.get("cost_assumptions") or {}).get("product_level_components") or {}
required_product_costs = {
    "management_fee_bps", "custody_fee_bps", "brokerage_commission_bps", "bid_ask_spread_bps",
    "slippage_bps", "stamp_duty_and_transaction_tax", "dividend_withholding_tax",
    "fx_conversion_and_settlement_cost_bps", "tracking_difference_bps",
}
cost_disclosure_ok = set(product_cost) == required_product_costs and all(
    "UNVERIFIED" in str(v) for v in product_cost.values())
add("product_level_cost_evidence_disclosure", "PASS" if cost_disclosure_ok else "FAIL",
    f"components={len(product_cost)}; all_unverified_until_product_and_account_evidence={cost_disclosure_ok}")

estimated_backtest = load_json("data/investment-portfolio-backtest-estimated.json")
estimated_backtest_ok = (
    estimated_backtest.get("matrix_sha256") == estimated_matrix_sha
    and estimated_backtest.get("proxy_portfolio", {}).get("observations") == 249
    and estimated_backtest.get("proxy_portfolio", {}).get("segments") == 1
    and estimated_backtest.get("proxy_portfolio", {}).get("coverage_start") == "2006-02"
    and estimated_backtest.get("proxy_portfolio", {}).get("coverage_end") == "2026-10"
)
add("estimated_portfolio_backtest", "PASS" if estimated_backtest_ok else "FAIL",
    f"status={estimated_backtest.get('status')}; sample={estimated_backtest.get('proxy_portfolio')}; matrix_sha_match={estimated_backtest.get('matrix_sha256') == estimated_matrix_sha}")

estimated_fire = load_json("data/investment-portfolio-stress-fire-estimated.json")
estimated_cmp = estimated_fire.get("fire_comparison_42_45_52_common_paths", {})
estimated_blocks = estimated_cmp.get("blocks", {})
estimated_paths_ok = set(estimated_blocks) == {"12", "24", "36"} and all(
    item.get("same_paths_verified") is True
    and item.get("same_paths_across_allocations") is True
    and set(item.get("allocations", {})) == {"42_equity", "45_equity", "52_equity"}
    for item in estimated_blocks.values()
)
estimated_fire_ok = (
    estimated_fire.get("matrix_sha256") == estimated_matrix_sha
    and estimated_fire.get("status") == "PASS_COMMON_SAMPLE_PROXY"
    and estimated_fire.get("sample", {}).get("rows") == 249
    and estimated_fire.get("sample", {}).get("segments") == 1
    and estimated_fire.get("sample", {}).get("start") == "2006-02"
    and estimated_fire.get("sample", {}).get("end") == "2026-10"
    and estimated_fire.get("data_layer", {}).get("classification") == "ESTIMATED_AND_ALTERNATE_SOURCE_NOT_OFFICIAL_COMPLETE_HISTORY"
    and estimated_paths_ok
)
add("estimated_fire_engine", "PASS" if estimated_fire_ok else "FAIL",
    f"status={estimated_fire.get('status')}; sample={estimated_fire.get('sample')}; blocks={sorted(estimated_blocks)}; common_paths={estimated_paths_ok}; matrix_sha_match={estimated_fire.get('matrix_sha256') == estimated_matrix_sha}")
# 4C. Seven-asset row-level source contract and regime/FIRE robustness
asset_standard = load_json("data/asset-returns/asset-return-standard-audit.json")
asset_standard_ok = (asset_standard.get("asset_count") == 7 and asset_standard.get("row_count") == 249 * 7 and asset_standard.get("source_matrix_sha256") == estimated_matrix_sha and digest(asset_standard.get("output_file", "")) == asset_standard.get("output_sha256") and abs(asset_standard.get("asset_weights_sum", 0) - 1.0) < 1e-10)
add("seven_asset_return_provenance_standard", "PASS" if asset_standard_ok else "FAIL", f"asset_rows={asset_standard.get('row_count')}; assets={asset_standard.get('asset_count')}; source_matrix_sha_match={asset_standard.get('source_matrix_sha256') == estimated_matrix_sha}; output_sha_match={asset_standard.get('output_file') and digest(asset_standard['output_file']) == asset_standard.get('output_sha256')}; formal_strategy_eligible=false_pending_product_and_source_review")
fire_robustness = load_json("data/fire-robustness-audit.json")
fire_robustness_ok = (fire_robustness.get("source_matrix_sha256") == estimated_matrix_sha and fire_robustness.get("source_fire_sha256") == digest("data/investment-portfolio-stress-fire-estimated.json") and fire_robustness.get("sample", {}).get("months") == 249 and len(fire_robustness.get("historical_regimes", {})) == 3 and len(fire_robustness.get("deterministic_50y_stress_scenarios", {})) >= 5 and set(fire_robustness.get("block_length_sensitivity", {})) == {"42_equity", "45_equity", "52_equity"})
add("fire_regime_correlation_and_stress_robustness", "PASS" if fire_robustness_ok else "FAIL", f"regimes={list(fire_robustness.get('historical_regimes', {}))}; deterministic_scenarios={len(fire_robustness.get('deterministic_50y_stress_scenarios', {}))}; block_lengths=12/24/36; model_probability_claim=false")

foundation = load_json("data/research-data-foundation-audit.json")
csi_acquisition = foundation.get("csi_official_tri_candidate_acquisition", {})
csi_indexes = csi_acquisition.get("indexes", {})
csi_ready = (
    csi_acquisition.get("coverage_gate") == "PASS_CANDIDATE_SERIES_COLLECTED"
    and csi_acquisition.get("publication_gate") == "BLOCKED_RIGHTS_REVIEW"
    and csi_acquisition.get("rights_review_status") == "BLOCKED_PENDING_WRITTEN_CONFIRMATION"
    and csi_acquisition.get("candidate_files_committed") is False
    and csi_acquisition.get("live_matrix_promoted") is False
    and set(csi_indexes) == {"H00300", "H00905", "H00852", "H00985"}
    and all(v.get("status") == "CANDIDATE_READY" and len(v.get("candidate_sha256", "")) == 64
            and v.get("monthly_sampling_quality") == "PASS_CONSECUTIVE_MONTH_ENDS"
            and v.get("month_end_observations", 0) >= 100
            and v.get("monthly_return_observations") == v.get("month_end_observations", 0) - 1
            and v.get("calendar_months_missing") == []
            and len(v.get("monthly_candidate_sha256", "")) == 64
            for v in csi_indexes.values())
)
add("official_csi_tri_candidate_acquisition", "PASS" if csi_ready else "FAIL",
    f"coverage={csi_acquisition.get('coverage_gate')}; publication={csi_acquisition.get('publication_gate')}; "
    f"rights_review={csi_acquisition.get('rights_review_status')}; candidates={sorted(csi_indexes)}; "
    f"monthly_sampling={ {k:v.get('monthly_sampling_quality') for k,v in csi_indexes.items()} }; "
    f"candidates_committed={csi_acquisition.get('candidate_files_committed')}; "
    f"promoted={csi_acquisition.get('live_matrix_promoted')}")

h00300_overlap = csi_acquisition.get("h00300_overlap_reconciliation", {})
overlap_ok = (
    h00300_overlap.get("status") == "COMPARISON_COMPLETE_REVIEW_REQUIRED"
    and h00300_overlap.get("overlap_observations", 0) >= 200
    and len(h00300_overlap.get("source_matrix_sha256", "")) == 64
    and isinstance(h00300_overlap.get("correlation"), (int, float))
    and -1 <= h00300_overlap.get("correlation") <= 1
    and h00300_overlap.get("mean_absolute_error_pp", -1) >= 0
    and h00300_overlap.get("rmse_pp", -1) >= 0
    and h00300_overlap.get("independence_assessment", "").startswith("NOT_PROVEN")
)
add("official_csi_h00300_overlap_comparison", "PASS" if overlap_ok else "FAIL",
    f"overlap={h00300_overlap.get('overlap_observations')}; range={h00300_overlap.get('overlap_start')}..{h00300_overlap.get('overlap_end')}; "
    f"corr={h00300_overlap.get('correlation')}; MAE_pp={h00300_overlap.get('mean_absolute_error_pp')}; "
    f"P95_abs_error_pp={h00300_overlap.get('p95_absolute_error_pp')}; max_abs_error_pp={h00300_overlap.get('max_absolute_error_pp')}; "
    f"independence={h00300_overlap.get('independence_assessment')}; "
    f"source_matrix_sha256={h00300_overlap.get('source_matrix_sha256')}")

hsi_item = next((x for x in foundation.get("official_index_total_returns", []) if x.get("index") == "恒生指数"), {})
hsi_meta = hsi_item.get("provider_metadata", {})
hsi_confirmed = (
    hsi_item.get("status") == "SUBSCRIPTION_REQUIRED_NOT_ACQUIRED"
    and hsi_item.get("observations", {}).get("count") == 0
    and hsi_meta.get("launch_date") == "2004-10-11"
    and hsi_meta.get("backdated_to") == "1990-01-02"
    and hsi_meta.get("daily_close_data_available_from") == "2004-10-11"
)
add("official_hsi_tri_product_and_subscription_status", "PASS" if hsi_confirmed else "FAIL",
    f"status={hsi_item.get('status')}; current_matrix_observations={hsi_item.get('observations', {}).get('count')}; "
    f"launch={hsi_meta.get('launch_date')}; backdated_to={hsi_meta.get('backdated_to')}; "
    f"daily_close_available_from={hsi_meta.get('daily_close_data_available_from')}")
# 4B. Exchange margin and ETF source tiers (official observations vs third-party estimates)
exchange_summary = load_json("data/contrarian/official-exchange-status-summary.json")
sse_margin = load_json("data/contrarian/sse-margin-daily.json")
proxy_margin = load_json("data/contrarian/market-margin-estimated-proxy.json")
proxy_qa = load_json("data/contrarian/market-margin-estimated-proxy-qa.json")
etf_source = load_json("data/contrarian/official-etf-shares-daily.json")
etf_qa = load_json("data/contrarian/official-etf-shares-qa.json")

sse_rows = sse_margin.get("rows", [])
sse_dates = [str(x.get("date", "")) for x in sse_rows]
sse_ok = (
    len(sse_rows) >= 3000
    and sse_margin.get("data_tier") == "official_exchange"
    and sse_margin.get("is_official") is True
    and sse_margin.get("strategy_eligible") is False
    and sse_dates == sorted(set(sse_dates))
    and sse_dates[0] == "2010-03-31"
    and sse_dates[-1] >= "2026-12-29"
)
add("official_sse_margin_history", "PASS" if sse_ok else "FAIL",
    f"rows={len(sse_rows)}; range={min(sse_dates) if sse_dates else None}..{max(sse_dates) if sse_dates else None}; "
    f"tier={sse_margin.get('data_tier')}; is_official={sse_margin.get('is_official')}; "
    f"strategy_eligible={sse_margin.get('strategy_eligible')}; ordered_unique={sse_dates == sorted(set(sse_dates))}")

proxy_rows = proxy_margin.get("rows", [])
proxy_checks = proxy_qa.get("checks", {})
proxy_summary = exchange_summary.get("margin_residual_estimate", {})
proxy_ok = (
    proxy_qa.get("status") == "PASS"
    and bool(proxy_checks) and all(proxy_checks.values())
    and len(proxy_rows) >= 3000
    and proxy_summary.get("status") == "PASS"
    and proxy_margin.get("data_tier") == "third_party_derived_estimate"
    and proxy_margin.get("is_official") is False
    and proxy_margin.get("strategy_eligible") is False
    and proxy_summary.get("is_official") is False
    and proxy_summary.get("strategy_eligible") is False
    and proxy_summary.get("flagged_rows") == 0
    and proxy_summary.get("volume_fields_remain_null") is True
)
add("separate_szse_margin_residual_proxy", "PASS" if proxy_ok else "FAIL",
    f"rows={len(proxy_rows)}; qa={proxy_qa.get('status')}; checks_passed={sum(v is True for v in proxy_checks.values())}/{len(proxy_checks)}; "
    f"tier={proxy_margin.get('data_tier')}; official={proxy_margin.get('is_official')}; "
    f"strategy_eligible={proxy_margin.get('strategy_eligible')}; flagged={proxy_summary.get('flagged_rows')}; "
    f"short_volume_fields_null={proxy_summary.get('volume_fields_remain_null')}")
source_refresh = (
    exchange_summary.get("margin_residual_estimate", {}).get("source_refresh")
    or proxy_summary.get("source_refresh", {})
)
refresh_states = {k: v.get("status") for k, v in source_refresh.items() if isinstance(v, dict)}
refresh_valid = (
    set(refresh_states) >= {"sse", "eastmoney"}
    and all(v in {"FRESH", "REUSED_VERIFIED_CACHE"} for v in refresh_states.values())
    and all(source_refresh[k].get("rows", 0) >= 3000 for k in ("sse", "eastmoney"))
)
refresh_status = "PASS" if refresh_valid else ("WARN" if not source_refresh else "FAIL")
add("margin_source_refresh_provenance", refresh_status,
    f"source_states={refresh_states}; "
    f"SSE_last={source_refresh.get('sse', {}).get('last')}; "
    f"Eastmoney_last={source_refresh.get('eastmoney', {}).get('last')}; "
    f"cache_policy={source_refresh.get('cache_policy', 'not recorded')}")

szse_summary = exchange_summary.get("official_margin", {}).get("szse", {})
szse_status = szse_summary.get("status")
szse_paired = szse_summary.get("daily_paired_market_rows", 0)
if szse_status == "COMPLETE" and szse_paired >= 3000:
    szse_check_status = "PASS"
elif szse_status == "NOT_COMPLETE" and szse_paired < 3000:
    szse_check_status = "WARN"
else:
    szse_check_status = "FAIL"
add("official_szse_margin_history_completeness", szse_check_status,
    f"status={szse_status}; paired_official_market_rows={szse_paired}; "
    f"checkpoint_rows={szse_summary.get('progress_checkpoint_rows')}; "
    f"pending_dates={szse_summary.get('progress_checkpoint_pending')}; "
    "No undated bulk-array alignment or third-party residual is promoted to official SZSE data.")

etf_rows = etf_source.get("rows", [])
etf_checks = etf_qa.get("checks", {})
etf_coverage = etf_qa.get("per_code_coverage", {})
etf_summary = exchange_summary.get("official_etf_shares", {})
etf_ok = (
    etf_qa.get("status") == "PASS"
    and bool(etf_checks) and all(etf_checks.values())
    and not etf_qa.get("warnings")
    and len(etf_rows) >= 15000
    and etf_summary.get("status") == "PASS"
    and set(etf_summary.get("codes", [])) == {"159915", "510050", "510300", "510500", "512100", "588000"}
    and all(v.get("trading_day_coverage", 0) >= 0.98 for v in etf_coverage.values())
    and etf_source.get("official_data_available_from", {}).get("512100") == "2016-11-04"
)
add("official_etf_shares_history", "PASS" if etf_ok else "FAIL",
    f"rows={len(etf_rows)}; qa={etf_qa.get('status')}; checks_passed={sum(v is True for v in etf_checks.values())}/{len(etf_checks)}; "
    f"warnings={len(etf_qa.get('warnings', []))}; codes={etf_summary.get('codes')}; "
    f"512100_archive_start={etf_source.get('official_data_available_from', {}).get('512100')}")

summary_status = exchange_summary.get("overall_status")
summary_consistent = (
    (summary_status == "PARTIAL_OFFICIAL_SZSE_MISSING_ESTIMATED_PROXY_VALIDATED" and szse_status == "NOT_COMPLETE")
    or (summary_status == "PASS_OFFICIAL_SSE_SZSE_AND_PROXY_VALIDATED" and szse_status == "COMPLETE")
)
add("official_vs_estimated_exchange_tier_summary", "PASS" if summary_consistent and proxy_ok and etf_ok else "FAIL",
    f"summary_status={summary_status}; SSE={exchange_summary.get('official_margin', {}).get('sse', {}).get('status')}; "
    f"SZSE={szse_status}; residual_proxy={proxy_summary.get('status')}; official_ETF={etf_summary.get('status')}")

add("official_data_completeness", "WARN",
    "Official HSI TRI product is confirmed but raw history is not acquired/subscribed; CSI H00905/H00852/H00985 daily candidates passed source/coverage QA but remain unlicensed and unpromoted. Complete licensed historical constituent weights and source-verified PIT financials are still unavailable. The active dashboard uses a separately audited estimated/proxy layer; its outputs are operational model results, not official complete-index backtests.")

# 5. Website display and export wiring
control = (ROOT / "articles/investment-control-center.html").read_text(encoding="utf-8")
decision = (ROOT / "articles/investment-decision-engine.html").read_text(encoding="utf-8")
required = ["../data/macro-dashboard.json", "investment-portfolio-stress-fire-estimated.json",
            "id=\"calcBtn\"", "id=\"exportBtn\"", "id=\"exportRebBtn\"",
            "new Blob", "URL.createObjectURL", "id=\"fireComparisonRows\""]
ui_ok = all(x in control for x in required)
add("control_center_data_and_export_wiring", "PASS" if ui_ok else "FAIL",
    f"required_tokens={len(required)}; passed={sum(x in control for x in required)}; macro_cards={control.count('macroCards')}; fire_rows={control.count('fireComparisonRows')}")
decision_ok = all(x in decision for x in [
    'id="runDecision"', 'id="exportAll"', 'id="importBackupBtn"', 'id="backupFile"',
    "ym-investment-decision-backup", "crypto.subtle.digest", "SHA-256", "location.reload()"
])
add("decision_engine_export_restore_wiring", "PASS" if decision_ok else "FAIL",
    f"versioned_checksummed_backup_and_restore_controls={decision_ok}")
label_ok = "251个统一月份" in control and "226个月" in control
add("control_center_coverage_labels", "PASS" if label_ok else "FAIL",
    f"manifest_rows={manifest.get('row_count')}; page_updated={label_ok}")

cape_summary = load_json("data/research/cape_rule_calibration.json")
cape_monthly_rel = "data/research/cape_rule_calibration_monthly.csv"
cape_oos = cape_summary.get("out_of_sample_evaluation", {})
cape_windows = cape_oos.get("windows", {})
cape_ok = (
    cape_summary.get("status") == "PILOT_ONLY_NOT_GLOBAL_POLICY"
    and cape_summary.get("sample", {}).get("segments_used_for_headline") == 1
    and cape_summary.get("sample", {}).get("months", 0) >= 60
    and cape_oos.get("thresholds_tuned_on_test") is False
    and cape_windows.get("train", {}).get("months", 0) >= 18
    and cape_windows.get("validation", {}).get("months", 0) >= 18
    and cape_windows.get("test", {}).get("months", 0) >= 24
    and cape_oos.get("status") == "PASS_MINIMUM_CHRONOLOGICAL_TEST_SAMPLE"
    and (ROOT / cape_monthly_rel).is_file()
)
add("valuation_rule_chronological_out_of_sample", "PASS" if cape_ok else "WARN",
    f"sample={cape_summary.get('sample')}; oos_status={cape_oos.get('status')}; "
    f"train={cape_windows.get('train', {}).get('months')}; validation={cape_windows.get('validation', {}).get('months')}; "
    f"test={cape_windows.get('test', {}).get('months')}; pilot_only=true")

# 6. Consolidated known limitations
investability = load_json("data/asset-returns/investability-readiness-audit.json")
investability_ok = (
    investability.get("formal_strategy_eligible") is False
    and investability.get("formal_backtest_eligible_rows", -1) == 0
    and investability.get("asset_count") == 7
    and bool(investability.get("blocking_gaps"))
    and investability.get("classification") == "ESTIMATED_PROXY_RESEARCH_ONLY"
)
add("formal_investability_readiness_gate", "PASS" if investability_ok else "FAIL",
    f"classification={investability.get('classification')}; formal_backtest_eligible_rows={investability.get('formal_backtest_eligible_rows')}; "
    f"formal_strategy_eligible={investability.get('formal_strategy_eligible')}; blockers={len(investability.get('blocking_gaps', []))}; "
    "PASS means the system correctly blocks unsupported formal-strategy claims, not that the portfolio is investable.")

add("research_foundation_status", "WARN" if foundation.get("overall_status") == "PARTIAL" else "FAIL",
    f"overall={foundation.get('overall_status')}; common={foundation.get('common_sample',{}).get('common_observations')}; PIT={foundation.get('point_in_time_financials',{}).get('values_with_announcement_dates')}/{foundation.get('point_in_time_financials',{}).get('annual_financial_metric_values')}; membership={foundation.get('historical_index_constituents',{}).get('status')}; weights={foundation.get('historical_index_constituents',{}).get('normalized_schema',{}).get('weight_data_rows')}")
for gap in foundation.get("blocking_gaps", []):
    warnings.append(gap)

report = {
    "schema_version": "1.1.0",
    "generated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    "tested_commit_sha": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
    "overall_status": "FAIL" if failures else "PARTIAL",
    "checks_passed": sum(x["status"] == "PASS" for x in checks),
    "checks_warned": sum(x["status"] == "WARN" for x in checks),
    "checks_failed": len(failures),
    "checks": checks,
    "failed_checks": failures,
    "known_blockers": warnings,
    "source_hashes": {
        matrix_path: matrix_sha,
        portfolio_rel: portfolio_sha,
        "data/investment-portfolio-stress-fire.json": digest("data/investment-portfolio-stress-fire.json"),
        "data/investment-monthly-estimated.csv": estimated_matrix_sha,
        "data/investment-estimation-audit.json": digest("data/investment-estimation-audit.json"),
        "data/investment-portfolio-backtest-estimated.json": digest("data/investment-portfolio-backtest-estimated.json"),
        "data/investment-portfolio-stress-fire-estimated.json": digest("data/investment-portfolio-stress-fire-estimated.json"),
        "data/research/portfolio-risk-dashboard-estimated.json": digest("data/research/portfolio-risk-dashboard-estimated.json"),
        "data/research/cape_rule_calibration.json": digest("data/research/cape_rule_calibration.json"),
        "data/research/cape_rule_calibration_monthly.csv": digest("data/research/cape_rule_calibration_monthly.csv"),
        "data/research-data-foundation-audit.json": digest("data/research-data-foundation-audit.json"),
        "data/index-pit/cn/csi-tri-source-audit.json": digest("data/index-pit/cn/csi-tri-source-audit.json"),
        "data/index-pit/cn/csi-tri-license-audit.md": digest("data/index-pit/cn/csi-tri-license-audit.md"),
        "data/research/hang_seng_tri_license_audit.md": digest("data/research/hang_seng_tri_license_audit.md"),
        "data/research/index_data_acquisition_status.csv": digest("data/research/index_data_acquisition_status.csv"),
        "data/macro-dashboard.json": digest("data/macro-dashboard.json"),
        "data/contrarian/sse-margin-daily.json": digest("data/contrarian/sse-margin-daily.json"),
        "data/contrarian/market-margin-estimated-proxy.json": digest("data/contrarian/market-margin-estimated-proxy.json"),
        "data/contrarian/market-margin-estimated-proxy-qa.json": digest("data/contrarian/market-margin-estimated-proxy-qa.json"),
        "data/contrarian/official-etf-shares-daily.json": digest("data/contrarian/official-etf-shares-daily.json"),
        "data/contrarian/official-etf-shares-qa.json": digest("data/contrarian/official-etf-shares-qa.json"),
        "data/contrarian/official-exchange-status-summary.json": digest("data/contrarian/official-exchange-status-summary.json"),
        "data/asset-returns/asset-return-panel-standard-v1.csv": digest("data/asset-returns/asset-return-panel-standard-v1.csv"),
        "data/asset-returns/asset-return-standard-audit.json": digest("data/asset-returns/asset-return-standard-audit.json"),
        "data/valuation-model/valuation-readiness-audit.json": digest("data/valuation-model/valuation-readiness-audit.json"),
        "data/financial-standardized/pit-source-version-ledger.csv": digest("data/financial-standardized/pit-source-version-ledger.csv"),
        "data/financial-standardized/pit-version-audit.json": digest("data/financial-standardized/pit-version-audit.json"),
        "data/fire-robustness-audit.json": digest("data/fire-robustness-audit.json"),
        "data/asset-returns/investability-readiness-audit.json": digest("data/asset-returns/investability-readiness-audit.json"),
    },
    "interpretation": "A successful technical acceptance does not upgrade proxy data to official index data, prove redistribution rights, or remove look-ahead and execution-cost limitations."
}
out = DATA / "system-e2e-acceptance-report.json"
out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print(json.dumps({"report": str(out.relative_to(ROOT)), "overall_status": report["overall_status"],
                  "checks_passed": report["checks_passed"], "checks_warned": report["checks_warned"],
                  "checks_failed": report["checks_failed"], "failed_checks": failures,
                  "known_blocker_count": len(warnings)}, ensure_ascii=False, indent=2))
if failures:
    sys.exit(1)
