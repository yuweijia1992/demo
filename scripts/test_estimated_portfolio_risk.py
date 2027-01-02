#!/usr/bin/env python3
"""Quality gates for estimated historical risk dashboard outputs."""
import csv, hashlib, json, math
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MATRIX = ROOT / "data/investment-monthly-estimated.csv"
AUDIT = ROOT / "data/investment-estimation-audit.json"
DASH = ROOT / "data/research/portfolio-risk-dashboard-estimated.json"
CORR = ROOT / "data/research/asset-correlation-matrix-estimated.csv"
NAV = ROOT / "data/research/portfolio-nav-monthly-estimated.csv"
STRESS = ROOT / "data/research/portfolio-stress-scenarios-estimated.csv"

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

d = json.loads(DASH.read_text(encoding="utf-8"))
assert d["status"] == "PROVISIONAL_PROXY_RESEARCH"
assert d["classification"] == "ESTIMATED_AND_ALTERNATE_SOURCE_NOT_OFFICIAL_COMPLETE_HISTORY"
assert d["matrix_sha256"] == sha(MATRIX)
assert d["estimation_audit_sha256"] == sha(AUDIT)
assert d["sample"] == {
    "start": "2006-02", "end": "2026-10", "months": 249, "segments": 1,
    "complete_case_rule": "All seven sleeves present; no missing-value fill in risk engine; upstream estimates are explicitly row-labelled.",
}
assert len(d["target_weights"]) == 7
assert math.isclose(sum(d["target_weights"].values()), 1.0, abs_tol=1e-12)
assert sorted(round(x, 2) for x in d["target_weights"].values()) == [0.08,0.10,0.10,0.10,0.14,0.20,0.28]
assert set(d["strategies"]) == {"buy_hold","annual","threshold"}
for name, s in d["strategies"].items():
    assert s["months"] == 249
    assert math.isfinite(s["annualized_return"])
    assert math.isfinite(s["annualized_volatility"]) and s["annualized_volatility"] >= 0
    assert math.isfinite(s["max_drawdown"]) and s["max_drawdown"] <= 0
    assert s["terminal_wealth_multiple"] >= 0
    assert s["one_way_transaction_cost"] == 0.001
    assert s["months_to_recover_old_peak"] is None or s["months_to_recover_old_peak"] >= 0
    assert 0 <= s["historical_var_95_loss"] <= 1
    assert 0 <= s["historical_cvar_95_loss"] <= 1
    assert s["historical_cvar_95_loss"] + 1e-12 >= s["historical_var_95_loss"]
    assert 0 <= s["historical_var_99_loss"] <= 1
    assert 0 <= s["historical_cvar_99_loss"] <= 1
    assert s["historical_cvar_99_loss"] + 1e-12 >= s["historical_var_99_loss"]
    assert s["historical_var_99_tail_observations"] >= 1
assert d.get("formal_strategy_eligible") is False
assert d.get("cost_model_status") == "PARTIAL_SENSITIVITY_ONLY"
assert d["risk_contribution"]["status"] == "PASS_ESTIMATED_SAMPLE_COVARIANCE"
assert len(d["risk_contribution"]["assets"]) == 7
assert math.isclose(d["risk_contribution"]["contribution_pct_sum"], 100.0, abs_tol=1e-7)
assert math.isclose(
    sum(x["annualized_component_volatility"] for x in d["risk_contribution"]["assets"]),
    d["risk_contribution"]["annualized_portfolio_volatility"],
    rel_tol=1e-8, abs_tol=1e-10,
)
assert d["liquidity_stress"]["status"] == "ILLUSTRATIVE_PROXY_STRESS"
assert len(d["liquidity_stress"]["scenarios"]) == 4
assert all(x["funding_shortfall_pct_nav"] >= 0 for x in d["liquidity_stress"]["scenarios"])
required_cost_components = {
    "management_fee_bps", "custody_fee_bps", "brokerage_commission_bps",
    "bid_ask_spread_bps", "slippage_bps", "stamp_duty_and_transaction_tax",
    "dividend_withholding_tax", "fx_conversion_and_settlement_cost_bps",
    "tracking_difference_bps",
}
assert set(d["cost_assumptions"]["product_level_components"]) == required_cost_components
assert all("UNVERIFIED" in x for x in d["cost_assumptions"]["product_level_components"].values())
assert set(d["cost_assumptions"]["sensitivity"]) == {"0", "10", "25", "50"}
for bps, by_strategy in d["cost_assumptions"]["sensitivity"].items():
    assert set(by_strategy) == {"buy_hold", "annual", "threshold"}
    assert all(x["one_way_cost_bps"] == int(bps) for x in by_strategy.values())
    assert all(x["initial_deployment_cost_bps"] == int(bps) for x in by_strategy.values())

with CORR.open(encoding="utf-8-sig", newline="") as f:
    corr = list(csv.DictReader(f))
assert len(corr) == 7
assert len(corr[0]) == 8
names = set(d["target_weights"])
assert {r["asset"] for r in corr} == names
for row in corr:
    for name in names:
        v = float(row[name])
        assert math.isfinite(v) and -1.000001 <= v <= 1.000001

with NAV.open(encoding="utf-8-sig", newline="") as f:
    nav = list(csv.DictReader(f))
assert len(nav) == 249 * 3
assert {r["strategy"] for r in nav} == {"buy_hold","annual","threshold"}
assert len({r["date"] for r in nav if r["strategy"] == "buy_hold"}) == 249
with STRESS.open(encoding="utf-8-sig", newline="") as f:
    stress = list(csv.DictReader(f))
assert len(stress) == 9
assert "Liquidity selloff" in {r["scenario"] for r in stress}
assert all(math.isfinite(float(r["portfolio_return"])) for r in stress)
assert all(math.isfinite(float(r["loss_cny_at_400w"])) for r in stress)
assert "H00922" in " ".join(d["limitations"])
assert "511990" in " ".join(d["limitations"])
assert "official" in " ".join(d["limitations"]).lower()

print(json.dumps({
    "status":"PASS",
    "sample":d["sample"],
    "weights":d["target_weights"],
    "strategies":{k:{m:v for m,v in x.items() if m in ["annualized_return","annualized_volatility","max_drawdown","terminal_wealth_multiple"]} for k,x in d["strategies"].items()},
    "correlation_rows":len(corr),
    "nav_rows":len(nav),
    "stress_scenarios":len(stress),
    "matrix_sha256":d["matrix_sha256"],
},ensure_ascii=False,indent=2))
