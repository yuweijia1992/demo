#!/usr/bin/env python3
"""Chronological walk-forward pilot for a lagged S&P 500 CAPE allocation rule.

This is a single-market S&P 500 / RMB cash research pilot. It is not a global
portfolio policy. Disconnected signal months are split into separate segments;
headline statistics use only the longest contiguous segment, so missing months
are never treated as zero-return or silently compounded across.
"""
from __future__ import annotations
import csv, json, math, statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MATRIX = ROOT / "data/investment-monthly.csv"
VALUATION = ROOT / "data/index-valuation/valuation-monthly-partial.csv"
OUT = ROOT / "data/research"
COST = 0.001  # 10bp one-way research sensitivity, not a product-level cost model.


def n(value):
    try:
        return float(value) / 100 if value is not None and str(value).strip() else None
    except (TypeError, ValueError):
        return None


def month_ordinal(month):
    year, mon = map(int, month.split("-"))
    return year * 12 + mon - 1


def stats(returns):
    if not returns:
        return {"months": 0, "annualized_return": None, "annualized_volatility": None,
                "max_drawdown": None, "terminal_wealth_multiple": None}
    wealth = peak = 1.0
    max_drawdown = 0.0
    nav = []
    for ret in returns:
        wealth *= 1 + ret
        peak = max(peak, wealth)
        max_drawdown = min(max_drawdown, wealth / peak - 1)
        nav.append(wealth)
    vol = statistics.stdev(returns) * math.sqrt(12) if len(returns) > 1 else 0.0
    annualized = wealth ** (12 / len(returns)) - 1 if wealth > 0 else -1.0
    return {
        "months": len(returns),
        "annualized_return": annualized,
        "annualized_volatility": vol,
        "max_drawdown": max_drawdown,
        "terminal_wealth_multiple": wealth,
        "worst_month": min(returns),
        "best_month": max(returns),
        "one_way_cost_bps": int(COST * 10000),
    }


def split_contiguous(rows):
    segments = []
    for row in rows:
        if not segments or month_ordinal(row["date"]) != month_ordinal(segments[-1][-1]["date"]) + 1:
            segments.append([])
        segments[-1].append(row)
    return segments


def run_segment(segment, segment_id):
    """Start each disconnected segment in cash and never carry positions across gaps."""
    returns = {"SP500_buy_hold": [], "Fixed_60_40": [], "CAPE_tilt_100_75_50": []}
    paths = []
    current_fixed = 0.0
    current_cape = 0.0
    for i, row in enumerate(segment):
        signal = row["lagged_cape_percentile"]
        target_cape = 1.0 if signal <= 0.20 else (0.75 if signal < 0.80 else 0.50)

        buy_hold_turnover = 1.0 if i == 0 else 0.0
        buy_hold = (1 + row["eq"]) * (1 - COST * buy_hold_turnover) - 1

        fixed_turnover = abs(0.60 - current_fixed)
        fixed_gross = 0.60 * row["eq"] + 0.40 * row["cash"]
        fixed = (1 + fixed_gross) * (1 - COST * fixed_turnover) - 1

        cape_turnover = abs(target_cape - current_cape)
        cape_gross = target_cape * row["eq"] + (1 - target_cape) * row["cash"]
        cape = (1 + cape_gross) * (1 - COST * cape_turnover) - 1

        returns["SP500_buy_hold"].append(buy_hold)
        returns["Fixed_60_40"].append(fixed)
        returns["CAPE_tilt_100_75_50"].append(cape)

        # Drifted equity weights before next month's rebalance.
        fixed_equity = 0.60 * (1 + row["eq"])
        fixed_cash = 0.40 * (1 + row["cash"])
        fixed_total = fixed_equity + fixed_cash
        current_fixed = fixed_equity / fixed_total if fixed_total > 0 else 0.60

        cape_equity = target_cape * (1 + row["eq"])
        cape_cash = (1 - target_cape) * (1 + row["cash"])
        cape_total = cape_equity + cape_cash
        current_cape = cape_equity / cape_total if cape_total > 0 else target_cape

        paths.extend([
            {"strategy": "SP500_buy_hold", "date": row["date"], "return": buy_hold,
             "equity_weight": 1.0, "lagged_cape_percentile": signal,
             "segment_id": segment_id},
            {"strategy": "Fixed_60_40", "date": row["date"], "return": fixed,
             "equity_weight": 0.60, "lagged_cape_percentile": signal,
             "segment_id": segment_id},
            {"strategy": "CAPE_tilt_100_75_50", "date": row["date"], "return": cape,
             "equity_weight": target_cape, "lagged_cape_percentile": signal,
             "segment_id": segment_id},
        ])
    return returns, paths


