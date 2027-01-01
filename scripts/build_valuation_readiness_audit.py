#!/usr/bin/env python3
"""Audit whether the 49-company valuation outputs meet explicit, per-issuer evidence gates."""
from __future__ import annotations
import json, math
from pathlib import Path
from datetime import datetime, timezone
ROOT=Path(__file__).resolve().parents[1]
MODEL=ROOT/"data/valuation-model/valuation-model-49.json"
MODEL_AUDIT=ROOT/"data/valuation-model/valuation-model-audit.json"
REGISTER=ROOT/"data/valuation-model/valuation-verification-register-49.json"
OUT=ROOT/"data/valuation-model/valuation-readiness-audit.json"
def oknum(x):
 try: return x is not None and math.isfinite(float(x))
 except (TypeError,ValueError): return False
def verified_status(x):
 return str(x or "").lower() in {"verified","fully_verified","officially_verified","verified_complete","complete_official_pdf_crosscheck"}
def main():
 model=json.loads(MODEL.read_text(encoding="utf-8"))
 audit=json.loads(MODEL_AUDIT.read_text(encoding="utf-8"))
 register=json.loads(REGISTER.read_text(encoding="utf-8"))
 reg_by_code={r.get("code"):r for r in register.get("records",[])}
 companies=model.get("companies",[])
 if model.get("companyCount")!=49 or len(companies)!=49: raise SystemExit("Expected 49 company records")
 records=[]
 requirements=["official_report_content","financial_statements","roic","net_debt","current_fully_diluted_shares","dividend_per_share_history","cost_of_capital","bear_base_bull_value"]
 for c in companies:
  reg=reg_by_code.get(c.get("code"),{})
  v=reg.get("verification") or ((c.get("verification") or {}).get("register") if isinstance(c.get("verification"),dict) else {}) or c.get("verification") or {}
  a=reg.get("companySpecificAssumptions") or c.get("companySpecificAssumptions") or (c.get("valuationFramework") or {}).get("companySpecificAssumptions") or {}
  report=v.get("officialReportCrossCheck") or {}
  manual=reg.get("manualEvidence") or c.get("manualEvidence") or {}
  annual=c.get("annual") or []
  manual_fields=manual.get("verifiedFields") or {}
  verified_manual_field_count=sum(bool(item.get("reportLines") or item.get("sourcePage") or item.get("url")) for item in manual_fields.values() if isinstance(item,dict))
  statements_ok=bool(annual) and verified_manual_field_count>=10
  report_ok=verified_status(report.get("status")) and bool(report.get("officialPdfUrl") or report.get("sourceUrl")) and bool(manual.get("verifiedFields"))
  roic_value=a.get("normalizedROIC") if a.get("normalizedROIC") is not None else a.get("sustainableROE")
  roic_ok=verified_status((v.get("roic") or {}).get("status")) and oknum(roic_value)
  debt_ok=verified_status((v.get("netDebt") or {}).get("status")) and oknum((v.get("netDebt") or {}).get("verifiedFY2025"))
  shares_ok=verified_status((v.get("currentFullyDilutedShares") or {}).get("status")) and oknum(a.get("currentFullyDilutedShares"))
  dividend_list=a.get("verifiedDividendPerShareHistory") or []
  dividend_ok=len(dividend_list)>=5 and verified_status((v.get("dividendPerShareHistory") or {}).get("status"))
  coc_raw=v.get("costOfCapital")
  coc_status=coc_raw.get("status") if isinstance(coc_raw,dict) else coc_raw
  wacc=a.get("WACC")
  coe=a.get("costOfEquity")
  terminal=a.get("terminalGrowth")
  coc_ok=verified_status(coc_status) and oknum(wacc if wacc is not None else coe) and oknum(terminal)
  vr=c.get("valuationRange") or {}
  value_ok=all(oknum(vr.get(k)) for k in ("bear","base","bull")) and bool(vr.get("currency")) and bool(vr.get("priceDate"))
  gates={"official_report_content":report_ok,"financial_statements":statements_ok,"roic":roic_ok,"net_debt":debt_ok,"current_fully_diluted_shares":shares_ok,"dividend_per_share_history":dividend_ok,"cost_of_capital":coc_ok,"bear_base_bull_value":value_ok}
  ready=all(gates.values())
  records.append({"code":c.get("code"),"name":c.get("name"),"industry":c.get("industry"),"model_type":c.get("modelType"),"valuation_output_status":c.get("valuationOutputStatus") or reg.get("valuationOutputStatus"),"status":"READY" if ready else "BLOCKED","gates":gates,"passed_gates":sum(gates.values()),"required_gates":len(requirements),"missing_gates":[k for k,vv in gates.items() if not vv],"source_status":report.get("status"),"manual_verified_field_count":verified_manual_field_count,"notes":"Evidence is joined by issuer code from the verification register. A report URL or provider row count alone does not satisfy item-level verification."})
 counts={s:sum(r["status"]==s for r in records) for s in ("READY","BLOCKED")}
 gate_counts={k:sum(bool(r["gates"][k]) for r in records) for k in requirements}
 payload={"schema_version":"1.0.0","generated_at":datetime.now(timezone.utc).isoformat(timespec="seconds"),"status":"PASS_READINESS_AUDIT_PARTIAL_COVERAGE" if counts["READY"]<49 else "PASS_ALL_ISSUERS_READY","company_count":49,"ready_companies":counts["READY"],"blocked_companies":counts["BLOCKED"],"gate_pass_counts":gate_counts,"requirements":requirements,"aggregate_model_audit":{"metrics":audit.get("metrics"),"verification":audit.get("verification")},"records":records,"policy":"READY requires every issuer-level evidence gate. Missing or unverified fields remain blocked; no missing value is estimated into a verified fair value.","known_limitations":["Current fair values remain blocked until issuer-level source verification, net debt, ROIC, fully diluted shares, dividend history and cost-of-capital inputs are evidenced.","Automated provider data completeness is not proof of issuer-report verification.","Financial institutions require sector-specific capital and valuation gates; a single industrial-company ROIC rule must not be applied mechanically."]}
 OUT.write_text(json.dumps(payload,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
 print(json.dumps({"status":payload["status"],"company_count":49,"ready":counts["READY"],"blocked":counts["BLOCKED"],"gate_pass_counts":gate_counts},ensure_ascii=False))
if __name__=="__main__": main()
