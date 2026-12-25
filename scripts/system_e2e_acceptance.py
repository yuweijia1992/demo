#!/usr/bin/env python3
"""Consolidated end-to-end acceptance report for the investment research site."""
from __future__ import annotations
import csv, hashlib, json, re, sys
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
add("macro_observation_dates", "PASS" if macro_dates and all(re.match(r"^\\d{4}-\\d{2}-\\d{2}$", str(x)) or "/" in str(x) for x in macro_dates) else "FAIL",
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
sw = load_json("data/a-share-valuation-v2/sw-industry-current-audit.json")
sw_ok = digest(sw["aggregated_output"]) == sw.get("aggregated_output_sha256")
with (ROOT / sw["aggregated_output"]).open(encoding="utf-8-sig", newline="") as f:
    sw_rows = sum(1 for _ in csv.DictReader(f))
add("sw_industry_valuation", "PASS" if sw_ok and sw_rows == sw.get("sws_aggregation", {}).get("rows") else "FAIL",
    f"date={sw.get('snapshot_date')}; rows={sw_rows}; sha_match={sw_ok}")
pit = load_json("data/financial-standardized/pit-panel-coverage-audit.json")
pit_total = pit.get("annualFinancialMetricValues", 0)
pit_dated = pit.get("annualFinancialValuesWithAnnouncementDate", 0)
pit_missing = pit.get("annualFinancialValuesMissingAnnouncementDate", 0)
pit_ok = pit_dated + pit_missing == pit_total and pit.get("companyCount") == 49
add("pit_financial_date_reconciliation", "PASS" if pit_ok else "FAIL",
    f"companies={pit.get('companyCount')}; dated={pit_dated}/{pit_total}; missing_dates={pit_missing}; source_verification_pending={sum(v.get('financialMetricAudit',{}).get('financialSourceStatusPending',0) for v in pit.get('perCompany',{}).values())}")

# 4. Risk and FIRE engines
risk = load_json("data/research/portfolio-risk-dashboard.json")
risk_time = risk.get("generated_at")
risk_fresh = bool(risk_time and risk.get("sample", {}).get("months", 0) >= 120)
add("portfolio_risk_engine", "PASS" if risk_fresh else "FAIL",
    f"generated_at={risk_time}; sample={risk.get('sample')}; status={risk.get('status')}")
fire = load_json("data/investment-portfolio-stress-fire.json")
fire_ok = fire.get("matrix_sha256") == matrix_sha and fire.get("status") == "PASS_COMMON_SAMPLE_PROXY"
cmp = fire.get("fire_comparison_42_45_52_common_paths", {})
blocks = cmp.get("blocks", {})
plans_ok = set(blocks) == {"12", "24", "36"} and all(
    b.get("same_paths_verified") is True and b.get("same_paths_across_allocations") is True
    and set(b.get("allocations", {})) == {"42_equity", "45_equity", "52_equity"}
    for b in blocks.values()
)
add("fire_common_path_integrity", "PASS" if fire_ok and plans_ok else "FAIL",
    f"matrix_sha_match={fire.get('matrix_sha256')==matrix_sha}; status={fire.get('status')}; blocks={sorted(blocks)}; paths_per_cell={cmp.get('paths_per_cell')}; common_paths={plans_ok}")
add("official_data_completeness", "WARN",
    "Official HSI TRI remains absent; H00905/H00852/H00985 licensed full history and China/HK historical constituent weights are missing. The FIRE result is a proxy-sample model, not a full official-index backtest.")

# 5. Website display and export wiring
control = (ROOT / "articles/investment-control-center.html").read_text(encoding="utf-8")
decision = (ROOT / "articles/investment-decision-engine.html").read_text(encoding="utf-8")
required = ["../data/macro-dashboard.json", "investment-portfolio-stress-fire.json",
            "id=\"calcBtn\"", "id=\"exportBtn\"", "id=\"exportRebBtn\"",
            "new Blob", "URL.createObjectURL", "id=\"fireComparisonRows\""]
ui_ok = all(x in control for x in required)
add("control_center_data_and_export_wiring", "PASS" if ui_ok else "FAIL",
    f"required_tokens={len(required)}; passed={sum(x in control for x in required)}; macro_cards={control.count('macroCards')}; fire_rows={control.count('fireComparisonRows')}")
decision_ok = all(x in decision for x in ['id="runDecision"', 'id="exportAll"', 'URL.createObjectURL'])
add("decision_engine_export_wiring", "PASS" if decision_ok else "FAIL",
    f"decision_and_export_controls={decision_ok}")
label_ok = "251个统一月份" in control and "226个月" in control
add("control_center_coverage_labels", "PASS" if label_ok else "FAIL",
    f"manifest_rows={manifest.get('row_count')}; page_updated={label_ok}")

# 6. Consolidated known limitations
foundation = load_json("data/research-data-foundation-audit.json")
add("research_foundation_status", "WARN" if foundation.get("overall_status") == "PARTIAL" else "FAIL",
    f"overall={foundation.get('overall_status')}; common={foundation.get('common_sample',{}).get('common_observations')}; PIT={foundation.get('point_in_time_financials',{}).get('values_with_announcement_dates')}/{foundation.get('point_in_time_financials',{}).get('annual_financial_metric_values')}; membership={foundation.get('historical_index_constituents',{}).get('status')}; weights={foundation.get('historical_index_constituents',{}).get('normalized_schema',{}).get('weight_data_rows')}")
for gap in foundation.get("blocking_gaps", []):
    warnings.append(gap)

report = {
    "schema_version": "1.0.0",
    "generated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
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
        "data/macro-dashboard.json": digest("data/macro-dashboard.json"),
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