def window_rows(segment, start_year, end_year=None):
    result = []
    for row in segment:
        year = int(row["date"][:4])
        if year >= start_year and (end_year is None or year <= end_year):
            result.append(row)
    return result


def main():
    cape = {}
    with VALUATION.open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            if row.get("asset") == "S&P 500" and row.get("metric") == "CAPE":
                value = row.get("10Y_percentile", "")
                if value:
                    cape[row["date"]] = float(value) / 100

    market_rows = []
    with MATRIX.open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            equity = n(row.get("sp500_total_return_cny_pct"))
            cash = n(row.get("cny_cash_return_pct"))
            if equity is not None and cash is not None:
                market_rows.append({"date": row["date"], "eq": equity, "cash": cash})

    lookup = {row["date"]: row for row in market_rows}

    def previous_month(month):
        year, mon = map(int, month.split("-"))
        return f"{year - 1:04d}-12" if mon == 1 else f"{year:04d}-{mon - 1:02d}"

    eligible = []
    for row in market_rows:
        signal = cape.get(previous_month(row["date"]))
        if signal is not None:
            eligible.append({**row, "lagged_cape_percentile": signal})
    segments = split_contiguous(eligible)
    if not segments:
        raise SystemExit("No overlapping lagged CAPE, S&P total-return and RMB cash observations.")

    # The headline and OOS splits use one continuous historical interval only.
    # Shorter/disconnected segments are retained in the audit and CSV, not compounded.
    ordered_segments = sorted(segments, key=lambda x: (-len(x), x[0]["date"]))
    primary = ordered_segments[0]
    if len(primary) < 60:
        raise SystemExit(f"Longest contiguous CAPE segment too short: {len(primary)} months")

    all_paths = []
    segment_returns = {}
    for idx, segment in enumerate(segments, start=1):
        result, path = run_segment(segment, idx)
        segment_returns[idx] = result
        for item in path:
            item["is_primary_segment"] = idx == segments.index(primary) + 1
        all_paths.extend(path)

    primary_segment_id = segments.index(primary) + 1
    primary_returns = segment_returns[primary_segment_id]
    strategies = {name: stats(values) for name, values in primary_returns.items()}

    # Fixed chronological splits; thresholds are fixed ex ante and are not tuned here.
    split_definitions = {
        "train": lambda r: int(r["date"][:4]) <= 2019,
        "validation": lambda r: 2020 <= int(r["date"][:4]) <= 2022,
        "test": lambda r: int(r["date"][:4]) >= 2023,
    }
    oos = {}
    split_returns = {}
    for split_name, predicate in split_definitions.items():
        selected = [r for r in primary if predicate(r)]
        _, paths = run_segment(selected, f"{primary_segment_id}_{split_name}") if selected else ({}, [])
        del paths
        # Calculate all strategies independently inside each chronological window.
        if selected:
            split_result, _ = run_segment(selected, f"{primary_segment_id}_{split_name}")
        else:
            split_result = {name: [] for name in strategies}
        split_returns[split_name] = split_result
        oos[split_name] = {
            "start": selected[0]["date"] if selected else None,
            "end": selected[-1]["date"] if selected else None,
            "months": len(selected),
            "strategies": {name: stats(values) for name, values in split_result.items()},
        }

    test_months = oos["test"]["months"]
    oos_status = "PASS_MINIMUM_CHRONOLOGICAL_TEST_SAMPLE" if test_months >= 24 else "INSUFFICIENT_OUT_OF_SAMPLE_HISTORY"
    relative = {}
    test_stats = oos["test"]["strategies"]
    benchmark_ann = (test_stats.get("SP500_buy_hold") or {}).get("annualized_return")
    fixed_ann = (test_stats.get("Fixed_60_40") or {}).get("annualized_return")
    for name, values in test_stats.items():
        ann = values.get("annualized_return")
        relative[name] = {
            "annualized_return_spread_vs_sp500_buy_hold": ann - benchmark_ann if ann is not None and benchmark_ann is not None else None,
            "annualized_return_spread_vs_fixed_60_40": ann - fixed_ann if ann is not None and fixed_ann is not None else None,
        }

    primary_dates = [r["date"] for r in primary]
    result = {
        "status": "PILOT_ONLY_NOT_GLOBAL_POLICY",
        "signal": "S&P 500 CAPE 10Y percentile observed at t-1; one full month lag",
        "rules": {
            "SP500_buy_hold": "100% S&P 500 total return; 10bp initial deployment sensitivity",
            "Fixed_60_40": "60% S&P 500 / 40% RMB cash; monthly rebalance; 10bp one-way traded-notional cost",
            "CAPE_tilt_100_75_50": "100% equity if lagged CAPE percentile <=20; 75% if >20 and <80; 50% if >=80; monthly rebalance; 10bp one-way traded-notional cost",
        },
        "sample": {
            "start": primary_dates[0],
            "end": primary_dates[-1],
            "months": len(primary),
            "segments_used_for_headline": 1,
            "eligible_segments_total": len(segments),
            "eligible_months_all_segments": len(eligible),
            "primary_segment_id": primary_segment_id,
            "primary_segment_policy": "Longest contiguous run; disconnected months are not compounded together.",
        },
        "excluded_segments": [
            {"segment_id": i, "start": seg[0]["date"], "end": seg[-1]["date"],
             "months": len(seg), "reason": "Secondary disconnected segment excluded from headline/OOS statistics."}
            for i, seg in enumerate(segments, start=1) if i != primary_segment_id
        ],
        "strategies": strategies,
        "out_of_sample_evaluation": {
            "status": oos_status,
            "split_policy": "train through 2019; validation 2020-2022; test from 2023; chronological and fixed before evaluation",
            "thresholds_tuned_on_test": False,
            "windows": oos,
            "test_relative_performance": relative,
            "minimum_test_months": 24,
            "interpretation": "This is a chronological holdout within one US equity/cash market. A successful test-window size is not proof of predictive skill or global-portfolio suitability.",
        },
        "limitations": [
            "Single S&P 500 + RMB cash pilot only; not a global 52/28/10/10 portfolio.",
            "CAPE is a slow-moving valuation metric and may remain high for years; results are highly sample-dependent.",
            "Signal is deliberately lagged by one full month; no look-ahead from same-month returns.",
            "Disconnected signal segments are not compounded. Headline metrics use the longest contiguous segment; shorter segments are disclosed separately.",
            "OOS windows are chronological and fixed ex ante; the strategy is not optimised on the test sample.",
            "10bp transaction cost is a sensitivity assumption; taxes, bid-ask spread, ETF tracking difference, withholding tax and broker-specific FX conversion costs are not fully included.",
            "The underlying S&P 500 CNY return series retains upstream third-party/proxy limitations.",
        ],
    }
    (OUT / "cape_rule_calibration.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    with (OUT / "cape_rule_calibration_monthly.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["strategy", "date", "return", "equity_weight",
                                                "lagged_cape_percentile", "segment_id", "is_primary_segment"])
        writer.writeheader()
        for item in all_paths:
            writer.writerow(item)
    print(json.dumps({
        "status": result["status"],
        "sample": result["sample"],
        "oos_status": oos_status,
        "oos_test_months": test_months,
        "strategies": strategies,
        "excluded_segments": result["excluded_segments"],
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
