#!/usr/bin/env python3
"""Build a source-aware readiness audit for the five investment research data layers.

This is an audit, not a data synthesizer: missing or unlicensed series remain missing.
"""
from __future__ import annotations
import csv, hashlib, json, math
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
OUT = DATA / "research-data-foundation-audit.json"
WEIGHTS = {
    "csi300_total_return_pct": 0.20,
    "cn_dividend_etf_510880_total_return_cny_pct": 0.14,
    "hang_seng_etf_2800_total_return_cny_pct": 0.08,
    "sp500_total_return_cny_pct": 0.10,
    "china_bond_wealth_return_cny_pct": 0.28,
    "gold_cny_return_pct": 0.10,
    "cny_cash_return_pct": 0.10,
}
QUARANTINED = {"2016-09"}

def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()

def read_json(rel: str):
    p = ROOT / rel
    if not p.exists():
        raise RuntimeError(f"Required audit input missing: {rel}")
    return json.loads(p.read_text(encoding="utf-8"))

def read_csv(rel: str):
    p = ROOT / rel
    if not p.exists():
        raise RuntimeError(f"Required CSV input missing: {rel}")
    with p.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))

def number(value):
    try:
        x = float(value)
        return x if math.isfinite(x) else None
    except (TypeError, ValueError):
        return None

def contiguous_segments(months):
    groups, current, prior = [], [], None
    for month in months:
        y, m = map(int, month.split("-"))
        serial = y * 12 + m - 1
        if prior is not None and serial != prior + 1:
            if current:
                groups.append(current)
            current = []
        current.append(month)
        prior = serial
    if current:
        groups.append(current)
    return groups

