#!/usr/bin/env python3
"""Build historical risk outputs for the confirmed 52/28/10/10 portfolio
using the separately audited estimated/alternate-source monthly data layer.
"""
from __future__ import annotations
import csv
import hashlib
import json
import math
import statistics
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MATRIX = ROOT / "data/investment-monthly-estimated.csv"
AUDIT = ROOT / "data/investment-estimation-audit.json"
OUT = ROOT / "data/research"
OUT.mkdir(parents=True, exist_ok=True)
DASHBOARD = OUT / "portfolio-risk-dashboard-estimated.json"
CORR = OUT / "asset-correlation-matrix-estimated.csv"
NAV = OUT / "portfolio-nav-monthly-estimated.csv"
STRESS_CSV = OUT / "portfolio-stress-scenarios-estimated.csv"
COST = 0.001  # 10 bp per one-way traded notional.
THRESHOLD = 0.05

ASSETS = {
    "A股宽基_CSI300": ("csi300_total_return_pct", 0.20, "CNY"),
    "A股红利_H00922": ("cn_dividend_total_return_cny_pct", 0.14, "CNY"),
    "港股_2800加恒生估计": ("hang_seng_estimated_proxy_total_return_cny_pct", 0.08, "CNY"),
    "美股_SP500_Shiller代理": ("sp500_total_return_cny_pct", 0.10, "CNY"),
    "中国债券_中债财富候选": ("china_bond_wealth_return_cny_pct", 0.28, "CNY"),
    "黄金_人民币金价": ("gold_cny_return_pct", 0.10, "CNY"),
    "人民币现金_H11025加511990": ("cny_cash_total_return_estimated_pct", 0.10, "CNY"),
}
SCENARIOS = {
    "Global recession": {
        "A股宽基_CSI300": -0.35, "A股红利_H00922": -0.28,
        "港股_2800加恒生估计": -0.40, "美股_SP500_Shiller代理": -0.30,
        "中国债券_中债财富候选": 0.03, "黄金_人民币金价": 0.08,
        "人民币现金_H11025加511990": 0.0,
    },
    "Inflation and rate shock": {
        "A股宽基_CSI300": -0.20, "A股红利_H00922": -0.16,
        "港股_2800加恒生估计": -0.22, "美股_SP500_Shiller代理": -0.25,
        "中国债券_中债财富候选": -0.05, "黄金_人民币金价": 0.05,
        "人民币现金_H11025加511990": 0.01,
    },
    "China/HK banking and property stress": {
        "A股宽基_CSI300": -0.40, "A股红利_H00922": -0.30,
        "港股_2800加恒生估计": -0.38, "美股_SP500_Shiller代理": -0.18,
        "中国债券_中债财富候选": 0.03, "黄金_人民币金价": 0.05,
        "人民币现金_H11025加511990": 0.001,
    },
    "Liquidity selloff": {
        "A股宽基_CSI300": -0.30, "A股红利_H00922": -0.25,
        "港股_2800加恒生估计": -0.35, "美股_SP500_Shiller代理": -0.30,
        "中国债券_中债财富候选": -0.04, "黄金_人民币金价": -0.08,
        "人民币现金_H11025加511990": 0.0,
    },
    "Stagflation": {
        "A股宽基_CSI300": -0.25, "A股红利_H00922": -0.18,
        "港股_2800加恒生估计": -0.30, "美股_SP500_Shiller代理": -0.25,
        "中国债券_中债财富候选": -0.06, "黄金_人民币金价": 0.10,
        "人民币现金_H11025加511990": 0.01,
    },
}

def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))

