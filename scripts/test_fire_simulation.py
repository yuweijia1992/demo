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
# Baseline 50-year FIRE results: five allocations x three spending levels x three blocks x two CPI cases.
baseline=d.get("fire_simulation",{})
assert set(baseline)=={"35_equity","40_equity","42_equity","45_equity","52_equity"}
for equity,by_spend in baseline.items():
    assert set(by_spend)=={"80000","90000","100000"}
    for spend,by_block in by_spend.items():
        assert set(by_block)=={"12","24","36"}
        for block,scenarios in by_block.items():
            assert set(scenarios)=={"base","inflation_5pct_first_5y"}
            for label,cell in scenarios.items():
                assert cell["paths"]==1000, f"Baseline path count mismatch: {equity}/{spend}/{block}/{label}"
                assert cell["block_months"]==int(block)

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
# First-year crash overlays: 42/45/52% x 20/30/35% x fixed/dynamic x 12/24/36m.
early=d.get("first_year_crash_and_dynamic_spending",{})
assert set(early)=={"42_equity","45_equity","52_equity"}
for equity,by_block in early.items():
    assert set(by_block)=={"12","24","36"}
    for block,by_shock in by_block.items():
        assert set(by_shock)=={"20","30","35"}
        for shock,by_mode in by_shock.items():
            assert set(by_mode)=={"fixed","dynamic"}
            for mode,m in by_mode.items():
                assert m["paths"]==10000, f"Wrong first-year crash path count: {equity}/{block}/{shock}/{mode}"
                assert m["block_months"]==int(block)
                assert abs(m["first_year_shock_pct"]-int(shock)/100)<1e-12
                assert m["stress_sequence"]=="none"
                assert 0<=m["depletion_share"]<=1
                assert m["ending_capital_p05_rmb"]<=m["median_ending_real_capital_rmb"]<=m["ending_capital_p95_rmb"]
                assert m["cumulative_real_consumption_p05_rmb"]<=m["median_cumulative_real_consumption_rmb"]<=m["cumulative_real_consumption_p95_rmb"]
                assert 0<=m["worst_5pct_lifetime_real_consumption_mean_rmb"]<=m["median_cumulative_real_consumption_rmb"]
                assert len(m["bootstrap_path_sha256"])==64
# The exact same month-block plan must be replayed across all weights, shock levels and modes.
for block in ("12","24","36"):
    hashes={
        early[equity][block][shock][mode]["bootstrap_path_sha256"]
        for equity in early for shock in ("20","30","35") for mode in ("fixed","dynamic")
    }
    assert len(hashes)==1, f"First-year crash common-path mismatch at {block}m"
assert sum(m["paths"] for by_block in early.values() for by_shock in by_block.values()
           for by_mode in by_shock.values() for m in by_mode.values())==540000

# First-year shock timing unit test: zero-return paths lose exactly 20% once, at month 12.
import importlib.util
spec=importlib.util.spec_from_file_location("portfolio_stress_fire",ROOT/"scripts/build_portfolio_stress_fire.py")
firemod=importlib.util.module_from_spec(spec)
spec.loader.exec_module(firemod)
synthetic=[]
for i in range(120):
    y=2000+i//12; mo=i%12+1
    synthetic.append({"date":f"{y:04d}-{mo:02d}",**{k:0.0 for k in firemod.make_weights(.42)},"cpi":0.0})
plans=firemod.build_fire_path_plans([synthetic],12,8,20261224,600)
no_shock=firemod.fire_guardrail([synthetic],firemod.make_weights(.42),10000000,0,12,8,20261224,
    stress="none",dynamic=False,path_plans=plans,first_year_shock_pct=0.0)
one_shock=firemod.fire_guardrail([synthetic],firemod.make_weights(.42),10000000,0,12,8,20261224,
    stress="none",dynamic=False,path_plans=plans,first_year_shock_pct=0.20)
assert abs(no_shock["median_ending_real_capital_rmb"]-10000000)<1e-6
assert abs(one_shock["median_ending_real_capital_rmb"]-8000000)<1e-6, "First-year shock must be applied once at month 12 before withdrawal."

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
print("FIRE QA PASS: baseline 90 cells / 90,000 paths + stability 45 cells / 45,000 paths + sequence 96 cells / 960,000 paths + first-year crash 54 cells / 540,000 paths + common-path 18 cells / 180,000 paths; all fixed/dynamic, timing and common-path checks passed.")
