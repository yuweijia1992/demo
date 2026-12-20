#!/usr/bin/env python3
"""Quality gates for the reproducible 50-year FIRE simulation output."""
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
p=ROOT/"data/investment-portfolio-stress-fire.json"
d=json.loads(p.read_text(encoding="utf-8"))
assert d.get("status")=="PASS_COMMON_SAMPLE_PROXY", "Unexpected simulation status"
sample=d["sample"]
assert sample["rows"]>=120, f"Insufficient common observations: {sample['rows']}"
assert sample["segments"]>=1
assert len(d["matrix_sha256"])==64
cmp=d["fire_comparison_42_45_52_common_paths"]
assert cmp["paths_per_cell"]==10000
assert set(cmp["blocks"])=={"12","24","36"}
for block,b in cmp["blocks"].items():
    assert b["same_paths_verified"] is True
    assert b["same_paths_across_allocations"] is True
    assert len(b["sample_plan_sha256"])==64
    assert set(b["allocations"])=={"42_equity","45_equity","52_equity"}
    for allocation, modes in b["allocations"].items():
        assert set(modes)=={"fixed","dynamic"}
        for mode,metrics in modes.items():
            assert metrics["paths"]==10000
            assert metrics["depleted_paths"] + metrics["surviving_paths"] == 10000
            assert abs(metrics["depletion_share"] - metrics["depleted_paths"]/10000) < 1e-12
            assert abs(metrics["survival_share"] - metrics["surviving_paths"]/10000) < 1e-12
            assert metrics["guardrail_adjustment_counts_total_across_paths"]["cuts"] >= 0
            assert metrics["guardrail_adjustment_counts_total_across_paths"]["raises"] >= 0
            assert metrics["guardrail_adjustments_mean_per_path"]["cuts"] >= 0
            assert metrics["guardrail_adjustments_mean_per_path"]["raises"] >= 0
            for key in ("depletion_share","survival_share"):
                assert 0<=metrics[key]<=1
            assert abs(metrics["depletion_share"]+metrics["survival_share"]-1)<1e-12
            for key in ("median_ending_real_wealth_rmb",
                        "ending_real_wealth_p05_rmb",
                        "ending_real_wealth_p95_rmb",
                        "median_cumulative_real_consumption_rmb",
                        "cumulative_real_consumption_p05_rmb",
                        "cumulative_real_consumption_p95_rmb",
                        "worst_5pct_lifetime_real_consumption_mean_rmb"):
                assert metrics[key]>=0, f"Invalid {key} in {allocation}/{mode}/{block}"
            assert metrics["sample_plan_sha256"]==b["sample_plan_sha256"]
print("FIRE QA PASS: 42/45/52 equity, 10,000 paths, 12/24/36-month blocks, fixed/dynamic spending, common path hashes and consumption/wealth metrics.")
