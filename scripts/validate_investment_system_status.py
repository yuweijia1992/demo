#!/usr/bin/env python3
"""Fast integrity checks for the live investment-system evidence dashboard."""
from __future__ import annotations
import csv, hashlib, json, re, subprocess, tempfile
from html.parser import HTMLParser
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]

def need(ok,msg):
    if not ok: raise SystemExit("FAIL: "+msg)

def read_json(path):
    p=ROOT/path
    need(p.exists(),f"missing {path}")
    return json.loads(p.read_text(encoding="utf-8"))

class Scripts(HTMLParser):
    def __init__(self):
        super().__init__(); self.in_script=False; self.external=False; self.buf=[]; self.items=[]
    def handle_starttag(self,tag,attrs):
        if tag=="script":
            self.in_script=True; self.external=any(k=="src" for k,v in attrs); self.buf=[]
    def handle_data(self,data):
        if self.in_script and not self.external: self.buf.append(data)
    def handle_endtag(self,tag):
        if tag=="script" and self.in_script:
            if "".join(self.buf).strip(): self.items.append("".join(self.buf))
            self.in_script=False; self.external=False; self.buf=[]

page=ROOT/"articles/investment-system-status.html"
need(page.exists(),"status dashboard page missing")
html=page.read_text(encoding="utf-8")
for marker in ["investment-monthly-manifest.json","investment-portfolio-stress-fire.json","macro-dashboard.json","hsi-monthly-roundup-audit.json","forward-pe-audit.json","pit-panel-coverage-audit.json","financial-facts-pit-audit.json","sec-fsds-pilot-audit.json","public-valuation-collection-audit.json","research-data-foundation-audit.json","china-hk-membership-candidate-audit.json"]:
    need(marker in html,f"dashboard does not load {marker}")
for marker in ["macroAlerts","Object.entries(series)","commonVerified","seqCells.length","annualFinancialValuesMissingAnnouncementDate","foundationIndexRows","foundationPortfolioNote","foundationChinaHKNote","foundationCsiCandidate","foundationCsiNote","foundationHsiStatus","foundationHsiNote","csi_official_tri_candidate_acquisition","csi-tri-license-audit.md","h00300_overlap_reconciliation","overlapSummary","assetStandardStatus","valuationReadyStatus","pitVersionStatus","fireRobustStatus","e2eReleaseStatus","releaseManifestStatus","asset-return-standard-audit.json","valuation-readiness-audit.json","pit-version-audit.json","fire-robustness-audit.json","system-release-manifest.json"]:
    need(marker in html,f"dashboard missing required live audit behavior: {marker}")
parser=Scripts(); parser.feed(html)
need(bool(parser.items),"dashboard has no inline application script")
for i,script in enumerate(parser.items):
    with tempfile.NamedTemporaryFile("w",suffix=".js",encoding="utf-8",delete=False) as f:
        f.write(script); name=f.name
    try:
        result=subprocess.run(["node","--check",name],capture_output=True,text=True)
        need(result.returncode==0,f"dashboard JavaScript block {i+1} syntax error: {result.stderr}")
    finally:
        Path(name).unlink(missing_ok=True)

manifest=read_json("data/investment-monthly-manifest.json")
need(manifest.get("row_count",0)>=200,"monthly matrix unexpectedly short")
need(manifest.get("date_start") and manifest.get("date_end"),"monthly matrix date range missing")
coverage=manifest.get("coverage_audit") or manifest.get("coverage") or {}
need("portfolio_return_cny_pct" in coverage,"portfolio-return coverage not explicitly audited")
need("hang_seng_total_return_pct" in coverage,"official Hang Seng TRI coverage not explicitly audited")

