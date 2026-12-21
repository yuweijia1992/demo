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
assert cmp["path_horizon_months"]==600
assert cmp["path_plan_count_per_block"]==10000
assert set(cmp["blocks"])=={"12","24","36"}
for block,b in cmp["blocks"].items():
    assert b["same_paths_verified"] is True
    assert b["same_paths_across_allocations"] is True
    assert len(b["sample_plan_sha256"])==64
    assert set(b["allocations"])=={"42_equity","45_equity","52_equity"}
    all_hashes = {
        metrics["sample_plan_sha256"]
        for modes in b["allocations"].values()
        for metrics in modes.values()
    }
    assert all_hashes == {b["sample_plan_sha256"]}, "Allocations/modes do not share one bootstrap plan"
    for allocation, modes in b["allocations"].items():
        assert set(modes)=={"fixed","dynamic"}
        for mode,metrics in modes.items():
            assert metrics["paths"]==10000
            assert metrics["depleted_paths"] + metrics["surviving_paths"] == 10000
            max_lifetime_spend = 50 * 80000 * 1.10
            for key in ("median_cumulative_real_consumption_rmb",
                        "cumulative_real_consumption_p05_rmb",
                        "cumulative_real_consumption_p95_rmb",
                        "worst_5pct_lifetime_real_consumption_mean_rmb"):
                assert 0 <= metrics[key] <= max_lifetime_spend + 1e-6, f"Out-of-range lifetime consumption: {key}"
            assert metrics["ending_real_wealth_p05_rmb"] <= metrics["median_ending_real_wealth_rmb"] <= metrics["ending_real_wealth_p95_rmb"]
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
# High-precision sequential-bear tests: 35% defensive reference plus 42/45/52% target cases.
sequence=d.get("sequence_risk_and_dynamic_spending")
assert isinstance(sequence,dict), "Missing 10k sequence-risk results"
expected_equities={"35_equity","42_equity","45_equity","52_equity"}
expected_labels={
    "none_fixed","none_dynamic",
    "pre_retirement_fixed","pre_retirement_dynamic",
    "post_retirement_fixed","post_retirement_dynamic",
    "pre_and_post_fixed","pre_and_post_dynamic"
}
assert set(sequence)==expected_equities
assert sum(len(cells) for by_block in sequence.values() for cells in by_block.values())==96
for equity,by_block in sequence.items():
    assert set(by_block)=={"12","24","36"}
    for block,scenarios in by_block.items():
        assert set(scenarios)==expected_labels, f"Incomplete sequence scenarios: {equity}/{block}"
        for label,m in scenarios.items():
            assert m["paths"]==10000, f"Wrong path count: {equity}/{block}/{label}"
            assert m["block_months"]==int(block)
            assert len(m["bootstrap_path_sha256"])==64
            assert 0<=m["depletion_share"]<=1
            assert m["ending_capital_p05_rmb"]<=m["median_ending_real_capital_rmb"]<=m["ending_capital_p95_rmb"]
            assert m["cumulative_real_consumption_p05_rmb"]<=m["median_cumulative_real_consumption_rmb"]<=m["cumulative_real_consumption_p95_rmb"]
            assert 0<=m["worst_5pct_lifetime_real_consumption_mean_rmb"]<=m["median_cumulative_real_consumption_rmb"]
# Same sampled bootstrap blocks must be reused across equity weights for each block/scenario.
for block in ("12","24","36"):
    for label in expected_labels:
        hashes={sequence[equity][block][label]["bootstrap_path_sha256"] for equity in expected_equities}
        assert len(hashes)==1, f"Sequence common-path mismatch at {block}m/{label}"
# Stability cells: 5 allocations x 3 blocks x 3 fixed seeds, 1,000 paths each.
stability=d.get("fire_stability_1000",{})
assert set(stability)=={"35_equity","40_equity","42_equity","45_equity","52_equity"}
for equity,by_block in stability.items():
    assert set(by_block)=={"12","24","36"}
    for block,by_seed in by_block.items():
        assert set(by_seed)=={"20261209","20261210","20261211"}
        for seed,m in by_seed.items():
            assert m["paths"]==1000 and m["block_months"]==int(block)
            assert len(m["bootstrap_path_sha256"])==64
for block in ("12","24","36"):
    for seed in ("20261209","20261210","20261211"):
        hashes={stability[equity][block][seed]["bootstrap_path_sha256"] for equity in stability}
        assert len(hashes)==1, f"Stability common-path mismatch at {block}m/{seed}"
assert sum(m["paths"] for by_block in sequence.values() for cells in by_block.values() for m in cells.values())==960000
print("FIRE QA PASS: stability 45 cells / 45,000 paths + sequence 96 cells / 960,000 paths + common-path 18 cells / 180,000 paths; all fixed/dynamic and common-path checks passed.")