def main():
    manifest = read_json("data/investment-monthly-manifest.json")
    backtest = read_json("data/investment-portfolio-backtest.json")
    pit = read_json("data/financial-standardized/pit-panel-coverage-audit.json")
    hsi = read_json("data/index-pit/hk/hsi-monthly-roundup-audit.json")
    csi_tri = read_json("data/index-pit/cn/csi-tri-source-audit.json")
    sec = read_json("data/index-pit/us/financial-facts-pit-audit.json")
    fsds = read_json("data/index-pit/us/sec-fsds-pilot-audit.json")
    licensing = read_json("data/a-share-v2/index-data-licensing-register.json")
    assets = read_json("data/a-share-v2/existing-assets-audit.json")
    matrix_rel = "data/investment-monthly.csv"
    portfolio_rel = "data/investment-portfolio-monthly.csv"
    matrix = read_csv(matrix_rel)
    portfolio = read_csv(portfolio_rel)
    matrix_path, portfolio_path = ROOT / matrix_rel, ROOT / portfolio_rel
    manifest_path = ROOT / "data/investment-monthly-manifest.json"

    # Rebuild the monthly proxy series from the seven source legs and CPI.
    expected = []
    for row in matrix:
        month = row["date"]
        if month in QUARANTINED:
            continue
        legs = {field: number(row.get(field)) for field in WEIGHTS}
        cpi = number(row.get("china_cpi_mom_pct"))
        if cpi is None or any(v is None for v in legs.values()):
            continue
        nominal = sum(WEIGHTS[k] * (legs[k] / 100.0) for k in WEIGHTS)
        real = (1.0 + nominal) / (1.0 + cpi / 100.0) - 1.0
        expected.append((month, nominal * 100.0, cpi, real * 100.0))
    actual = [(r["month"], number(r["nominal_return_cny_pct"]),
               number(r["china_cpi_mom_pct"]), number(r["real_return_cny_pct"]))
              for r in portfolio]
    if len(expected) != len(actual):
        raise RuntimeError(f"Portfolio common-sample row mismatch: expected {len(expected)}, got {len(actual)}")
    for i, (e, a) in enumerate(zip(expected, actual)):
        if e[0] != a[0] or any(v is None for v in a[1:]) or any(abs(e[j] - a[j]) > 1e-7 for j in range(1, 4)):
            raise RuntimeError(f"Portfolio matrix does not reproduce from source legs at row {i}: {e} vs {a}")
    months = [r[0] for r in expected]
    segments = contiguous_segments(months)
    if len(segments) != 2:
        raise RuntimeError(f"Expected two contiguous proxy sample segments; found {len(segments)}")
    if sha(portfolio_path) != backtest.get("portfolio_monthly_sha256"):
        raise RuntimeError("Portfolio monthly CSV SHA256 does not match backtest manifest")
    if sha(matrix_path) != backtest.get("matrix_sha256"):
        raise RuntimeError("Source monthly matrix SHA256 does not match backtest manifest")

    coverage = manifest.get("coverage_audit", {})
    def cov(field):
        return coverage.get(field, {"count": 0, "start": None, "end": None})
    h00300_overlap = csi_tri.get("indexes", {}).get("H00300", {}).get("overlap_reconciliation", {})
    official_index_series = [
        {"index": "沪深300", "code": "H00300", "field": "csi300_total_return_pct",
         "observations": cov("csi300_total_return_pct"), "evidence": "third_party_archived_official_series_reference_plus_official_endpoint_overlap_audit",
         "status": "PARTIAL_SOURCE_VERIFICATION",
         "overlap_reconciliation": h00300_overlap,
         "limitation": "已有第三方归档月度序列与中证指数官方H00300全收益候选日线/月末收益进行重叠期差异审计；该审计不替代源文件授权、完整历史交付或指数方法版本核验，候选数据不自动替换生产序列。"},
        {"index": "标普500", "code": "^SP500TR", "field": "sp500_total_return_cny_pct",
         "observations": cov("sp500_total_return_cny_pct"), "evidence": "third_party_archived_official_index_series",
         "status": "PARTIAL", "limitation": "官方指数总回报定义的第三方归档序列，人民币回报另经USD/CNY换算；仍需独立官方源及再分发权复核。"},
        {"index": "恒生指数", "code": "HSIDV", "field": "hang_seng_total_return_cny_pct",
         "observations": cov("hang_seng_total_return_cny_pct"), "evidence": "official_series_confirmed_subscription_required",
         "status": "SUBSCRIPTION_REQUIRED_NOT_ACQUIRED",
         "provider_metadata": {"launch_date": "2004-10-11", "backdated_to": "1990-01-02", "daily_close_data_available_from": "2004-10-11", "published_subscription_basis": "HKD 1,000 per consecutive 5 years"},
         "limitation": "官方HSI Gross TRI已确认存在；Launch Date 2004-10-11、Backdated to 1990-01-02。官方日收盘订阅起点为2004-10-11，尚未取得数据与授权；项目矩阵仍为0条，2800.HK继续单独作为ETF代理。"},
        {"index": "中证500", "code": "H00905", "field": None,
         "observations": {"count": 0, "start": None, "end": None}, "evidence": "official_provider_daily_candidate_collected_not_promoted",
         "status": "CANDIDATE_READY_RIGHTS_REVIEW_BLOCKED", "candidate_history": csi_tri.get("indexes", {}).get("H00905", {}),
         "limitation": "中证指数官方接口已返回全收益候选日线；候选文件留在临时运行环境，未进入公开仓库或正式组合矩阵；尚待授权、月末采样和独立方法核验。"},
        {"index": "中证1000", "code": "H00852", "field": None,
         "observations": {"count": 0, "start": None, "end": None}, "evidence": "official_provider_daily_candidate_collected_not_promoted",
         "status": "CANDIDATE_READY_RIGHTS_REVIEW_BLOCKED", "candidate_history": csi_tri.get("indexes", {}).get("H00852", {}),
         "limitation": "中证指数官方接口已返回全收益候选日线；候选文件留在临时运行环境，未进入公开仓库或正式组合矩阵；尚待授权、月末采样和独立方法核验。"},
        {"index": "中证全指", "code": "H00985", "field": None,
         "observations": {"count": 0, "start": None, "end": None}, "evidence": "official_provider_daily_candidate_collected_not_promoted",
         "status": "CANDIDATE_READY_RIGHTS_REVIEW_BLOCKED", "candidate_history": csi_tri.get("indexes", {}).get("H00985", {}),
         "limitation": "中证指数官方接口已返回全收益候选日线；候选文件留在临时运行环境，未进入公开仓库或正式组合矩阵；尚待授权、月末采样和独立方法核验。"},
    ]

    # Historical index membership coverage: existing US datasets only.
    sp = read_csv("data/index-pit/us/sp500-membership-intervals-fja.csv")
    ndx = read_csv("data/index-pit/us/nasdaq100-membership-snapshots-wikipedia.csv")
    sp_starts = [r.get("start_date") for r in sp if r.get("start_date")]
    sp_ends = [r.get("end_date") for r in sp if r.get("end_date")]
    sp_tickers = sorted({r.get("ticker") for r in sp if r.get("ticker")})
    ndx_dates = sorted({r.get("date") for r in ndx if r.get("date")})
    ndx_sizes = [len([x for x in (r.get("tickers") or "").split(",") if x]) for r in ndx]
    membership = {
        "status": "PARTIAL_US_ONLY",
        "sp500": {"source_file": "data/index-pit/us/sp500-membership-intervals-fja.csv",
                  "rows": len(sp), "unique_tickers": len(sp_tickers),
                  "first_start_date": min(sp_starts) if sp_starts else None,
                  "last_known_end_date": max(sp_ends) if sp_ends else None,
                  "open_membership_intervals": sum(not r.get("end_date") for r in sp),
                  "source_label": "FJA membership interval dataset (as stored)",
                  "license_and_original_source_audit": "NOT_VERIFIED"},
        "nasdaq100": {"source_file": "data/index-pit/us/nasdaq100-membership-snapshots-wikipedia.csv",
                      "snapshot_count": len(ndx), "first_snapshot": ndx_dates[0] if ndx_dates else None,
                      "last_snapshot": ndx_dates[-1] if ndx_dates else None,
                      "minimum_snapshot_constituents": min(ndx_sizes) if ndx_sizes else None,
                      "maximum_snapshot_constituents": max(ndx_sizes) if ndx_sizes else None,
                      "source_label": "Wikipedia snapshots (as filename; row-level source URLs absent)",
                      "license_and_original_source_audit": "NOT_VERIFIED"},
        "china_hong_kong_indices": {"status": "MISSING",
          "indices": ["沪深300", "中证500", "中证1000", "中证全指", "恒生指数", "恒生科技"],
          "note": "The normalized membership/weight schema exists, but no historical China/HK membership interval or constituent-weight rows are populated."},
        "limitations": ["S&P 500 intervals and Nasdaq-100 snapshots are not a complete global historical constituent database.",
                        "Nasdaq-100 data are irregular snapshots, not a complete effective-date event ledger.",
                        "No historical index constituent weights are present in the two source CSVs.",
                        "Survivorship-bias control is therefore not yet available for China/HK strategies."]}

    # Consume the normalized, source-semantic-preserving membership ledger.
    norm_audit = read_json("data/index-pit/normalized/membership-normalization-audit.json")
    norm_members = read_csv("data/index-pit/normalized/index-membership-us.csv")
    norm_weights = read_csv("data/index-pit/normalized/index-weights-us.csv")
    sp_norm = norm_audit.get("source_datasets", {}).get("sp500", {})
    membership["sp500"].update({
        "source_label": sp_norm.get("source_provider_label"),
        "source_url": sp_norm.get("source_url"),
        "license_and_original_source_audit": "UPSTREAM_REPOSITORY_MIT_LICENSE_VERIFIED; NOT_AN_OFFICIAL_S&P_PROVIDER_FEED",
        "rows": sp_norm.get("normalized_interval_rows"),
        "unique_tickers": sp_norm.get("unique_tickers"),
        "first_start_date": sp_norm.get("first_start"),
        "last_known_end_date": sp_norm.get("last_end"),
        "open_membership_intervals": sp_norm.get("open_intervals"),
        "raw_sha256": sp_norm.get("raw_sha256")
    })
    membership["normalized_schema"] = {
        "membership_file": "data/index-pit/normalized/index-membership-us.csv",
        "membership_rows": len(norm_members),
        "sp500_interval_rows": sum(r.get("index_id") == "SP500" for r in norm_members),
        "sp500_source_license": norm_audit.get("source_datasets", {}).get("sp500", {}).get("license"),
        "sp500_source_url": norm_audit.get("source_datasets", {}).get("sp500", {}).get("source_url"),
        "sp500_raw_sha256": norm_audit.get("source_datasets", {}).get("sp500", {}).get("raw_sha256"),
        "nasdaq100_snapshot_membership_rows": sum(r.get("index_id") == "NDX100" for r in norm_members),
        "nasdaq100_snapshots": norm_audit.get("source_datasets", {}).get("nasdaq100", {}).get("snapshot_count"),
        "nasdaq100_unique_tickers": norm_audit.get("source_datasets", {}).get("nasdaq100", {}).get("unique_tickers"),
        "weight_file": "data/index-pit/normalized/index-weights-us.csv",
        "weight_data_rows": len(norm_weights),
        "weight_status": norm_audit.get("weights", {}).get("status"),
        "provenance_status": "PARTIAL_SOURCE_PROVENANCE",
        "normalization_audit": "data/index-pit/normalized/membership-normalization-audit.json"
    }
    if membership["normalized_schema"]["membership_rows"] != 12955:
        raise RuntimeError("Normalized membership row count changed; review source revisions and acceptance tests")
    if len(norm_weights) != 0:
        raise RuntimeError("Weights unexpectedly appeared; require source provenance and review before accepting")

    total_values = int(pit.get("annualFinancialMetricValues", 0))
    dated_values = int(pit.get("annualFinancialValuesWithAnnouncementDate", 0))
    missing_dates = int(pit.get("annualFinancialValuesMissingAnnouncementDate", 0))
    if dated_values + missing_dates != total_values:
        raise RuntimeError("PIT announcement-date counts do not reconcile")
    pending = sum(int(v.get("financialMetricAudit", {}).get("financialSourceStatusPending", 0))
                  for v in (pit.get("perCompany") or {}).values())
    pit_layer = {
        "status": "PARTIAL_UNVERIFIED",
        "companies": pit.get("companyCount"),
        "valuation_monthly_rows": pit.get("valuationMonthlyObservations"),
        "companies_with_point_in_time_rows": pit.get("companiesWithAnyPointInTimePanelRows"),
        "companies_without_point_in_time_rows": pit.get("companiesWithNoPointInTimePanelRows"),
        "annual_financial_metric_values": total_values,
        "values_with_announcement_dates": dated_values,
        "values_missing_announcement_dates": missing_dates,
        "announcement_date_coverage_pct": round(dated_values / total_values * 100, 2) if total_values else None,
        "financial_values_pending_source_verification": pending,
        "public_panel_export": pit.get("publicPanelExport"),
        "valuation_vintage_limitation": "Valuation observation dates exist, but historical vendor calculation vintages are not independently verified.",
        "scope_limitation": f"Financial archive currently covers 2021-2025 annual periods; no full 2005-2026 PIT fundamentals panel. Official issuer report-index dates cover {dated_values:,}/{total_values:,} annual metric values; {missing_dates:,} provider-only dates without official filing dates are excluded from strict PIT. PIT rows exist for {pit.get('companiesWithAnyPointInTimePanelRows', 0)}/{pit.get('companyCount', 0)} companies; {pending:,} metrics remain pending item-level source verification and valuation-vintage validation is incomplete.",
    }

    portfolio_layer = {
        "status": "PASS_REPRODUCIBLE_PROXY_ONLY",
        "source_matrix": matrix_rel,
        "portfolio_matrix": portfolio_rel,
        "observations": len(actual),
        "coverage_start": months[0] if months else None,
        "coverage_end": months[-1] if months else None,
        "contiguous_segments": len(segments),
        "segment_ranges": [{"start": s[0], "end": s[-1], "months": len(s)} for s in segments],
        "weights": WEIGHTS,
        "weights_sum": round(sum(WEIGHTS.values()), 10),
        "rebalancing": "monthly target-weight reset",
        "costs_and_taxes": "excluded",
        "quarantined_months": sorted(QUARANTINED),
        "recomputed_against_source_matrix": True,
        "official_index_portfolio_status": backtest.get("official_data_portfolio", {}).get("status"),
        "limitations": ["Portfolio is a mixed official-index/ETF-proxy/price-series baseline, not a pure official-index portfolio.",
                        "Monthly rebalance, pre-fee and pre-tax; no transaction costs, withholding or tracking-error model.",
                        "Two separated sample segments; do not compound across the missing interval.",
                        "A full 120-month rolling horizon is unavailable in the current common sample."]}

    files = [matrix_path, manifest_path, portfolio_path,
             ROOT / "data/investment-portfolio-backtest.json",
             ROOT / "data/financial-standardized/pit-panel-coverage-audit.json",
             ROOT / "data/index-pit/us/sp500-membership-intervals-fja.csv",
             ROOT / "data/index-pit/us/nasdaq100-membership-snapshots-wikipedia.csv",
             ROOT / "data/index-pit/normalized/index-membership-us.csv",
             ROOT / "data/index-pit/normalized/index-weights-us.csv",
             ROOT / "data/index-pit/normalized/membership-normalization-audit.json",
             ROOT / "data/index-pit/licenses/fja05680-sp500-MIT-LICENSE.txt",
             ROOT / "data/index-pit/source-notes/fja05680-sp500-source.md",
             ROOT / "data/index-pit/cn/csi-tri-source-audit.json",
             ROOT / "data/index-pit/cn/csi-tri-license-audit.md",
             ROOT / "data/research/hang_seng_tri_license_audit.md",
             ROOT / "data/research/index_data_acquisition_status.csv"]
    result = {
        "schema_version": "1.0.0",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "overall_status": "PARTIAL",
        "summary": {
            "official_total_return_series": "PARTIAL_WITH_BLOCKED_INDICES",
            "complete_common_sample": "PASS_PROXY_SAMPLE_REPRODUCED",
            "historical_point_in_time_financials": "PARTIAL_UNVERIFIED",
            "historical_index_constituents": "PARTIAL_US_ONLY",
            "portfolio_actual_return_matrix": "PASS_REPRODUCIBLE_PROXY_ONLY"
        },
        "official_index_total_returns": official_index_series,
        "csi_official_tri_candidate_acquisition": {
            "provider": csi_tri.get("provider"),
            "endpoint": csi_tri.get("endpoint"),
            "coverage_gate": csi_tri.get("coverage_gate"),
            "publication_gate": csi_tri.get("publication_gate"),
            "rights_review": csi_tri.get("rights_review", {}),
            "rights_review_status": csi_tri.get("rights_review_status"),
            "generated_at_utc": csi_tri.get("generated_at_utc"),
            "candidate_files_committed": False,
            "live_matrix_promoted": False,
            "indexes": {code: {k: item.get(k) for k in (
                "status", "rows", "start", "end", "candidate_sha256", "series_identity_check",
                "month_end_observations", "monthly_return_observations", "month_end_start",
                "month_end_end", "monthly_candidate_sha256", "monthly_sampling_quality",
                "calendar_months_missing"
            )} for code, item in csi_tri.get("indexes", {}).items()},
            "h00300_overlap_reconciliation": h00300_overlap
        },
        "common_sample": {
            "status": "PASS_PROXY_SAMPLE_REPRODUCED", "source_matrix_rows": len(matrix),
            "common_observations": len(months), "segments": len(segments),
            "start": months[0] if months else None, "end": months[-1] if months else None,
            "method": "Strict complete-case across all seven approved portfolio legs plus China CPI; exclude quarantined H11025 2016-09; no forward fill, interpolation or missing-as-zero."
        },
        "point_in_time_financials": pit_layer,
        "historical_index_constituents": membership,
        "portfolio_return_matrix": portfolio_layer,
        "source_file_sha256": {str(p.relative_to(ROOT)): sha(p) for p in files},
        "blocking_gaps": [
            "Acquire the confirmed official HSI Gross TRI subscription for 2006 onward (provider launch 2004-10-11; backdated to 1990-01-02) and confirm internal/public data-use rights.",
            "Complete independent monthly-end sampling and methodology QA for the collected H00905/H00852/H00985 official TRI daily candidates; written redistribution rights remain blocked and candidates are not promoted.",
            "Build China/HK index membership effective-date ledger and historical constituent weights; secure redistribution rights.",
            "Extend announcement-date PIT financials beyond 2021-2025 and resolve the five HK issuers' announcement dates.",
            f"Independently verify every standardized financial metric against official filings; current {dated_values:,} dated values remain source-verification pending.",
            "Acquire point-in-time valuation vintages and historical analyst estimates/revisions to avoid look-ahead bias.",
            "Model actual trading costs, taxes, withholding, fund fees, tracking difference and execution timing in the portfolio return matrix."
        ],
        "guardrails": ["No missing return is converted to zero or forward-filled.",
                       "No ETF proxy is relabeled as an official index TRI.",
                       "No current constituent list is backfilled into historical periods.",
                       "No PIT financial value is visible before its announcement date.",
                       "A reproducible proxy portfolio is not described as an official-index portfolio."]
    }
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"status": result["overall_status"], "common_observations": len(months),
                      "segments": len(segments), "pit_dated_values": f"{dated_values}/{total_values}",
                      "membership": membership["status"], "portfolio_reproduced": True,
                      "output": str(OUT.relative_to(ROOT))}, ensure_ascii=False, indent=2))

if __name__ == "__main__":
    main()