fire=read_json("data/investment-portfolio-stress-fire.json")
need(fire.get("status")=="PASS_COMMON_SAMPLE_PROXY","FIRE result status is not accepted common-sample proxy")
sample=fire.get("sample",{})
need(sample.get("rows",0)>0 and sample.get("segments",0)>=1,"FIRE sample metadata missing")
common=fire.get("fire_comparison_42_45_52_common_paths",{})
need(common.get("paths_per_cell")==10000,"high-precision comparison must retain 10,000 paths per cell")
need(all(k in common.get("blocks",{}) for k in ("12","24","36")),"12/24/36-month common blocks missing")
common_blocks=common.get("blocks",{})
common_cells=sum(sum(len(modes) for modes in block.get("allocations",{}).values()) for block in common_blocks.values())
need(common_cells==18,"common-path comparison must contain 18 allocation/spending/block cells")
need(all(block.get("same_paths_verified") is True for block in common_blocks.values()),"common bootstrap paths are not verified across allocations")
stability=fire.get("fire_stability_1000",{})
need(set(stability)=={"35_equity","40_equity","42_equity","45_equity","52_equity"},"FIRE stability allocation coverage changed")
stability_cells=[cell for by_equity in stability.values() for by_block in by_equity.values() for cell in by_block.values()]
need(len(stability_cells)==45 and sum(x.get("paths",0) for x in stability_cells)==45000,"FIRE stability results must contain 45 cells / 45,000 paths")
sequence=fire.get("sequence_risk_and_dynamic_spending",{})
need(set(sequence)=={"35_equity","42_equity","45_equity","52_equity"},"sequence-risk allocation coverage changed")
sequence_cells=[cell for by_equity in sequence.values() for by_block in by_equity.values() for cell in by_block.values()]
need(len(sequence_cells)==96 and sum(x.get("paths",0) for x in sequence_cells)==960000,"FIRE sequence results must contain 96 cells / 960,000 paths")
need(all(set(by_block)=={"none_fixed","none_dynamic","pre_retirement_fixed","pre_retirement_dynamic","post_retirement_fixed","post_retirement_dynamic","pre_and_post_fixed","pre_and_post_dynamic"} for by_equity in sequence.values() for by_block in by_equity.values()),"FIRE sequence scenarios are incomplete")
builder=ROOT/"scripts/build_portfolio_stress_fire.py"
need(builder.exists(),"FIRE builder source missing")
builder_sha=hashlib.sha256(builder.read_bytes()).hexdigest()
need(fire.get("builder_sha256")==builder_sha,"FIRE builder SHA256 provenance mismatch")

macro=read_json("data/macro-dashboard.json")
need(isinstance(macro.get("series"),dict) and len(macro["series"])>=8,"macro series snapshot unexpectedly incomplete")
need(len(macro["series"])==15,"dashboard macro series count changed; review dynamic card rendering")
need("alerts" in macro and "limitations" in macro,"macro alert/limitations fields missing")
need("Object.entries(series)" in html and "macroAlerts" in html,"dashboard must render every available macro series and threshold alerts")
coverage=manifest["coverage_audit"]
need(coverage["csi300_total_return_pct"]["count"]>0,"CSI300 total-return coverage unexpectedly empty")
need(coverage["portfolio_return_cny_pct"]["count"]==0,"full portfolio return must remain explicitly empty until approved complete inputs exist")
need(coverage["hang_seng_total_return_pct"]["count"]==0,"official Hang Seng TRI must remain separate from ETF proxy")
need("coverage_audit?.portfolio_return_cny_pct?.count" in html,"dashboard portfolio coverage must read the manifest coverage_audit object")
need("coverage?.portfolio_return_cny_pct" not in html,"dashboard still references the obsolete coverage object")
hsi=read_json("data/index-pit/hk/hsi-monthly-roundup-audit.json")
ndx=read_json("data/index-pit/ndx/forward-pe-audit.json")
pit=read_json("data/financial-standardized/pit-panel-coverage-audit.json")
sec=read_json("data/index-pit/us/financial-facts-pit-audit.json")
fsds=read_json("data/index-pit/us/sec-fsds-pilot-audit.json")
need(hsi.get("status") in {"PARTIAL_GAPS","PASS"},"unexpected HSI evidence status")
need(hsi.get("reports_found",0)<=hsi.get("reports_expected",0),"HSI report count exceeds expected reports")
need(ndx.get("metric")=="PE_NTM","Nasdaq valuation metric must remain PE_NTM")
need(ndx.get("last_month")<ndx.get("cutoff_month"),"Nasdaq PE_NTM cutoff/last-observation lag should be surfaced")
need(pit.get("companyCount",0)>0,"PIT company panel audit missing")
need(pit.get("annualFinancialValuesMissingAnnouncementDate",0)+pit.get("annualFinancialValuesWithAnnouncementDate",0)==pit.get("annualFinancialMetricValues",0),"PIT announcement-date coverage does not reconcile")
need(sec.get("issuers_requested",0)>=0 and "facts_rows" in sec,"SEC facts status must be explicit")
need(fsds.get("archives_expected",0)>=1 and "archives_passed" in fsds,"SEC FSDS pilot status must be explicit")

