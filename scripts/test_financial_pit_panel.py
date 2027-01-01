#!/usr/bin/env python3
"""Validate PIT evidence propagation and explicit distinction between value verification and historical availability."""
from __future__ import annotations
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
AUDIT=ROOT/"data/financial-standardized/pit-panel-coverage-audit.json"
audit=json.loads(AUDIT.read_text(encoding="utf-8"))
assert audit["companyCount"]==49
assert audit["annualFinancialMetricValues"]==4612
assert audit["annualFinancialValuesWithAnnouncementDate"]==4427
assert audit["annualFinancialValuesMissingAnnouncementDate"]==185
assert audit["annualFinancialValuesWithOfficialReportDate"]==4427
assert audit["annualFinancialValuesWithProviderOnlyDateUnverified"]==185
assert audit["annualFinancialValuesProviderDateMatchesOfficial"]==468
assert audit["annualFinancialValuesProviderDateMismatchesOfficial"]==3505
assert audit["annualFinancialValuesWithoutProviderDateButWithOfficialReportDate"]==454
assert audit["ttmFieldsWithOfficialReportDates"]==152
assert audit["ttmFieldsMissingOfficialReportDates"]==12
assert audit["annualFinancialValuesOfficiallyVerified"]==35
assert audit["annualFinancialValuesSourceVerificationPending"]==4577
assert audit["annualFinancialValuesOfficiallyVerified"]+audit["annualFinancialValuesSourceVerificationPending"]==audit["annualFinancialMetricValues"]
assert audit["publicPanelExport"]=="blocked_pending_explicit_redistribution_license_approval"

t=audit["perCompany"]["00700.HK"]["financialMetricAudit"]
assert t["annualMetricValues"]==90
assert t["annualMetricWithAnnouncementDate"]==90
assert t["annualMetricMissingAnnouncementDate"]==0
assert t["annualMetricsWithOfficialReportDate"]==90
assert t["annualMetricValuesOfficiallyVerified"]==35
assert t["financialSourceStatusPending"]==55
evidence=t["officialVerificationEvidence"]
assert len(evidence)==35
assert len({(x["fiscal_year"],x["metric"]) for x in evidence})==35
assert all(x["verification_document_url"]=="https://www1.hkexnews.hk/listedco/listconews/sehk/2026/0409/2026040901231.pdf" for x in evidence)
assert all(x["verification_page"]==3 for x in evidence)
assert all(x["verification_announcement_date"]=="2026-04-09" for x in evidence)
assert all(x["available_at"] for x in evidence)
assert {x["fiscal_year"] for x in evidence}=={2021,2022,2023,2024,2025}
assert audit["officialVerificationTemporalBasis"].startswith("Verified metric values are retrospectively reconciled")
assert "absence of later restatements" in audit["officialVerificationTemporalBasis"]
print(json.dumps({
 "status":"PASS",
 "companies":audit["companyCount"],
 "annual_metric_values":audit["annualFinancialMetricValues"],
 "officially_verified":audit["annualFinancialValuesOfficiallyVerified"],
 "pending_source_verification":audit["annualFinancialValuesSourceVerificationPending"],
 "official_announcement_dates_present":audit["annualFinancialValuesWithAnnouncementDate"],
 "provider_date_mismatches":audit["annualFinancialValuesProviderDateMismatchesOfficial"],
 "provider_only_dates_excluded":audit["annualFinancialValuesWithProviderOnlyDateUnverified"],
 "tencent_official_evidence_rows":len(evidence),
 "public_panel_export":audit["publicPanelExport"]
},ensure_ascii=False,indent=2))
