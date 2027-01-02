#!/usr/bin/env python3
"""Create a release manifest binding the tested commit, source data and deployed outputs."""
from __future__ import annotations
import json,hashlib,subprocess
from pathlib import Path
from datetime import datetime,timezone
ROOT=Path(__file__).resolve().parents[1]
REPORT=ROOT/"data/system-e2e-acceptance-report.json"
OUT=ROOT/"data/system-release-manifest.json"
OUTPUTS=[
"data/investment-monthly.csv",
"data/investment-monthly-manifest.json",
"data/macro-dashboard.json",
"data/research-data-foundation-audit.json",
"data/valuation-model/valuation-model-49.json",
"data/financial-standardized/standardization-audit.json",
"data/valuation-model/issuer-report-index-49.json",
"data/valuation-model/49-company-unified-capital-return-valuation-table.json",
"data/valuation-model/valuation-model-audit.json",
"data/valuation-model/valuation-verification-register-49.json",
"data/financial-standardized/company-financials-2021-2025.json",
"data/financial-standardized/pit-panel-coverage-audit.json",
"data/valuation-history/generated/valuation-monthly.csv",
"data/index-valuation/valuation-source-audit.json",
"data/a-share-valuation-v2/all-a-share-snapshot-audit.json",
"data/a-share-valuation-v2/all-a-share-current-snapshot.csv",
"data/a-share-valuation-v2/all-a-share-financial-quality-audit.json",
"data/a-share-valuation-v2/all-a-share-financial-quality-current.csv",
"data/a-share-valuation-v2/sw-industry-current-audit.json",
"data/a-share-valuation-v2/sw-industry-aggregated-current.csv",
"data/investment-monthly-estimated.csv",
"data/investment-estimation-audit.json",
"data/investment-portfolio-backtest-estimated.json",
"data/investment-portfolio-monthly-estimated.csv",
"data/research/asset-correlation-matrix-estimated.csv",
"data/research/portfolio-nav-monthly-estimated.csv",
"data/research/portfolio-stress-scenarios-estimated.csv",
"data/research/cape_rule_calibration.json",
"data/research/cape_rule_calibration_monthly.csv",
"data/investment-portfolio-stress-fire-estimated.json",
"data/research/portfolio-risk-dashboard-estimated.json",
"data/asset-returns/asset-return-panel-standard-v1.csv",
"data/asset-returns/asset-return-standard-audit.json",
"data/asset-returns/investability-readiness-audit.json",
"data/valuation-model/valuation-readiness-audit.json",
"data/financial-standardized/pit-source-version-ledger.csv",
"data/financial-standardized/pit-version-audit.json",
"data/fire-robustness-audit.json",
"data/contrarian/official-margin-daily.json",
"data/contrarian/official-szse-margin-calibration-audit.json",
"data/contrarian/market-margin-estimated-proxy-qa.json",
"data/contrarian/official-etf-shares-qa.json",
"data/contrarian/official-etf-shares-daily.json",
"data/contrarian/official-exchange-status-summary.json",
"data/index-pit/normalized/china-hk-financial-evidence-audit.json",
"data/financial-standardized/financial-verification-queue-audit.json",
"data/financial-standardized/financial-verification-queue.csv",
"data/financial-standardized/financial-announcement-date-audit.json",
"data/system-e2e-acceptance-report.json",
"data/index-pit/hk/hsi-monthly-roundup-audit.json",
"data/index-pit/ndx/forward-pe-audit.json",
"data/index-pit/us/financial-facts-pit-audit.json",
"data/index-pit/us/sec-fsds-pilot-audit.json",
"data/index-valuation/public-valuation-collection-audit.json",
"data/index-pit/normalized/china-hk-membership-candidate-audit.json",
"data/index-pit/normalized/current-csi-weights-audit.json",
"data/contrarian/sse-margin-daily.json",
"data/contrarian/market-margin-estimated-proxy.json",
"data/contrarian/market-margin-proxy-refresh-audit.json",
"data/contrarian/eastmoney-margin-crosscheck.json",
"data/contrarian/szse-margin-bulk-alignment-audit.json",
"data/contrarian/official-margin-progress.json",
"data/contrarian/official-exchange-status.json",
"data/index-pit/cn/csi-tri-source-audit.json",
"data/index-pit/cn/csi-tri-license-audit.md",
"data/research/hang_seng_tri_license_audit.md",
"data/research/index_data_acquisition_status.csv",
"data/financial-standardized/hk-item-map-audit.json",
"data/financial-standardized/README.md",
"data/valuation-model/README.md",
"data/a-share-valuation-v2/README.md",
]
def dynamic_input_files():
    """Include every raw source file explicitly named by producer audits."""
    paths = set()
    audit_specs = [
        ("data/a-share-valuation-v2/all-a-share-financial-quality-audit.json", "raw_files", "path"),
        ("data/investment-estimation-audit.json", "input_sha256", None),
    ]
    for audit_path, key, field in audit_specs:
        p = ROOT / audit_path
        if not p.is_file():
            continue
        obj = json.loads(p.read_text(encoding="utf-8"))
        values = obj.get(key, [])
        if key == "input_sha256":
            paths.update(values.keys())
        else:
            paths.update(x.get(field) for x in values if isinstance(x, dict) and x.get(field))
    return sorted(p for p in paths if p)

