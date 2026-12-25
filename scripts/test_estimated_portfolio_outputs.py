#!/usr/bin/env python3
"""Validate the estimated backtest and 50-year FIRE output against its source matrix."""
from __future__ import annotations
import csv, hashlib, json, math
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MATRIX = ROOT / "data/investment-monthly-estimated.csv"
AUDIT = ROOT / "data/investment-estimation-audit.json"
BACKTEST = ROOT / "data/investment-portfolio-backtest-estimated.json"
BACKTEST_CSV = ROOT / "data/investment-portfolio-monthly-estimated.csv"
FIRE = ROOT / "data/investment-portfolio-stress-fire-estimated.json"

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

audit = json.loads(AUDIT.read_text(encoding="utf-8"))
backtest = json.loads(BACKTEST.read_text(encoding="utf-8"))
fire = json.loads(FIRE.read_text(encoding="utf-8"))
matrix_sha = sha(MATRIX)
audit_sha = sha(AUDIT)

assert backtest.get("matrix_sha256") == matrix_sha
assert backtest.get("manifest_sha256") == audit_sha
assert backtest.get("status") == "PASS_PROXY_BASELINE"
assert backtest.get("proxy_portfolio", {}).get("observations") == 249
assert backtest.get("proxy_portfolio", {}).get("segments") == 1
assert backtest["proxy_portfolio"]["coverage_start"] == "2006-02"
assert backtest["proxy_portfolio"]["coverage_end"] == "2026-10"
assert set(backtest.get("risk_sensitivity", {})) == {"52_equity","45_equity","42_equity","40_equity","35_equity"}

with BACKTEST_CSV.open(encoding="utf-8-sig", newline="") as f:
    monthly = list(csv.DictReader(f))
assert len(monthly) == 249
assert monthly[0]["month"] == "2006-02" and monthly[-1]["month"] == "2026-10"
assert "2016-09" in {r["month"] for r in monthly}, "Cash proxy month should be included in estimated sample"

assert fire.get("status") == "PASS_COMMON_SAMPLE_PROXY"
assert fire.get("matrix_sha256") == matrix_sha
assert fire.get("sample", {}).get("rows") == 249
assert fire.get("sample", {}).get("segments") == 1
assert fire["sample"]["start"] == "2006-02"
assert fire["sample"]["end"] == "2026-10"
assert fire.get("data_layer", {}).get("classification") == "ESTIMATED_AND_ALTERNATE_SOURCE_NOT_OFFICIAL_COMPLETE_HISTORY"
cmp = fire.get("fire_comparison_42_45_52_common_paths", {})
assert cmp.get("paths_per_cell") == 10000
assert cmp.get("path_horizon_months") == 600
assert set(cmp.get("blocks", {})) == {"12","24","36"}
for block, result in cmp["blocks"].items():
    assert result.get("same_paths_verified") is True
    assert result.get("same_paths_across_allocations") is True
    assert set(result.get("allocations", {})) == {"42_equity","45_equity","52_equity"}
    assert len(result.get("sample_plan_sha256", "")) == 64
    for allocation, modes in result["allocations"].items():
        assert set(modes) == {"fixed","dynamic"}
        for mode, values in modes.items():
            assert values["paths"] == 10000
            assert values["sample_plan_sha256"] == result["sample_plan_sha256"]
            assert 0 <= values["depletion_share"] <= 1
            assert 0 <= values["survival_share"] <= 1
            assert math.isclose(values["depletion_share"] + values["survival_share"], 1, abs_tol=1e-12)

print(json.dumps({
    "status":"PASS",
    "sample":fire["sample"],
    "matrix_sha256":matrix_sha,
    "backtest_observations":backtest["proxy_portfolio"]["observations"],
    "fire_common_path_blocks":sorted(cmp["blocks"]),
    "paths_per_cell":cmp["paths_per_cell"],
    "include_2016_09_cash_proxy":True,
},ensure_ascii=False,indent=2))
