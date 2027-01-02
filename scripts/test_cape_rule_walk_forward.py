#!/usr/bin/env python3
"""Quality gates for the chronological CAPE valuation-rule pilot."""
import csv
import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SUMMARY = ROOT / "data/research/cape_rule_calibration.json"
MONTHLY = ROOT / "data/research/cape_rule_calibration_monthly.csv"

d = json.loads(SUMMARY.read_text(encoding="utf-8"))
assert d["status"] == "PILOT_ONLY_NOT_GLOBAL_POLICY"
sample = d["sample"]
assert sample["segments_used_for_headline"] == 1
assert sample["months"] >= 60
assert sample["eligible_segments_total"] >= 1
assert d["out_of_sample_evaluation"]["thresholds_tuned_on_test"] is False
windows = d["out_of_sample_evaluation"]["windows"]
assert windows["train"]["months"] >= 18
assert windows["validation"]["months"] >= 18
assert windows["test"]["months"] >= 24
assert windows["train"]["end"] < windows["validation"]["start"] < windows["test"]["start"]
assert d["out_of_sample_evaluation"]["status"] == "PASS_MINIMUM_CHRONOLOGICAL_TEST_SAMPLE"
assert set(d["strategies"]) == {"SP500_buy_hold", "Fixed_60_40", "CAPE_tilt_100_75_50"}
for name, strategy in d["strategies"].items():
    assert strategy["months"] == sample["months"]
    assert math.isfinite(strategy["annualized_return"])
    assert math.isfinite(strategy["annualized_volatility"])
    assert strategy["max_drawdown"] <= 0
    assert strategy["terminal_wealth_multiple"] > 0
    assert set(windows["test"]["strategies"][name]) >= {
        "months", "annualized_return", "annualized_volatility", "max_drawdown"
    }

with MONTHLY.open(encoding="utf-8-sig", newline="") as f:
    rows = list(csv.DictReader(f))
assert rows
assert {r["strategy"] for r in rows} == set(d["strategies"])
primary_id = str(sample["primary_segment_id"])
for strategy in d["strategies"]:
    selected = [r for r in rows if r["strategy"] == strategy and r["segment_id"] == primary_id]
    assert len(selected) == sample["months"]
    dates = [r["date"] for r in selected]
    assert dates[0] == sample["start"] and dates[-1] == sample["end"]
    ordinal = lambda x: int(x[:4]) * 12 + int(x[5:7]) - 1
    assert all(ordinal(b) == ordinal(a) + 1 for a, b in zip(dates, dates[1:]))
assert all(r["is_primary_segment"] == "True" for r in rows if r["segment_id"] == primary_id)

print(json.dumps({
    "status": "PASS_CHRONOLOGICAL_WALK_FORWARD",
    "sample": sample,
    "oos_windows": {k: {"start": v["start"], "end": v["end"], "months": v["months"]}
                    for k, v in windows.items()},
    "oos_test_months": windows["test"]["months"],
    "disconnected_segments_excluded": len(d["excluded_segments"]),
}, ensure_ascii=False, indent=2))