foundation_path=ROOT/"data/research-data-foundation-audit.json"
if foundation_path.exists():
    foundation=read_json("data/research-data-foundation-audit.json")
    need(foundation.get("overall_status")=="PARTIAL","research data foundation audit must preserve partial status")
    need(foundation.get("common_sample",{}).get("common_observations")==foundation.get("portfolio_return_matrix",{}).get("observations"),"portfolio proxy matrix/common-sample count mismatch")
    need(foundation.get("portfolio_return_matrix",{}).get("recomputed_against_source_matrix") is True,"portfolio monthly return matrix is not reproduced from source legs")
    need(foundation.get("common_sample",{}).get("segments")==2,"portfolio common sample segment count changed; review missing-month treatment")
    pit_layer=foundation.get("point_in_time_financials",{})
    need(pit_layer.get("annual_financial_metric_values")==pit.get("annualFinancialMetricValues") and pit_layer.get("values_with_announcement_dates")==pit.get("annualFinancialValuesWithAnnouncementDate") and pit_layer.get("values_missing_announcement_dates")==pit.get("annualFinancialValuesMissingAnnouncementDate"),"PIT financial audit totals differ from the detailed PIT coverage audit")
    need(pit_layer.get("financial_values_pending_source_verification")==pit.get("annualFinancialValuesSourceVerificationPending"),"PIT pending-source-verification count differs from the detailed audit")
    need(pit_layer.get("financial_values_pending_source_verification",0)+pit.get("annualFinancialValuesOfficiallyVerified",0)==pit.get("annualFinancialMetricValues"),"PIT source-verification counts do not reconcile to total metric values")
    need(foundation.get("historical_index_constituents",{}).get("status")=="PARTIAL_US_ONLY","historical index membership completeness status changed")
    hsi_item=next((x for x in foundation.get("official_index_total_returns",[]) if x.get("index")=="恒生指数"),{})
    need(hsi_item.get("observations",{}).get("count")==0,"official HSI TRI must remain absent from live matrix until subscribed")
    need(hsi_item.get("status")=="SUBSCRIPTION_REQUIRED_NOT_ACQUIRED","HSI Gross TRI product existence/subscription state must be explicit")
    hsi_meta=hsi_item.get("provider_metadata",{})
    need(hsi_meta.get("launch_date")=="2004-10-11" and hsi_meta.get("backdated_to")=="1990-01-02","official HSI launch/backdate metadata missing")
    tri=foundation.get("csi_official_tri_candidate_acquisition",{})
    tri_indexes=tri.get("indexes",{})
    need(tri.get("coverage_gate")=="PASS_CANDIDATE_SERIES_COLLECTED","CSIndex candidate coverage QA not passed")
    need(tri.get("publication_gate")=="BLOCKED_RIGHTS_REVIEW","unlicensed CSI daily candidates must remain blocked from publication")
    need(tri.get("candidate_files_committed") is False and tri.get("live_matrix_promoted") is False,"unlicensed CSI candidates were incorrectly promoted")
    need(set(tri_indexes)=={"H00300","H00905","H00852","H00985"},"CSI candidate index coverage set changed")
    need(all(x.get("status")=="CANDIDATE_READY" and len(x.get("candidate_sha256",""))==64 for x in tri_indexes.values()),"one or more official CSI candidate files failed source/coverage QA")
    need(all(x.get("monthly_sampling_quality")=="PASS_CONSECUTIVE_MONTH_ENDS" and x.get("month_end_observations",0)>=100 and x.get("monthly_return_observations")==x.get("month_end_observations",0)-1 and x.get("calendar_months_missing")==[] and len(x.get("monthly_candidate_sha256",""))==64 for x in tri_indexes.values()),"official CSI month-end sampling/return QA failed")
    need(tri.get("rights_review_status")=="BLOCKED_PENDING_WRITTEN_CONFIRMATION" and tri.get("rights_review",{}).get("written_confirmation_required") is True,"CSI written redistribution rights must remain explicitly pending")
    overlap=tri.get("h00300_overlap_reconciliation",{})
    need(overlap.get("status")=="COMPARISON_COMPLETE_REVIEW_REQUIRED","official H00300 overlap comparison has not completed")
    need(overlap.get("overlap_observations",0)>=200,"H00300 overlap comparison unexpectedly short")
    need(len(overlap.get("source_matrix_sha256",""))==64 and -1<=float(overlap.get("correlation"))<=1,"H00300 overlap source hash/correlation invalid")
    need(float(overlap.get("mean_absolute_error_pp", -1))>=0 and float(overlap.get("rmse_pp",-1))>=0,"H00300 overlap error metrics invalid")
    need(str(overlap.get("independence_assessment","")).startswith("NOT_PROVEN"),"H00300 overlap must not be presented as independent validation")
    need(foundation.get("official_index_total_returns",[])[0].get("overlap_reconciliation",{}).get("overlap_observations")==overlap.get("overlap_observations"),"H00300 overlap metadata missing from official index table")
    source_hashes=foundation.get("source_file_sha256",{})
    for required_hash in ["data/index-pit/cn/csi-tri-source-audit.json","data/index-pit/cn/csi-tri-license-audit.md","data/research/hang_seng_tri_license_audit.md","data/research/index_data_acquisition_status.csv"]:
        need(required_hash in source_hashes,f"missing foundation source hash for {required_hash}")
    need(len(source_hashes)>=7,"research data foundation source checksums missing")
    normalized=foundation.get("historical_index_constituents",{}).get("normalized_schema",{})
    if normalized:
        need(normalized.get("membership_rows")==12955,"normalized membership row count changed")
        need(normalized.get("sp500_interval_rows")==1421,"S&P 500 normalized interval count changed")
        need(normalized.get("nasdaq100_snapshot_membership_rows")==11534,"Nasdaq-100 normalized snapshot row count changed")
        need(normalized.get("weight_data_rows")==0 and normalized.get("weight_status")=="MISSING_NO_SOURCE_DATA","historical weights must remain explicitly missing")
        need(str(normalized.get("sp500_source_license","")).startswith("MIT"),"S&P source license attribution missing")
        need(normalized.get("sp500_source_url","").startswith("https://github.com/fja05680/sp500/"),"S&P source URL missing")
        need(len(normalized.get("sp500_raw_sha256",""))==64,"S&P raw source SHA256 missing")
    else:
        need(False,"normalized US membership ledger is missing")
