#!/usr/bin/env python3
"""Build a field-level PIT version and vintage audit; do not infer vendor vintages."""
from __future__ import annotations
import csv,json,re,hashlib
from pathlib import Path
from datetime import datetime,timezone
ROOT=Path(__file__).resolve().parents[1]
FIN=ROOT/"data/financial-standardized/company-financials-2021-2025.json"
PANEL=ROOT/"data/financial-standardized/pit-panel-coverage-audit.json"
OUT_DIR=ROOT/"data/financial-standardized"
CSV_OUT=OUT_DIR/"pit-source-version-ledger.csv"
JSON_OUT=OUT_DIR/"pit-version-audit.json"
def normal_date(x):
 s=str(x or "").strip()
 if re.fullmatch(r"\d{8}",s): return f"{s[:4]}-{s[4:6]}-{s[6:8]}"
 if re.fullmatch(r"\d{4}-\d{2}-\d{2}",s): return s
 return None
def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def main():
 data=json.loads(FIN.read_text(encoding="utf-8"))
 pit=json.loads(PANEL.read_text(encoding="utf-8"))
 captured=data.get("generatedAtUtc")
 rows=[]
 section_fields=("income","balance","cashflow")
 for company in data.get("companies",[]):
  code=company.get("primaryListingCode") or company.get("code")
  for annual in company.get("annual",[]):
   for section in section_fields:
    stmt=annual.get(section) or {}
    ann=normal_date(stmt.get("announcementDate"))
    for metric,rec in (stmt.get("fields") or {}).items():
     value=rec.get("value")
     if value is None: continue
     verification=rec.get("officialVerification") or {}
     verified=(rec.get("sourceVerification")=="verified" and bool(verification.get("documentUrl")) and bool(verification.get("sourcePage")) and bool(normal_date(verification.get("announcementDate"))))
     rows.append({"code":code,"issuer":company.get("name"),"period_type":"annual","fiscal_year":annual.get("year"),"section":section,"metric":metric,"value":"","value_sha256":hashlib.sha256(str(value).encode("utf-8")).hexdigest(),"value_exported":False,"currency":stmt.get("currency"),"reported_unit":stmt.get("reportedUnit"),"report_period_end":normal_date(stmt.get("reportDate")),"candidate_announcement_date":ann,"verified_first_available_at":normal_date(verification.get("announcementDate")) if verified else None,"announcement_date_basis":"issuer_official_verification" if verified else "provider_or_report_index_candidate_unverified","provider":stmt.get("provider"),"source_url":stmt.get("sourceUrl"),"source_field":rec.get("sourceField"),"mapping_status":rec.get("mappingStatus"),"source_verification":rec.get("sourceVerification"),"verification_document_url":verification.get("documentUrl"),"verification_page":verification.get("sourcePage"),"verification_method":verification.get("verificationMethod"),"captured_at":captured,"source_archive_sha256":data.get("sourceArchiveSha256"),"source_version_id":None,"revision_id":None,"restatement_vintage_status":"not_proven","provider_vintage_status":"not_versioned_in_source_archive","backtest_eligible":False})
  ttm=company.get("ttm") or {}
  for metric,rec in (ttm.get("fields") or {}).items():
   if rec.get("value") is None: continue
   rows.append({"code":code,"issuer":company.get("name"),"period_type":"TTM","fiscal_year":"TTM","section":"derived","metric":metric,"value":"","value_sha256":hashlib.sha256(str(rec.get("value")).encode("utf-8")).hexdigest(),"value_exported":False,"currency":company.get("marketCurrency"),"reported_unit":None,"report_period_end":normal_date(ttm.get("asOf")),"candidate_announcement_date":normal_date(ttm.get("knownAt")),"verified_first_available_at":None,"announcement_date_basis":"max_of_source_announcements_candidate_unverified","provider":"derived_from_standardized_financial_statements","source_url":None,"source_field":metric,"mapping_status":"formula_derived","source_verification":"pending_official_report_crosscheck","verification_document_url":None,"verification_page":None,"verification_method":None,"captured_at":captured,"source_archive_sha256":data.get("sourceArchiveSha256"),"source_version_id":None,"revision_id":None,"restatement_vintage_status":"not_proven","provider_vintage_status":"derived_input_versions_not_individually_versioned","backtest_eligible":False})
 if not rows: raise SystemExit("PIT ledger has no records")
 CSV_OUT.parent.mkdir(parents=True,exist_ok=True)
 fields=list(rows[0].keys())
 with CSV_OUT.open("w",encoding="utf-8-sig",newline="") as f:
  w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows(rows)
 status_counts={}
 for r in rows:
  status=r["source_verification"] or "unknown"
  status_counts[status]=status_counts.get(status,0)+1
 payload={"schema_version":"1.0.0","generated_at":datetime.now(timezone.utc).isoformat(timespec="seconds"),"captured_at":captured,"source_archive_sha256":data.get("sourceArchiveSha256"),"source_financial_file_sha256":sha(FIN),"pit_coverage_audit_sha256":sha(PANEL),"ledger_file":str(CSV_OUT.relative_to(ROOT)),"ledger_sha256":sha(CSV_OUT),"record_count":len(rows),"issuer_count":len({r["code"] for r in rows}),"annual_record_count":sum(r["period_type"]=="annual" for r in rows),"ttm_record_count":sum(r["period_type"]=="TTM" for r in rows),"candidate_announcement_date_count":sum(bool(r["candidate_announcement_date"]) for r in rows),"verified_first_available_at_count":sum(bool(r["verified_first_available_at"]) for r in rows),"backtest_eligible_count":sum(r["backtest_eligible"] for r in rows),"source_verification_status_counts":status_counts,"version_fields_present":{"captured_at":True,"source_archive_sha256":True,"source_version_id":False,"revision_id":False,"restatement_vintage_status":False,"verified_first_available_at":sum(bool(r["verified_first_available_at"]) for r in rows)>0},"status":"PIT_VERSIONED_AUDIT_PARTIAL_NO_UNPROVEN_ROW_BACKTEST_ELIGIBLE","policy":"Report-period end is not the information availability date. Candidate announcement dates are retained separately from verified first-available dates. Numeric financial values are withheld from this new public ledger pending explicit redistribution approval; only a one-way value hash is retained. Every row remains ineligible for point-in-time backtesting until the original filing/version, first publication timestamp and restatement vintage are evidenced.","numeric_value_exported":False,"limitations":["Numeric values are not duplicated into this audit ledger until an explicit redistribution licence is recorded; use the original governed source layer for internal validation.", "A retrospective vendor archive is not a point-in-time vendor database.","A report URL without page/line-level field reconciliation is not item-level verification.","TTM known-at is only a candidate maximum of source announcement dates; every FY/current-YTD/prior-YTD input needs its own release timestamp and source version.","Restatements, corrections and vendor backfills are not fully represented; revision_id remains null."]}
 JSON_OUT.write_text(json.dumps(payload,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
 print(json.dumps({k:payload[k] for k in ("status","record_count","issuer_count","annual_record_count","ttm_record_count","candidate_announcement_date_count","verified_first_available_at_count","backtest_eligible_count","source_verification_status_counts")},ensure_ascii=False))
if __name__=="__main__": main()
