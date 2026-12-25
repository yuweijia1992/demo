#!/usr/bin/env python3
"""Browser-level smoke tests for the deployed investment control center."""
from __future__ import annotations
import csv
import io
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

    with page.expect_download(timeout=20000) as download_info:
        page.locator("#exportRebBtn").click()
    download = download_info.value
    payload = Path(download.path()).read_text(encoding="utf-8-sig")
    parsed = list(csv.reader(io.StringIO(payload)))
    check("rebalance_csv_export", len(parsed) >= 1 and len(parsed[0]) >= 5,
          f"download={download.suggested_filename}; rows={len(parsed)}")

    page.locator("#macroRefreshBtn").click()
    page.wait_for_function("!document.querySelector('#macroUpdateStatus')?.textContent.includes('正在读取')",
                           timeout=30000)
    check("macro_refresh_action", "失败" not in page.locator("#macroUpdateStatus").inner_text(),
          page.locator("#macroUpdateStatus").inner_text())

    page.goto(BASE + "/articles/investment-decision-engine.html", wait_until="networkidle", timeout=60000)
    check("decision_engine_http", page.url.endswith("investment-decision-engine.html"), page.url)
    check("decision_engine_controls", page.locator("#runDecision").count() == 1
          and page.locator("#exportAll").count() == 1, "decision and export controls exist")
    check("no_browser_uncaught_errors", not errors, "; ".join(errors[:5]))
    json_failures = [x for x in responses if x["status"] >= 400]
    check("json_requests", not json_failures, str(json_failures[:5]))
    browser.close()

print({"status": "FAIL" if failures else "PASS", "checks": checks, "failures": failures})
if failures:
    sys.exit(1)
