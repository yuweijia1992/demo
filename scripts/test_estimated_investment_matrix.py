#!/usr/bin/env python3
"""Quality gates for the separately published estimated/proxy monthly matrix."""
from __future__ import annotations
import csv, hashlib, json, math
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data/investment-monthly-estimated.csv"
AUDIT = ROOT / "data/investment-estimation-audit.json"
RAW = ROOT / "data/investment-monthly.csv"

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def month_no(s):
    y, m = map(int, s.split("-"))
    return y * 12 + m - 1

audit = json.loads(AUDIT.read_text(encoding="utf-8"))
assert audit["status"] == "PASS_WITH_MODELLED_PROXY"
assert audit["classification"] == "ESTIMATED_AND_ALTERNATE_SOURCE_NOT_OFFICIAL_COMPLETE_HISTORY"
assert audit["raw_matrix_sha256"] == sha(RAW), "Canonical raw matrix was changed after the estimate build"
assert audit["estimated_matrix_sha256"] == sha(DATA), "Estimated matrix SHA does not match audit"

with DATA.open(encoding="utf-8-sig", newline="") as f:
    rows = list(csv.DictReader(f))
assert len(rows) == 249, f"Expected 249 complete monthly rows, got {len(rows)}"
dates = [r["date"] for r in rows]
assert dates[0] == "2006-02" and dates[-1] == "2026-10"
assert len(set(dates)) == len(dates)
assert all(month_no(b) == month_no(a) + 1 for a, b in zip(dates, dates[1:])), "Estimated sample crosses a gap"

core = [
    "csi300_total_return_pct", "cn_dividend_total_return_cny_pct",
    "hang_seng_estimated_proxy_total_return_cny_pct", "sp500_total_return_cny_pct",
    "china_bond_wealth_return_cny_pct", "gold_cny_return_pct",
    "cny_cash_total_return_estimated_pct", "china_cpi_mom_pct",
]
for row in rows:
    for field in core:
        value = float(row[field])
        assert math.isfinite(value), f"Non-finite/missing {field} at {row['date']}"
        assert row.get(field + "_quality"), f"Missing quality flag {field} at {row['date']}"
        assert row.get(field + "_source"), f"Missing source {field} at {row['date']}"
        assert row.get(field + "_method"), f"Missing method {field} at {row['date']}"

by_month = {r["date"]: r for r in rows}
assert by_month["2026-09"]["csi300_total_return_pct_quality"] == "OBSERVED_ALTERNATE_OFFICIAL_INDEX"
assert by_month["2026-10"]["csi300_total_return_pct_quality"] == "OBSERVED_ALTERNATE_OFFICIAL_INDEX"
assert by_month["2026-08"]["sp500_total_return_cny_pct_quality"] == "SHILLER_DERIVED_CNY_TOTAL_RETURN_PROXY"
assert by_month["2026-09"]["sp500_total_return_cny_pct_quality"] == "SHILLER_DERIVED_CNY_TOTAL_RETURN_PROXY"
assert by_month["2026-10"]["sp500_total_return_cny_pct_quality"] == "SHILLER_DERIVED_CNY_TOTAL_RETURN_PROXY"

cash_fallback = audit["cash_fallback_months"]
expected_cash_fallback = ["2016-09","2016-10","2016-11","2016-12","2017-01","2017-02","2017-03"]
assert cash_fallback == expected_cash_fallback, f"Unexpected cash proxy gap fill list: {cash_fallback}"
assert all(by_month[m]["cny_cash_total_return_estimated_pct_quality"] == "INVESTABLE_CASH_ETF_PROXY" for m in expected_cash_fallback)
with RAW.open(encoding="utf-8-sig", newline="") as f:
    raw = {r["date"]: r for r in csv.DictReader(f)}
assert not raw["2016-09"]["cny_cash_return_pct"], "Original suspect H11025 month must remain blank"

pre_hsi = [r for r in rows if r["hang_seng_estimated_proxy_total_return_cny_pct_quality"] == "MODELLED_HSI_PRICE_PLUS_DIVIDEND_AND_FX"]
assert len(pre_hsi) == 24, f"Expected 24 pre-2800 HSI model months, got {len(pre_hsi)}"
assert all(r.get("hang_seng_dividend_yield_base_pct") is not None for r in pre_hsi)
assert all(float(r["hang_seng_dividend_yield_low_pct"]) <= float(r["hang_seng_dividend_yield_base_pct"]) <= float(r["hang_seng_dividend_yield_high_pct"]) for r in pre_hsi)

prelaunch_dividend = [r for r in rows if r["cn_dividend_total_return_cny_pct_quality"] == "BACKFILLED_PRE_PUBLICATION_OFFICIAL_INDEX"]
assert len(prelaunch_dividend) >= 20, "Pre-publication H00922 backfill is not being identified"
assert any(r["hang_seng_estimated_proxy_total_return_cny_pct_quality"] == "INVESTABLE_ETF_PROXY" for r in rows)
assert all(r["gold_cny_return_pct_quality"] == "OBSERVED_SOURCE" for r in rows)
assert len(audit["input_sha256"]) == 6

print(json.dumps({
    "status":"PASS",
    "rows":len(rows),
    "range":[dates[0],dates[-1]],
    "segments":1,
    "pre_2800_hsi_model_months":len(pre_hsi),
    "prelaunch_dividend_backfill_months":len(prelaunch_dividend),
    "cash_etf_fallback_months":cash_fallback,
    "estimated_matrix_sha256":audit["estimated_matrix_sha256"],
},ensure_ascii=False,indent=2))