else:
    print("WARN: research data foundation audit is pending the first scheduled monthly refresh build")

candidate_path=ROOT/"data/index-pit/normalized/china-hk-membership-candidate-audit.json"
need(candidate_path.exists(),"China/HK candidate monthly snapshot audit is missing")
if candidate_path.exists():
    candidate=read_json("data/index-pit/normalized/china-hk-membership-candidate-audit.json")
    need(candidate.get("status")=="REFERENCE_ONLY_UNDERLYING_DATA_RIGHTS_UNVERIFIED","China/HK candidate archive must not be treated as cleared official data")
    need(candidate.get("repository_license",{}).get("spdx_id")=="Apache-2.0","candidate source repository license metadata missing")
    need(candidate.get("underlying_index_data_rights")=="UNVERIFIED_PENDING_PROVIDER_CONFIRMATION","underlying index data rights must remain explicitly unverified")
    need(str(candidate.get("redistribution","")).startswith("BLOCKED"),"candidate constituent rows must not be redistributed")
    need(candidate.get("weights",{}).get("available") is False,"candidate archive must not claim constituent weights")
    need(set(candidate.get("indexes",{}))=={"csi300","csi500","csi1000","hsi"},"candidate archive index coverage changed")
    need(all(v.get("found_months",0)>0 for v in candidate["indexes"].values()),"candidate archive monthly snapshots missing")
    need(all("sha256" in x for x in candidate.get("snapshot_audits",[]) if x.get("status")=="AUDITED"),"candidate snapshot checksums missing")
    need(sum(v.get("expected_months",0) for v in candidate["indexes"].values())==len(candidate.get("snapshot_audits",[])),"candidate monthly snapshot audit count does not reconcile")
    need(all(v.get("found_months")==v.get("expected_months") for v in candidate["indexes"].values()),"candidate monthly archive has missing snapshots; review before acceptance")
    need(candidate.get("backtest_use")=="REFERENCE_ONLY_NOT_APPROVED_FOR_PRODUCTION_PIT_BACKTEST","candidate snapshots must not be approved for production PIT backtests")
    csi500_issue=next((x for x in candidate.get("quality_findings",[]) if x.get("index_code")=="csi500"),None)
    need(csi500_issue is not None and csi500_issue.get("affected_snapshots",0)>0,"known CSI500 symbol-format defect is not surfaced")
    need(csi500_issue.get("invalid_symbol_observations",0)>0,"CSI500 invalid symbol count is missing")


smoke = subprocess.run(["python", "scripts/test_investment_control_center.py"], cwd=ROOT, capture_output=True, text=True)
need(smoke.returncode==0,"investment control center smoke test failed: "+smoke.stderr+smoke.stdout)

for p in ["articles/investment-lab.html","articles/investment-control-center.html","index.html"]:
    s=(ROOT/p).read_text(encoding="utf-8")
    need("investment-system-status.html" in s,f"{p} does not link to system status page")

print(json.dumps({
 "status":"PASS",
 "dashboard":"articles/investment-system-status.html",
 "dashboard_inline_scripts":len(parser.items),
 "monthly_matrix_rows":manifest["row_count"],
 "fire_sample":sample,
 "fire_comparison_paths_per_cell":common["paths_per_cell"],
 "fire_builder_sha256":builder_sha,
 "macro_series":len(macro["series"]),
 "pit_companies":pit["companyCount"],
 "sec_facts_rows":sec.get("facts_rows"),
 "fsds_rows":fsds.get("rows"),
 "checks":["dashboard assets","inline JavaScript syntax","monthly manifest","five-layer research data foundation audit","FIRE sample and common blocks","stability/sequence allocation coverage","builder SHA256","macro snapshot","HSI/Nasdaq/PIT/SEC evidence states","primary navigation links"]
},ensure_ascii=False,indent=2))
