#!/usr/bin/env python3
"""Browser-level smoke tests for the deployed investment control center and evidence status dashboard."""
from __future__ import annotations
import csv
import io
import json
import sys
from pathlib import Path
from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8000"
failures = []
checks = []

def check(name, condition, detail=""):
    checks.append({"name": name, "status": "PASS" if condition else "FAIL", "detail": detail})
    if not condition:
        failures.append(name)

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    page = browser.new_page(accept_downloads=True)
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    responses = []
    page.on("response", lambda response: responses.append({"url": response.url, "status": response.status})
            if response.url.endswith(".json") else None)

    response = page.goto(BASE + "/articles/investment-control-center.html", wait_until="networkidle", timeout=60000)
    check("control_center_http", response is not None and response.status == 200,
          f"HTTP {response.status if response else 'no response'}")

    page.wait_for_function("document.querySelector('#macroCards')?.children.length > 0", timeout=30000)
    page.wait_for_function("document.querySelector('#fireComparisonRows')?.querySelectorAll('tr').length >= 3", timeout=60000)
    macro_text = page.locator("#macroUpdateStatus").inner_text()
    fire_text = page.locator("#fireComparisonStatus").inner_text()
    check("macro_json_rendered", page.locator("#macroCards article").count() >= 5, macro_text)
    check("fire_json_rendered", page.locator("#fireComparisonRows tr").count() >= 3, fire_text)
    check("fire_status_not_blocked", "失败" not in fire_text and "错误" not in fire_text, fire_text)
    fire_footnote = page.locator("#fireComparisonFootnote").inner_text()
    check("estimated_dataset_disclosure", "估计/代理层" in fire_footnote and "Shiller" in fire_footnote and "511990" in fire_footnote, fire_footnote)
    check("estimated_sample_size", page.locator("#fireSample").inner_text().startswith("249个月 / 1段"), page.locator("#fireSample").inner_text())

    page.locator("#calcBtn").click()
    check("allocation_calculation", page.locator("#allocationRows tr").count() >= 4,
          f"rows={page.locator('#allocationRows tr').count()}")

    with page.expect_download(timeout=20000) as download_info:
        page.locator("#exportBtn").click()
    download = download_info.value
    payload = Path(download.path()).read_text(encoding="utf-8-sig")
    parsed = list(csv.reader(io.StringIO(payload)))
    check("holdings_csv_export", len(parsed) >= 2 and len(parsed[0]) >= 4,
          f"download={download.suggested_filename}; rows={len(parsed)}")

    # Create a real rebalance-log row before exporting; a header-only file is not accepted.
    page.locator("#rebDate").fill("2026-12-25")
    page.locator("#rebAction").select_option(index=0)
    page.locator("#rebNote").fill("E2E验收记录")
    page.locator("#addRebBtn").click()
    check("rebalance_log_write", page.locator("#rebRows tr").count() == 1,
          page.locator("#rebRows").inner_text())
    with page.expect_download(timeout=20000) as download_info:
        page.locator("#exportRebBtn").click()
    download = download_info.value
    payload = Path(download.path()).read_text(encoding="utf-8-sig")
    parsed = list(csv.reader(io.StringIO(payload)))
    check("rebalance_csv_export", len(parsed) == 2 and len(parsed[0]) == 8
          and "E2E验收记录" in payload,
          f"download={download.suggested_filename}; rows={len(parsed)}")

    # This button reloads the published snapshot; it does not trigger upstream data collection.
    page.locator("#macroRefreshBtn").click()
    page.wait_for_function("!document.querySelector('#macroUpdateStatus')?.textContent.includes('正在读取')",
                           timeout=30000)
    check("macro_snapshot_reload_action", "读取失败" not in page.locator("#macroUpdateStatus").inner_text(),
          page.locator("#macroUpdateStatus").inner_text())

    page.goto(BASE + "/articles/investment-decision-engine.html", wait_until="networkidle", timeout=60000)
    check("decision_engine_http", page.url.endswith("investment-decision-engine.html"), page.url)
    page.wait_for_function("document.querySelector('#historicalRiskStatus')?.textContent.includes('249 个共同完整月')", timeout=30000)
    risk_status = page.locator("#historicalRiskStatus").inner_text()
    check("estimated_historical_risk_rendered", "249 个共同完整月" in risk_status and "估计/代理研究" in risk_status, risk_status)
    corr_rows = page.locator("#correlationTable table tbody tr").count()
    check("estimated_correlation_rendered", corr_rows == 7, f"correlation rows={corr_rows}")
    page.wait_for_function("document.querySelectorAll('#historicalTailKpis .kpi').length === 4", timeout=30000)
    check("historical_var_cvar_rendered", page.locator("#historicalTailKpis .kpi").count() == 4
          and all(x.strip() not in {"—", ""} for x in page.locator("#historicalTailKpis .kpi strong").all_text_contents()),
          page.locator("#historicalTailKpis").inner_text())
    check("risk_contribution_rendered", page.locator("#riskContributionTable table tbody tr").count() == 7,
          page.locator("#riskContributionTable").inner_text()[:1000])
    check("liquidity_stress_rendered", page.locator("#liquidityStressTable table tbody tr").count() == 4,
          page.locator("#liquidityStressTable").inner_text()[:1000])
    page.locator("#runDecision").click()
    decision_title = page.locator("#decisionTitle").inner_text()
    decision_why = page.locator("#decisionWhy").inner_text()
    check("decision_engine_execution", bool(decision_title.strip()) and decision_title != "等待输入"
          and bool(decision_why.strip()), decision_title + " / " + decision_why)
    page.locator("#saveDecision").click()
    check("decision_log_write", page.locator("#logRows tr").count() == 1,
          page.locator("#logRows").inner_text())
    with page.expect_download(timeout=20000) as download_info:
        page.locator("#exportLog").click()
    log_download = download_info.value
    log_payload = Path(log_download.path()).read_text(encoding="utf-8-sig")
    log_rows = list(csv.reader(io.StringIO(log_payload)))
    check("decision_log_csv_export", len(log_rows) == 2 and len(log_rows[0]) == 6,
          f"download={log_download.suggested_filename}; rows={len(log_rows)}")
    with page.expect_download(timeout=20000) as download_info:
        page.locator("#exportAll").click()
    backup_download = download_info.value
    backup = json.loads(Path(backup_download.path()).read_text(encoding="utf-8"))
    backup_ok = (
        backup.get("format") == "ym-investment-decision-backup"
        and backup.get("schema_version") == "2.0"
        and len(str(backup.get("sha256", ""))) == 64
        and len((backup.get("payload") or {}).get("local_storage", {}).get("decision_logs", [])) == 1
        and "risk_inputs" in (backup.get("payload") or {}).get("local_storage", {})
    )
    check("decision_backup_json_export", backup_ok, backup_download.suggested_filename)
    # Verify actual recovery: remove the local log, import the checksummed backup, and restore it.
    page.once("dialog", lambda dialog: dialog.accept())
    page.locator("#clearLog").click()
    check("decision_log_clear_before_restore", page.locator("#logRows tr").count() == 1
          and "暂无决策记录" in page.locator("#logRows").inner_text(),
          page.locator("#logRows").inner_text())
    page.once("dialog", lambda dialog: dialog.accept())
    page.locator("#backupFile").set_input_files(backup_download.path())
    page.wait_for_function("document.querySelector('#backupStatus')?.textContent.includes('恢复成功')",
                           timeout=30000)
    check("decision_backup_restore", page.locator("#logRows tr").count() == 1
          and "暂无决策记录" not in page.locator("#logRows").inner_text()
          and "恢复成功" in page.locator("#backupStatus").inner_text(),
          page.locator("#backupStatus").inner_text() + " / " + page.locator("#logRows").inner_text())
    # Validate the evidence status page after its source and audit files have been rebuilt.
    status_response = page.goto(BASE + "/articles/investment-system-status.html", wait_until="networkidle", timeout=60000)
    check("system_status_http", status_response is not None and status_response.status == 200,
          f"HTTP {status_response.status if status_response else 'no response'}")
    page.wait_for_function("""(
      document.querySelector('#assetStandardStatus')?.textContent !== '读取中' &&
      document.querySelector('#valuationReadyStatus')?.textContent !== '读取中' &&
      document.querySelector('#pitVersionStatus')?.textContent !== '读取中' &&
      document.querySelector('#fireRobustStatus')?.textContent !== '读取中' &&
      document.querySelector('#releaseManifestStatus')?.textContent !== '读取中'
    )""", timeout=30000)
    check("asset_provenance_status_rendered", bool(page.locator("#assetStandardNote").inner_text()) and "正式策略可用行仍为0" in page.locator("#assetStandardNote").inner_text(),
          page.locator("#assetStandardNote").inner_text())
    check("valuation_readiness_status_rendered", "阻塞" in page.locator("#valuationReadyNote").inner_text(),
          page.locator("#valuationReadyNote").inner_text())
    check("pit_version_gate_rendered", "严格PIT可回测" in page.locator("#pitVersionStatus").inner_text(),
          page.locator("#pitVersionNote").inner_text())
    check("fire_robustness_status_rendered", "确定性情景不是概率" in page.locator("#fireRobustNote").inner_text(),
          page.locator("#fireRobustNote").inner_text())
    check("release_manifest_status_rendered", "SHA256快照一致" in page.locator("#releaseManifestStatus").inner_text(),
          page.locator("#releaseManifestNote").inner_text())
    # Verify the stock, financial and industry panels show the exact audit time and output fingerprint.
    share_response = page.goto(BASE + "/articles/a-share-valuation-v2.html", wait_until="networkidle", timeout=60000)
    check("a_share_valuation_page_http", share_response is not None and share_response.status == 200,
          f"HTTP {share_response.status if share_response else 'no response'}")
    page.wait_for_function("""(
      document.querySelector('#stockAsOf')?.textContent && !document.querySelector('#stockAsOf').textContent.includes('尚未加载') &&
      document.querySelector('#financialAsOf')?.textContent && !document.querySelector('#financialAsOf').textContent.includes('尚未加载') &&
      document.querySelector('#currentSectorDate')?.textContent && !document.querySelector('#currentSectorDate').textContent.includes('未加载')
    )""", timeout=30000)
    stock_status = page.locator("#stockAsOf").inner_text()
    financial_status = page.locator("#financialAsOf").inner_text()
    sector_status = page.locator("#currentSectorDate").inner_text()
    check("stock_snapshot_sha_and_date_rendered", "SHA256" in stock_status, stock_status)
    check("financial_snapshot_sha_and_audit_time_rendered", "SHA256" in financial_status and "审计" in financial_status, financial_status)
    check("industry_snapshot_sha_and_audit_time_rendered", "SHA256" in sector_status and "审计" in sector_status, sector_status)
    check("no_browser_uncaught_errors", not errors, "; ".join(errors[:5]))
    optional_status_audits = ("china-hk-membership-candidate-audit.json", "current-csi-weights-audit.json")
    json_failures = [x for x in responses if x["status"] >= 400 and not any(name in x["url"] for name in optional_status_audits)]
    check("json_requests", not json_failures, str(json_failures[:5]))
    browser.close()

print({"status": "FAIL" if failures else "PASS", "checks": checks, "failures": failures})
if failures:
    sys.exit(1)