def tracked_code_files():
 tracked=subprocess.check_output(["git","ls-files"],cwd=ROOT,text=True).splitlines()
 source_roots=(".github/workflows/","scripts/","articles/","assets/","docs/","research/","life/","health/")
 extensions=(".py",".yml",".yaml",".html",".js",".css",".md")
 selected={p for p in tracked if p.startswith(source_roots) and p.lower().endswith(extensions)}
 selected.update({"README.md","styles.css","index.html","data/financial-standardized/PIT_PANEL_SPEC.md"})
 return sorted(p for p in selected if (ROOT/p).is_file())

def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def main():
 report=json.loads(REPORT.read_text(encoding="utf-8"))
 code_files=tracked_code_files()
 tested_sha=subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip()
 if report.get("tested_commit_sha") != tested_sha:
  raise SystemExit(f"E2E report is stale: report tested {report.get('tested_commit_sha')}, HEAD is {tested_sha}")
 input_files=dynamic_input_files()
 outputs=sorted(set(OUTPUTS+input_files))
 missing=[p for p in outputs+code_files if not (ROOT/p).is_file()]
 if missing: raise SystemExit("Missing release inputs: "+", ".join(missing))
 failed=report.get("checks_failed",1)
 payload={"schema_version":"1.1.0","generated_at":datetime.now(timezone.utc).isoformat(timespec="seconds"),"tested_commit_sha":tested_sha,"tested_branch":(subprocess.check_output(["git","branch","--show-current"],cwd=ROOT,text=True).strip() or "main"),"e2e_overall_status":report.get("overall_status"),"e2e_checks_passed":report.get("checks_passed"),"e2e_checks_warned":report.get("checks_warned"),"e2e_checks_failed":failed,"deploy_eligible":failed==0,"deployment_policy":"Deploy only when this manifest's data-output and code SHA256 values still match the checked-out main branch. PARTIAL with explicit known blockers is deployable as a disclosed research system; FAIL is never deployable.","output_sha256":{p:sha(ROOT/p) for p in outputs},"code_sha256":{p:sha(ROOT/p) for p in code_files},"known_blockers":report.get("known_blockers",[]),"input_files_included":input_files,"limitations":["This release gate proves that published files and producer-declared raw inputs match the tested snapshot; it does not upgrade estimated/third-party data to official observations or prove vendor redistribution rights."]}
 OUT.write_text(json.dumps(payload,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
 print(json.dumps({"status":"PASS_RELEASE_MANIFEST" if payload["deploy_eligible"] else "BLOCKED","tested_commit_sha":payload["tested_commit_sha"],"outputs":len(payload["output_sha256"]),"raw_inputs":len(input_files),"code_files":len(payload["code_sha256"]),"deploy_eligible":payload["deploy_eligible"]},ensure_ascii=False))
if __name__=="__main__": main()
