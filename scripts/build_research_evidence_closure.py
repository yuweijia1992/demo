#!/usr/bin/env python3
"""Reconcile only source-backed evidence; never promote proxy or candidate data.

Outputs:
- official-margin-daily.json: merged, date-keyed official-query observations from
  the durable collector and its checkpoint. Every row retains query-date provenance.
- official-szse-margin-calibration-audit.json: exact-date comparison of the
  third-party residual estimate to the subset of official-query observations.
- financial-verification-queue.csv: metric-level list of vendor values awaiting
  comparison to the corresponding official filing.
- china-hk-financial-evidence-audit.json: consolidated scope, rights and coverage.
"""
from __future__ import annotations
import csv, hashlib, json, math, statistics
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
C = ROOT / "data/contrarian"
I = ROOT / "data/index-pit/normalized"
F = ROOT / "data/financial-standardized"
V = ROOT / "data/valuation-model"
R = ROOT / "data/raw-financials"

METRICS = {
    "revenue": ("income", "revenue"), "net_profit_parent": ("income", "netProfitParent"),
    "net_profit": ("income", "netProfit"), "operating_profit": ("income", "operatingProfit"),
    "profit_before_tax": ("income", "profitBeforeTax"), "income_tax": ("income", "incomeTax"),
    "basic_eps": ("income", "basicEps"), "diluted_eps": ("income", "dilutedEps"),
    "total_assets": ("balance", "totalAssets"), "total_liabilities": ("balance", "totalLiabilities"),
    "current_liabilities": ("balance", "currentLiabilities"), "parent_equity": ("balance", "parentEquity"),
    "cash_and_cash_equivalents": ("balance", "cashAndCashEquivalents"),
    "restricted_cash": ("balance", "restrictedCash"), "short_borrowings": ("balance", "shortBorrowings"),
    "long_borrowings": ("balance", "longBorrowings"), "bonds_payable": ("balance", "bondsPayable"),
    "lease_liabilities": ("balance", "leaseLiabilities"), "goodwill": ("balance", "goodwill"),
    "operating_cash_flow": ("cashflow", "operatingCashFlow"), "capex": ("cashflow", "capex"),
    "dividends_paid_only": ("cashflow", "dividendsPaidOnly"),
    "acquisitions_paid": ("cashflow", "acquisitionsPaid"),
    "investments_purchased": ("cashflow", "investmentsPurchased"),
    "debt_repayments": ("cashflow", "debtRepayments"),
}
SZSE_FIELDS = (
    "szse_financing_buy_cny", "szse_financing_balance_cny",
    "szse_short_sell_volume", "szse_short_volume",
    "szse_short_balance_cny", "szse_total_margin_balance_cny",
)

def read_json(path: Path):
    raw = path.read_bytes()
    return json.loads(raw.decode("utf-8")), hashlib.sha256(raw).hexdigest()