def sha(path: Path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()

def number(value):
    try:
        v = float(value)
        return v / 100 if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None

def maxdd(returns):
    wealth = peak = 1.0
    peak_i = 0
    worst = 0.0
    trough_i = 0
    peak_at_trough = 0
    nav = [1.0]
    for i, r in enumerate(returns, 1):
        wealth *= 1 + r
        nav.append(wealth)
        if wealth > peak:
            peak = wealth
            peak_i = i
        drawdown = wealth / peak - 1
        if drawdown < worst:
            worst = drawdown
            trough_i = i
            peak_at_trough = peak_i
    target = nav[peak_at_trough]
    recovery = None
    for j in range(trough_i + 1, len(nav)):
        if nav[j] >= target:
            recovery = j - trough_i
            break
    ongoing = len(nav) - 1 - trough_i if recovery is None and worst < 0 else 0
    return worst, trough_i - peak_at_trough, recovery, ongoing, nav

def quantile(values, probability):
    """Linear-interpolated empirical quantile; probability must be in [0, 1]."""
    if not values or not 0 <= probability <= 1:
        return None
    ordered = sorted(float(x) for x in values)
    position = (len(ordered) - 1) * probability
    lower = int(math.floor(position))
    upper = int(math.ceil(position))
    if lower == upper:
        return ordered[lower]
    fraction = position - lower
    return ordered[lower] * (1 - fraction) + ordered[upper] * fraction


def historical_tail_risk(returns):
    """Historical monthly loss-tail estimates. Positive values represent losses."""
    if not returns:
        return {}
    q05 = quantile(returns, 0.05)
    q01 = quantile(returns, 0.01)
    tail95 = [x for x in returns if x <= q05]
    tail99 = [x for x in returns if x <= q01]
    return {
        "historical_var_95_loss": max(0.0, -q05),
        "historical_cvar_95_loss": max(0.0, -statistics.mean(tail95)) if tail95 else None,
        "historical_var_99_loss": max(0.0, -q01),
        "historical_cvar_99_loss": max(0.0, -statistics.mean(tail99)) if tail99 else None,
        "historical_var_95_quantile_return": q05,
        "historical_var_99_quantile_return": q01,
        "historical_var_95_tail_observations": len(tail95),
        "historical_var_99_tail_observations": len(tail99),
        "tail_risk_frequency": "monthly",
        "tail_risk_method": "historical empirical quantile; no parametric distribution assumed",
    }


def stats(returns):
    if not returns:
        return {}
    gross = math.prod(1 + x for x in returns)
    ann = gross ** (12 / len(returns)) - 1 if gross > 0 else -1.0
    vol = statistics.stdev(returns) * math.sqrt(12) if len(returns) > 1 else 0.0
    dd, dd_months, recovery, ongoing, nav = maxdd(returns)
    return {
        "months": len(returns), "annualized_return": ann,
        "annualized_volatility": vol, "max_drawdown": dd,
        "drawdown_peak_to_trough_months": dd_months,
        "months_to_recover_old_peak": recovery,
        "ongoing_drawdown_months": ongoing,
        "worst_month": min(returns), "best_month": max(returns),
        "terminal_wealth_multiple": nav[-1],
        **historical_tail_risk(returns),
    }


def sample_covariance(xs, ys):
    if len(xs) != len(ys) or len(xs) < 2:
        return None
    mx, my = statistics.mean(xs), statistics.mean(ys)
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / (len(xs) - 1)


def build_risk_contribution(rows, weights):
    """Euler decomposition of sample covariance portfolio volatility."""
    names = list(weights)
    returns = {name: [row[name] for row in rows] for name in names}
    covariance = {
        a: {b: sample_covariance(returns[a], returns[b]) for b in names}
        for a in names
    }
    cov_times_weight = {
        a: sum(covariance[a][b] * weights[b] for b in names)
        for a in names
    }
    portfolio_variance = sum(weights[a] * cov_times_weight[a] for a in names)
    if portfolio_variance <= 0:
        return {
            "status": "UNAVAILABLE_NON_POSITIVE_VARIANCE",
            "method": "sample covariance with Euler component-volatility decomposition",
            "assets": [],
        }
    monthly_vol = math.sqrt(portfolio_variance)
    annualized_vol = monthly_vol * math.sqrt(12)
    assets = []
    for name in names:
        component_variance = weights[name] * cov_times_weight[name]
        assets.append({
            "asset": name,
            "target_weight": weights[name],
            "component_variance_share": component_variance / portfolio_variance,
            "risk_contribution_pct": component_variance / portfolio_variance * 100,
            "annualized_component_volatility": component_variance / monthly_vol * math.sqrt(12),
            "marginal_monthly_volatility_contribution": cov_times_weight[name] / monthly_vol,
        })
    return {
        "status": "PASS_ESTIMATED_SAMPLE_COVARIANCE",
        "method": "sample covariance with Euler component-volatility decomposition; contributions may be negative when an asset diversifies portfolio risk",
        "sample_months": len(rows),
        "annualized_portfolio_volatility": annualized_vol,
        "contribution_pct_sum": sum(x["risk_contribution_pct"] for x in assets),
        "assets": assets,
    }


def build_liquidity_stress(weights):
    """Illustrative rapid-liquidation stress using only the cash and bond sleeves."""
    cash_weight = weights["人民币现金_H11025加511990"]
    bond_weight = weights["中国债券_中债财富候选"]
    scenarios = []
    for need, haircut in ((0.10, 0.00), (0.20, 0.05), (0.30, 0.10), (0.40, 0.20)):
        available = cash_weight + bond_weight * (1 - haircut)
        bond_sold = min(max(need - cash_weight, 0.0), bond_weight)
        shortfall = max(need - available, 0.0)
        scenarios.append({
            "funding_need_pct_nav": need * 100,
            "cash_available_pct_nav": cash_weight * 100,
            "bond_liquidation_haircut_pct": haircut * 100,
            "cash_plus_bond_liquidity_after_haircut_pct_nav": available * 100,
            "bond_sale_pct_nav": bond_sold * 100,
            "forced_sale_loss_pct_nav": bond_sold * haircut * 100,
            "funding_shortfall_pct_nav": shortfall * 100,
        })
    return {
        "status": "ILLUSTRATIVE_PROXY_STRESS",
        "method": "cash sleeve assumed immediately available; bond sleeve monetised at scenario haircuts; excludes instrument settlement, market depth, capital controls and product-specific liquidity",
        "cash_weight_pct": cash_weight * 100,
        "bond_weight_pct": bond_weight * 100,
        "scenarios": scenarios,
    }

def corr(xs, ys):
    if len(xs) < 2:
        return None
    mx, my = statistics.mean(xs), statistics.mean(ys)
    vx = sum((x - mx) ** 2 for x in xs)
    vy = sum((y - my) ** 2 for y in ys)
    if vx <= 0 or vy <= 0:
        return None
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / math.sqrt(vx * vy)

def build_strategy(rows, weights, mode, one_way_cost=COST):
    names = list(weights)
    target = [weights[n] for n in names]
    current = target[:]
    returns, turnovers = [], []
    for i, row in enumerate(rows):
        rebalance = (mode == "annual" and i > 0 and row["date"][5:7] == "01")
        if mode == "threshold" and i > 0:
            total = sum(current)
            drifted = [x / total for x in current]
            rebalance = any(abs(x - y) > THRESHOLD for x, y in zip(drifted, target))
        turnover = 0.0
        if rebalance:
            turnover = sum(abs(x - y) for x, y in zip(current, target)) / 2
            current = target[:]
        # A fully funded initial portfolio incurs one-way deployment costs even before
        # any subsequent rebalance. Costs are applied to traded notional, not NAV.
        traded_notional = 1.0 if i == 0 else turnover
        gross = sum(w * row[n] for w, n in zip(current, names))
        net = (1 + gross) * (1 - one_way_cost * traded_notional) - 1
        returns.append(net)
        turnovers.append(turnover)
        post = [w * (1 + row[n]) for w, n in zip(current, names)]
        total = sum(post)
        current = [x / total for x in post]
    return returns, turnovers

def main():
    with MATRIX.open("r", encoding="utf-8-sig", newline="") as f:
        raw = list(csv.DictReader(f))
    rows = []
    for r in raw:
        item = {"date": r["date"]}
        for name, (field, _, _) in ASSETS.items():
            item[name] = number(r.get(field))
        if all(item[name] is not None for name in ASSETS):
            rows.append(item)
    if len(rows) < 120:
        raise SystemExit(f"Only {len(rows)} complete estimated months; need at least 120")
    dates = [r["date"] for r in rows]
    month_nums = [int(d[:4]) * 12 + int(d[5:7]) - 1 for d in dates]
    if len(set(dates)) != len(dates) or any(b != a + 1 for a, b in zip(month_nums, month_nums[1:])):
        raise SystemExit("Estimated risk sample must be unique, sorted and month-contiguous")
    weights = {k: v[1] for k, v in ASSETS.items()}
    if not math.isclose(sum(weights.values()), 1.0, abs_tol=1e-12):
        raise SystemExit("Estimated portfolio risk weights must sum to 100%")

    # Pearson correlations use the shared complete monthly sample.
    names = list(ASSETS)
    corr_rows = []
    for a in names:
        item = {"asset": a}
        for b in names:
            item[b] = corr([r[a] for r in rows], [r[b] for r in rows])
        corr_rows.append(item)
    with CORR.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["asset"] + names)
        w.writeheader()
        w.writerows(corr_rows)

    summary = {}
    nav_rows = []
    for mode in ("buy_hold", "annual", "threshold"):
        rets, turns = build_strategy(rows, weights, mode)
        item = stats(rets)
        item["average_annual_turnover"] = statistics.mean(turns) * 12
        item["one_way_transaction_cost"] = COST
        item["rebalancing"] = {
            "buy_hold": "no rebalance; sleeve weights drift with returns",
            "annual": "reset to target weights each January",
            "threshold": "reset when any sleeve drifts more than 5 percentage points",
        }[mode]
        summary[mode] = item
        _, _, _, _, nav = maxdd(rets)
        for i, ret in enumerate(rets):
            nav_rows.append({
                "date": rows[i]["date"], "strategy": mode,
                "monthly_return": ret, "nav": nav[i + 1],
            })
    with NAV.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["date", "strategy", "monthly_return", "nav"])
        w.writeheader()
        w.writerows(nav_rows)

    # Sensitivity is reported rather than implying the 10bp assumption is complete.
    cost_sensitivity = {}
    for bps in (0, 10, 25, 50):
        rate = bps / 10000
        by_strategy = {}
        for mode in ("buy_hold", "annual", "threshold"):
            rets, turns = build_strategy(rows, weights, mode, one_way_cost=rate)
            by_strategy[mode] = {
                **stats(rets),
                "average_annual_rebalance_turnover": statistics.mean(turns) * 12,
                "one_way_cost_bps": bps,
                "initial_deployment_cost_bps": bps,
            }
        cost_sensitivity[str(bps)] = by_strategy

    stress = []
    for label, shocks in SCENARIOS.items():
        ret = sum(weights[k] * shocks[k] for k in names)
        stress.append({
            "scenario": label, "portfolio_return": ret,
            "loss_cny_at_400w": -ret * 4_000_000,
            "assumptions": json.dumps(shocks, ensure_ascii=False),
        })
    foreign = weights["港股_2800加恒生估计"] + weights["美股_SP500_Shiller代理"]
    for fx_move in (-0.20, -0.10, 0.10, 0.20):
        ret = foreign * fx_move
        stress.append({
            "scenario": f"Foreign-currency basket moves {fx_move:+.0%} vs CNY (simplified)",
            "portfolio_return": ret, "loss_cny_at_400w": -ret * 4_000_000,
            "assumptions": f"Foreign-currency sleeve {foreign:.1%}; simplified shock assumes unchanged local asset prices.",
        })
    with STRESS_CSV.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["scenario", "portfolio_return", "loss_cny_at_400w", "assumptions"])
        w.writeheader()
        w.writerows(stress)

    audit = read_json(AUDIT)
    risk_contribution = build_risk_contribution(rows, weights)
    liquidity_stress = build_liquidity_stress(weights)

    payload = {
        "schema_version": "1.0",
        "status": "PROVISIONAL_PROXY_RESEARCH",
        "classification": "ESTIMATED_AND_ALTERNATE_SOURCE_NOT_OFFICIAL_COMPLETE_HISTORY",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "matrix_file": "data/investment-monthly-estimated.csv",
        "matrix_sha256": sha(MATRIX),
        "estimation_audit_sha256": sha(AUDIT),
        "sample": {
            "start": dates[0], "end": dates[-1], "months": len(rows), "segments": 1,
            "complete_case_rule": "All seven sleeves present; no missing-value fill in risk engine; upstream estimates are explicitly row-labelled.",
        },
        "target_weights": weights,
        "asset_fields": {k: v[0] for k, v in ASSETS.items()},
        "risk_contribution": risk_contribution,
        "liquidity_stress": liquidity_stress,
        "field_quality_counts": audit.get("field_quality_counts", {}),
        "strategies": {
            "buy_hold": summary["buy_hold"],
            "annual": summary["annual"],
            "threshold": summary["threshold"],
        },
        "foreign_currency_gross_weight": foreign,
        "correlation_file": "asset-correlation-matrix-estimated.csv",
        "nav_file": "portfolio-nav-monthly-estimated.csv",
        "stress_file": "portfolio-stress-scenarios-estimated.csv",
        "stress_scenarios": stress,
        "cost_assumptions": {
            "baseline_one_way_transaction_cost": COST,
            "initial_deployment_cost_applied": True,
            "sensitivity_bps": [0, 10, 25, 50],
            "sensitivity": cost_sensitivity,
            "description": "One-way traded-notional costs are applied to initial 100% deployment and subsequent rebalances. This remains a simplifying sensitivity model; fund management/custody fees, bid-ask spreads, slippage, tax, withholding, FX conversion and tracking differences are not fully included.",
            "product_level_components": {
                "management_fee_bps": "UNVERIFIED_PRODUCT_INPUT",
                "custody_fee_bps": "UNVERIFIED_PRODUCT_INPUT",
                "brokerage_commission_bps": "UNVERIFIED_ACCOUNT_AND_MARKET_INPUT",
                "bid_ask_spread_bps": "UNVERIFIED_PRODUCT_AND_LIQUIDITY_INPUT",
                "slippage_bps": "UNVERIFIED_EXECUTION_INPUT",
                "stamp_duty_and_transaction_tax": "UNVERIFIED_MARKET_AND_TAX_INPUT",
                "dividend_withholding_tax": "UNVERIFIED_ACCOUNT_AND_DOMICILE_INPUT",
                "fx_conversion_and_settlement_cost_bps": "UNVERIFIED_BROKER_INPUT",
                "tracking_difference_bps": "UNVERIFIED_PRODUCT_HISTORY"
            },
            "formal_investability": "BLOCKED; cost sensitivity does not establish product-level execution costs or source redistribution rights."
        },
        "formal_strategy_eligible": False,
        "cost_model_status": "PARTIAL_SENSITIVITY_ONLY",
        "limitations": [
            "This risk model uses the same 52/28/10/10 allocation and seven sleeves as the estimated FIRE model.",
            "A股红利 uses H00922 index backfill before publication; this is not the 510880 ETF's contemporaneous investable history.",
            "Early HK history uses HSI price grid plus dividend-yield carry model and price interpolation; later history uses 2800.HK ETF CNY proxy, not official HSI TRI.",
            "US S&P 500 tail includes Shiller-derived CNY return proxy, not licensed official SPTR.",
            "Cash gaps 2016-09 through 2017-03 use 511990 ETF adjusted returns; raw H11025 observations remain unchanged.",
            "ChinaBond candidate index mapping and redistribution rights remain unverified; gold uses RMB price return, not an investable gold fund total-return series.",
            "Bootstrap-based FIRE risk and historical metrics are model dependent; transaction costs, taxes, withholding, execution timing and full ETF tracking differences are incomplete.",
        ],
        "upstream_assumptions": audit.get("assumptions", {}),
        "upstream_limitations": audit.get("limitations", []),
    }
    DASHBOARD.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "status": payload["status"], "sample": payload["sample"],
        "weights_sum": sum(weights.values()), "strategies": summary,
        "foreign_currency_gross_weight": foreign,
        "matrix_sha256": payload["matrix_sha256"],
        "estimation_audit_sha256": payload["estimation_audit_sha256"],
    }, ensure_ascii=False, indent=2))

if __name__ == "__main__":
    main()