def write_json(path: Path, obj):
    raw = (json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")
    path.write_bytes(raw)
    return hashlib.sha256(raw).hexdigest()

def sha256_file(path: Path):
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None

def finite(v):
    try:
        x = float(v)
        return x if math.isfinite(x) else None
    except (TypeError, ValueError):
        return None

def normalize_date(value):
    s = str(value or "").strip()
    if len(s) == 8 and s.isdigit():
        s = f"{s[:4]}-{s[4:6]}-{s[6:8]}"
    try:
        return date.fromisoformat(s[:10]).isoformat()
    except ValueError:
        return None

def percentile(values, p):
    if not values:
        return None
    v = sorted(values)
    at = (len(v) - 1) * p
    lo, hi = math.floor(at), math.ceil(at)
    return v[lo] if lo == hi else v[lo] + (v[hi] - v[lo]) * (at - lo)

def correlate(xs, ys):
    if len(xs) < 2:
        return None
    mx, my = statistics.mean(xs), statistics.mean(ys)
    dx = [v - mx for v in xs]
    dy = [v - my for v in ys]
    den = math.sqrt(sum(v*v for v in dx) * sum(v*v for v in dy))
    return sum(a*b for a, b in zip(dx, dy)) / den if den else None

def reconcile_official_szse_checkpoint():
    official_path = C / "official-margin-daily.json"
    progress_path = C / "official-margin-progress.json"
    official, official_hash = read_json(official_path)
    progress, progress_hash = read_json(progress_path) if progress_path.exists() else ({"rows": []}, None)
    # Merge only rows that contain all six numeric outputs from the SZSE query
    # and preserve the endpoint, response shape and exact requested date.
    by_date = {}
    rejected = []
    conflicts = []
    inputs = [("official_file", official.get("rows", []) or []),
              ("progress_checkpoint", progress.get("rows", []) or [])]
    for source_name, rows in inputs:
        for row in rows:
            day = normalize_date(row.get("date"))
            endpoint = str(row.get("szse_source_endpoint") or "")
            shape = str(row.get("szse_response_shape") or "")
            values = [finite(row.get(k)) for k in SZSE_FIELDS]
            if (not day or "SZSE 1837_xxpl tab1" not in endpoint or not shape
                    or any(v is None or v < 0 for v in values)):
                rejected.append({"source": source_name, "date": row.get("date"),
                                 "reason": "missing_source_provenance_or_invalid_numeric_field"})
                continue
            enriched = dict(row)
            enriched.update({
                "date": day,
                "szse_data_tier": "official_exchange_query",
                "szse_is_official": True,
                "szse_strategy_eligible": False,
                "szse_date_binding": "request_parameter_txtDate; API row contains no independently parsed date field",
                "szse_response_date_verified": False,
                "szse_query_date": day,
            })
            if day in by_date:
                old = by_date[day]
                changed = [k for k in SZSE_FIELDS if finite(old.get(k)) != finite(enriched.get(k))]
                if changed:
                    conflicts.append({"date": day, "fields": changed,
                                      "resolution": "prefer_progress_checkpoint"})
            # The progress file is newer than the prior durable file and takes
            # precedence only when the same exact query date is present.
            by_date[day] = enriched
    rows = [by_date[k] for k in sorted(by_date)]
    sse, sse_hash = read_json(C / "sse-margin-daily.json")
    sse_dates = {normalize_date(x.get("date")) for x in sse.get("rows", [])}
    sse_dates.discard(None)
    official_dates = {x["date"] for x in rows}
    pending = sorted(sse_dates - official_dates)
    failures = progress.get("failures", []) or official.get("failures", []) or []
    status = "COMPLETE" if sse_dates and not pending and len(rows) >= len(sse_dates) else "PARTIAL"
    merged = {
        "schema_version": "1.1",
        "source": "SSE official RZRQ_HZ_INFO + SZSE official 1837_xxpl tab1; exact-date daily calls",
        "status": status,
        "data_tier": "official_exchange_query",
        "is_official": True,
        "strategy_eligible": False,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "sse_calendar_rows": len(sse_dates),
        "matched_official_query_rows": len(rows),
        "start": rows[0]["date"] if rows else None,
        "end": rows[-1]["date"] if rows else None,
        "date_binding_caveat": "SZSE endpoint is queried with txtDate per trading day; returned table rows do not expose a separate parsed trade-date field. date is the exact request parameter, not a date value extracted from response body.",
        "response_date_verified": False,
        "pending_dates_count": len(pending),
        "pending_dates_sample": pending[:100],
        "checkpoint_failures_count": len(failures),
        "checkpoint_failure_samples": failures[:20],
        "input_hashes": {"prior_official_file_sha256": official_hash,
                         "progress_checkpoint_sha256": progress_hash,
                         "sse_calendar_sha256": sse_hash},
        "merge_diagnostics": {"rejected_rows": len(rejected), "conflicting_duplicate_dates": conflicts[:50]},
        "rows": rows,
        "failures": failures,
    }
    merged_hash = write_json(official_path, merged)
    return {"rows": rows, "sse_dates": sse_dates, "pending": pending,
            "failures": failures, "official_sha256": merged_hash,
            "progress_sha256": progress_hash, "sse_sha256": sse_hash,
            "rejected": rejected, "conflicts": conflicts}

def build_calibration(official_rows, progress_hash, official_hash):
    proxy, proxy_hash = read_json(C / "market-margin-estimated-proxy.json")
    proxy_rows = {normalize_date(x.get("date")): x for x in proxy.get("rows", []) if normalize_date(x.get("date"))}
    actual_rows = {x["date"]: x for x in official_rows}
    overlaps = sorted(set(actual_rows) & set(proxy_rows))
    mappings = {
        "financing_balance": ("szse_financing_balance_cny", "szse_financing_balance_cny_est"),
        "financing_buy": ("szse_financing_buy_cny", "szse_financing_buy_cny_est"),
        "short_balance": ("szse_short_balance_cny", "szse_short_balance_cny_est"),
        "total_margin_balance": ("szse_total_margin_balance_cny", "szse_total_margin_balance_cny_est"),
    }
    metrics = {}
    for name, (actual_key, estimate_key) in mappings.items():
        pairs = []
        for day in overlaps:
            actual = finite(actual_rows[day].get(actual_key))
            estimate = finite(proxy_rows[day].get(estimate_key))
            if actual is not None and estimate is not None:
                pairs.append((day, actual, estimate))
        errors = [est - act for _, act, est in pairs]
        abs_errors = [abs(v) for v in errors]
        nonzero = [(act, est) for _, act, est in pairs if abs(act) > 1e-9]
        xs = [act for _, act, _ in pairs]
        ys = [est for _, _, est in pairs]
        metrics[name] = {
            "observations": len(pairs),
            "mae_cny": statistics.mean(abs_errors) if abs_errors else None,
            "rmse_cny": math.sqrt(statistics.mean([e*e for e in errors])) if errors else None,
            "median_absolute_error_cny": statistics.median(abs_errors) if abs_errors else None,
            "p95_absolute_error_cny": percentile(abs_errors, .95),
            "mean_bias_estimate_minus_official_cny": statistics.mean(errors) if errors else None,
            "mape_pct_nonzero_official": statistics.mean(abs((est-act)/act) for act, est in nonzero) * 100 if nonzero else None,
            "correlation": correlate(xs, ys),
            "official_zero_observations": len(pairs) - len(nonzero),
        }
    out = {
        "schema_version": "1.0.0",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "status": "REFERENCE_ONLY_CALIBRATION_SAMPLE" if overlaps else "NO_OFFICIAL_OVERLAP",
        "official_query_rows": len(official_rows),
        "official_date_start": overlaps[0] if overlaps else None,
        "official_date_end": overlaps[-1] if overlaps else None,
        "proxy_exact_date_overlap_rows": len(overlaps),
        "data_tier": "official_query_subset_vs_third_party_derived_estimate",
        "official_source": "SZSE 1837_xxpl tab1 daily endpoint called with txtDate parameter",
        "official_date_caveat": "SZSE response did not expose an independently parsed trade-date field; observation date is the exact txtDate query parameter.",
        "proxy_method": proxy.get("source_method"),
        "proxy_data_tier": proxy.get("data_tier"),
        "proxy_is_official": proxy.get("is_official"),
        "proxy_strategy_eligible": proxy.get("strategy_eligible"),
        "component_metrics": metrics,
        "source_hashes": {
            "official_margin_daily_sha256": official_hash,
            "progress_checkpoint_sha256": progress_hash,
            "proxy_sha256": proxy_hash,
        },
        "interpretation": [
            "This is a calibration sample only. It does not prove the residual estimate is correct outside the overlap.",
            "The residual estimate is derived from Eastmoney market-wide aggregates less same-date SSE official figures; it is not an independent third-party ground truth.",
            "No official or estimated values are backfilled into one another. The residual proxy remains in a separate data tier and is not strategy eligible.",
            "Do not infer SZSE short-sale volume from the residual estimate; these fields remain null."
        ],
    }
    write_json(C / "official-szse-margin-calibration-audit.json", out)
    return out

def build_financial_queue():
    financial, financial_hash = read_json(F / "company-financials-2021-2025.json")
    reports, reports_hash = read_json(V / "issuer-report-index-49.json")
    pit, pit_hash = read_json(F / "pit-panel-coverage-audit.json")
    manifest, manifest_hash = read_json(R / "latest_manifest.json")
    report_map = {}
    for report in reports.get("records", []):
        for token in str(report.get("code") or "").split("/"):
            if token.strip():
                report_map[token.strip().upper()] = report
    queue = []
    by_company = {}
    date_audit = {
        "metric_values": 0,
        "official_report_index_dates": 0,
        "provider_dates_matching_official": 0,
        "provider_dates_mismatching_official": 0,
        "provider_dates_missing_but_official_present": 0,
        "provider_only_dates_without_official_report_link": 0,
        "no_provider_or_official_date": 0,
        "mismatch_samples": [],
        "provider_only_samples": [],
    }
    for company in financial.get("companies", []):
        code = str(company.get("primaryListingCode") or company.get("code") or "").strip().upper()
        report = report_map.get(code, {})
        company_pending = 0
        for annual in company.get("annual", []):
            year = str(annual.get("year") or "")
            annual_report = (report.get("annualReports") or {}).get(year)
            if not annual_report and year == "2025":
                annual_report = report.get("annual2025")
            for metric, (section, field) in METRICS.items():
                section_obj = annual.get(section) or {}
                rec = ((section_obj.get("fields") or {}).get(field) or {})
                value = finite(rec.get("value"))
                if value is None:
                    continue
                provider_date = normalize_date(section_obj.get("announcementDate"))
                official_date = normalize_date((annual_report or {}).get("announcementDate"))
                date_audit["metric_values"] += 1
                if official_date:
                    date_audit["official_report_index_dates"] += 1
                    if provider_date:
                        if provider_date == official_date:
                            date_audit["provider_dates_matching_official"] += 1
                        else:
                            date_audit["provider_dates_mismatching_official"] += 1
                            if len(date_audit["mismatch_samples"]) < 50:
                                date_audit["mismatch_samples"].append({
                                    "code": code, "company": company.get("name"), "year": year,
                                    "statement": section, "metric": metric,
                                    "provider_announcement_date": provider_date,
                                    "official_announcement_date": official_date,
                                })
                    else:
                        date_audit["provider_dates_missing_but_official_present"] += 1
                elif provider_date:
                    date_audit["provider_only_dates_without_official_report_link"] += 1
                    if len(date_audit["provider_only_samples"]) < 50:
                        date_audit["provider_only_samples"].append({
                            "code": code, "company": company.get("name"), "year": year,
                            "statement": section, "metric": metric,
                            "provider_announcement_date": provider_date,
                        })
                else:
                    date_audit["no_provider_or_official_date"] += 1
                if rec.get("sourceVerification") == "verified":
                    continue
                queue.append({
                    "company": company.get("name"),
                    "code": code,
                    "market": company.get("market"),
                    "industry": company.get("industry"),
                    "fiscal_year": year,
                    "metric": metric,
                    "statement": section,
                    "normalized_field": field,
                    "source_field": rec.get("sourceField"),
                    "provider_value": value,
                    "provider_raw_value": rec.get("rawValue"),
                    "currency": section_obj.get("currency"),
                    "reported_unit": section_obj.get("reportedUnit"),
                    "report_period_end": normalize_date(section_obj.get("reportDate")),
                    "provider_announcement_date": provider_date,
                    "official_announcement_date": official_date,
                    "provider_announcement_date_matches_official": (provider_date == official_date) if provider_date and official_date else None,
                    "strict_pit_known_at": official_date,
                    "strict_pit_known_at_source": "official_issuer_report_index" if official_date else "UNVERIFIED_NO_OFFICIAL_REPORT_DATE",
                    "official_report_title": (annual_report or {}).get("title"),
                    "official_report_pdf_url": (annual_report or {}).get("pdfUrl"),
                    "official_report_detail_url": (annual_report or {}).get("detailUrl"),
                    "provider": "Sina Finance via AKShare",
                    "source_provider": section_obj.get("provider"),
                    "provider_source_url": section_obj.get("sourceUrl"),
                    "source_verification": rec.get("sourceVerification") or "pending",
                    "mapping_status": rec.get("mappingStatus"),
                    "verification_task": "对照官方年报原文同一报表、同一字段、同一币种/单位；记录PDF页码、原文数值、单位换算和审计口径后再标记verified。",
                    "pit_rule": "只有官方公告日或经审核的实际公开日可作为known_at；报告期末不能替代公告日。"
                })
                company_pending += 1
        by_company[code] = company_pending
    queue.sort(key=lambda x: (x["code"], x["fiscal_year"], x["statement"], x["metric"]))
    csv_path = F / "financial-verification-queue.csv"
    fields = list(queue[0].keys()) if queue else []
    with csv_path.open("w", encoding="utf-8-sig", newline="") as fp:
        writer = csv.DictWriter(fp, fieldnames=fields)
        writer.writeheader()
        writer.writerows(queue)
    date_audit.update({
        "schema_version": "1.0.0",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "strict_pit_date_rule": "Only official issuer report-index announcement dates are admissible. Provider dates are audit-only and are not accepted as PIT availability when the official report link/date is absent.",
        "source_financial_archive_sha256": financial_hash,
        "official_report_index_sha256": reports_hash,
        "counts_reconcile": date_audit["official_report_index_dates"] + date_audit["provider_only_dates_without_official_report_link"] + date_audit["no_provider_or_official_date"] == date_audit["metric_values"],
        "provider_date_disagreement_is_not_used_to_shift_known_at": True,
    })
    write_json(F / "financial-announcement-date-audit.json", date_audit)
    summary = {
        "schema_version": "1.0.0",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "source_financial_archive_sha256": financial_hash,
        "official_report_index_sha256": reports_hash,
        "pit_coverage_audit_sha256": pit_hash,
        "raw_financial_manifest_sha256": manifest_hash,
        "companies": len(financial.get("companies", [])),
        "queue_rows": len(queue),
        "verified_values_excluded_from_queue": pit.get("annualFinancialValuesOfficiallyVerified"),
        "pending_values_in_pit_audit": pit.get("annualFinancialValuesSourceVerificationPending"),
        "official_report_index_date_values": date_audit["official_report_index_dates"],
        "provider_date_mismatch_values": date_audit["provider_dates_mismatching_official"],
        "provider_date_match_values": date_audit["provider_dates_matching_official"],
        "provider_only_unverified_date_values": date_audit["provider_only_dates_without_official_report_link"],
        "queue_matches_pit_pending_count": len(queue) == pit.get("annualFinancialValuesSourceVerificationPending"),
        "companies_with_pending_values": sum(1 for n in by_company.values() if n),
        "official_report_link_coverage": reports.get("annualReportLinksTotal2021To2025"),
        "provider_archive": manifest.get("raw_file"),
        "provider_archive_sha256": manifest.get("sha256"),
        "provider": "Sina Finance via AKShare; retrieved raw records are vendor/aggregator data, not source-verified official filings",
        "official_report_link_only": True,
        "values_verified_by_report_link_alone": False,
        "queue_file": "data/financial-standardized/financial-verification-queue.csv",
        "queue_file_sha256": sha256_file(csv_path),
        "redistribution": "Queue metadata only; financial source values are retained internally in the existing standardized dataset; public panel export remains gated by applicable rights."
    }
    write_json(F / "financial-verification-queue-audit.json", summary)
    return summary

def build_foundation_audit(membership, queue_summary, calibration, merged):
    pit, _ = read_json(F / "pit-panel-coverage-audit.json")
    date_audit, date_audit_hash = read_json(F / "financial-announcement-date-audit.json")
    std, std_hash = read_json(F / "standardization-audit.json")
    manifest, _ = read_json(R / "latest_manifest.json")
    raw_cov, _ = read_json(R / "coverage_audit.json")
    report_index, _ = read_json(V / "issuer-report-index-49.json")
    candidate, candidate_hash = read_json(I / "china-hk-membership-candidate-audit.json")
    current_weights_path = I / "current-csi-weights-audit.json"
    current_weights = json.loads(current_weights_path.read_text(encoding="utf-8")) if current_weights_path.exists() else None

    membership_summaries = {}
    for code, item in (candidate.get("indexes") or {}).items():
        membership_summaries[code] = {
            "name": item.get("name"), "start_month": item.get("start_month"),
            "end_month": item.get("last_found_month"), "found_months": item.get("found_months"),
            "expected_months": item.get("expected_months"),
            "membership_observations": item.get("total_membership_observations"),
            "invalid_snapshots": item.get("snapshots_with_invalid_symbols"),
            "duplicate_snapshots": item.get("snapshots_with_duplicates"),
            "source_status": "third_party_reference_only"
        }
    audit = {
        "schema_version": "1.0.0",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "overall_status": "PARTIAL_EVIDENCE_AUDIT",
        "shenzhen_margin": {
            "official_query_rows": len(merged["rows"]),
            "sse_calendar_rows": len(merged["sse_dates"]),
            "pending_dates": len(merged["pending"]),
            "failed_attempts_in_checkpoint": len(merged["failures"]),
            "date_binding": "query_parameter_txtDate; response body lacks independently parsed date field",
            "proxy_calibration_overlap": calibration.get("proxy_exact_date_overlap_rows"),
            "official_data_complete": not bool(merged["pending"]),
            "proxy_remains_non_official": True
        },
        "china_hk_membership": {
            "candidate_archive": candidate.get("source_repository"),
            "candidate_commit": candidate.get("source_commit"),
            "candidate_rights": candidate.get("underlying_index_data_rights"),
            "raw_rows_redistribution": candidate.get("redistribution"),
            "production_backtest_approved": False,
            "monthly_snapshot_coverage": membership_summaries,
            "effective_date_ledger_available": False,
            "historical_constituent_weights_available": False,
            "historical_weight_rows": 0,
            "current_csi_weight_audit": current_weights.get("status") if current_weights else "NOT_YET_COLLECTED",
            "current_csi_weight_summary": current_weights.get("indexes") if current_weights else {},
            "known_quality_findings": candidate.get("quality_findings", []),
            "official_acquisition_routes": candidate.get("official_acquisition_routes", []),
            "interpretation": "Monthly Symbol/Name snapshots are reference-only, do not encode inclusion/effective dates, and do not provide float-adjusted historical weights. Do not use them as a complete production point-in-time constituent ledger."
        },
        "financial_source_verification": {
            "raw_archive": manifest.get("raw_file"),
            "raw_archive_sha256": manifest.get("sha256"),
            "provider": "Sina Finance via AKShare",
            "retrieved_statements": manifest.get("retrieved"),
            "statement_requests": manifest.get("statement_requests"),
            "provider_errors": manifest.get("errors"),
            "official_report_index_records": len(report_index.get("records", [])),
            "official_annual_report_links_2021_2025": report_index.get("annualReportLinksTotal2021To2025"),
            "dated_financial_values": pit.get("annualFinancialValuesWithAnnouncementDate"),
            "financial_metric_values": pit.get("annualFinancialMetricValues"),
            "officially_verified_metric_values": pit.get("annualFinancialValuesOfficiallyVerified"),
            "source_verification_pending": pit.get("annualFinancialValuesSourceVerificationPending"),
            "verification_queue_rows": queue_summary.get("queue_rows"),
            "verification_queue_matches_pending": queue_summary.get("queue_matches_pit_pending_count"),
            "financial_values_verified_by_report_link_alone": False,
            "valuation_vintage_verified": False,
            "announcement_date_audit": {
                "metric_values": date_audit.get("metric_values"),
                "official_report_index_dates": date_audit.get("official_report_index_dates"),
                "provider_date_matches_official": date_audit.get("provider_dates_matching_official"),
                "provider_date_mismatches_official": date_audit.get("provider_dates_mismatching_official"),
                "provider_only_unverified_dates": date_audit.get("provider_only_dates_without_official_report_link"),
                "strict_pit_date_rule": date_audit.get("strict_pit_date_rule"),
                "mismatch_samples": date_audit.get("mismatch_samples", [])[:10]
            },
            "pit_rule": pit.get("financialPointInTimeRule"),
            "remaining_limitation": "All values still require line-item comparison against original issuer reports; a matched announcement date does not prove source value correctness or vendor vintage."
        },
        "raw_financial_archive_coverage": {
            "master_companies": raw_cov.get("scope", {}).get("master_companies"),
            "unique_a_share_codes": raw_cov.get("scope", {}).get("unique_a_share_codes"),
            "unique_hk_codes": raw_cov.get("scope", {}).get("unique_hk_codes"),
            "companies_with_all_statement_requests_retrieved": raw_cov.get("companies_with_all_statement_requests_retrieved"),
            "provider": "Sina Finance via AKShare; raw archive is not itself an official exchange/issuer filing archive"
        },
        "source_hashes": {
            "membership_candidate_audit_sha256": candidate_hash,
            "financial_standardization_audit_sha256": std_hash,
            "financial_archive_sha256": manifest.get("sha256"),
            "financial_announcement_date_audit_sha256": date_audit_hash,
            "official_report_index_records": len(report_index.get("records", []))
        },
        "next_gates": [
            "Restore SZSE network access or obtain an authorized daily historical export; until then preserve verified query-date observations and leave the other dates missing.",
            "Acquire licensed historical CSI constituent weights and effective-date changes; current/latest snapshot weights are not historical weights.",
            "Acquire licensed Hang Seng historical constituent-weight/effective-date data; public reports and current constituent pages do not substitute for the full historical ledger.",
            "Complete the 4,577 item-level official filing checks in the generated verification queue.",
            "Acquire point-in-time valuation vintages and historical analyst estimates/revisions before production backtesting."
        ]
    }
    write_json(I / "china-hk-financial-evidence-audit.json", audit)
    return audit

def main():
    merged = reconcile_official_szse_checkpoint()
    calibration = build_calibration(merged["rows"], merged["progress_sha256"], merged["official_sha256"])
    queue = build_financial_queue()
    candidate, _ = read_json(I / "china-hk-membership-candidate-audit.json")
    foundation = build_foundation_audit(candidate, queue, calibration, merged)
    print(json.dumps({
        "official_szse_rows": len(merged["rows"]), "official_szse_pending_dates": len(merged["pending"]),
        "proxy_calibration_overlap_rows": calibration.get("proxy_exact_date_overlap_rows"),
        "financial_verification_queue_rows": queue.get("queue_rows"),
        "queue_matches_pending_count": queue.get("queue_matches_pit_pending_count"),
        "membership_indexes": len(foundation["china_hk_membership"]["monthly_snapshot_coverage"]),
        "historical_weights": foundation["china_hk_membership"]["historical_weight_rows"],
        "status": foundation["overall_status"]
    }, ensure_ascii=False, indent=2))
    if queue.get("queue_matches_pit_pending_count") is not True:
        raise SystemExit("Financial verification queue does not match PIT pending count")

if __name__ == "__main__":
    main()
