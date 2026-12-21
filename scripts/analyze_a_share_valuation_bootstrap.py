#!/usr/bin/env python3
"""Issuer-cluster and calendar moving-block bootstrap for A-share valuation buckets.

The estimand is the return spread between the cheapest (0-20th percentile) and
most expensive (80-100th percentile) historical valuation buckets. The script
reports two separate dependence-aware intervals:
1) issuer-paired cluster bootstrap, resampling companies as clusters;
2) calendar moving-block bootstrap, resampling contiguous monthly cross-sections
   in blocks at least as long as the forward-return horizon.

These are exploratory uncertainty estimates, not causal strategy evidence.
"""
from __future__ import annotations

import csv
import json
import math
import random
from collections import defaultdict
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PANEL = ROOT / "data/valuation-return-study/a-share-valuation-forward-returns.csv"
AUDIT_IN = ROOT / "data/valuation-return-study/a-share-valuation-forward-returns-audit.json"
OUT = ROOT / "data/valuation-return-study/a-share-valuation-bootstrap-audit.json"
HORIZONS = (12, 36, 60)
BOOTSTRAP_REPS = 3000
SEED_BASE = 20261221

SPECS = (
    ("PE", "5Y", "pe_ttm", "pe_pct_5y"),
    ("PE", "10Y", "pe_ttm", "pe_pct_10y"),
    ("PB", "5Y", "pb", "pb_pct_5y"),
    ("PB", "10Y", "pb", "pb_pct_10y"),
)


def num(value):
    try:
        x = float(str(value).strip())
        return x if math.isfinite(x) else None
    except (TypeError, ValueError):
        return None


def month_index(month: str) -> int:
    y, m = int(month[:4]), int(month[5:7])
    return y * 12 + m - 1


def month_label(index: int) -> str:
    y, m0 = divmod(index, 12)
    return f"{y:04d}-{m0 + 1:02d}"


def bucket_for(percentile):
    p = num(percentile)
    if p is None or p < 0 or p > 100:
        return None
    if p <= 20:
        return "cheap"
    if p > 80:
        return "expensive"
    return None


def percentile(sorted_values, p):
    if not sorted_values:
        return None
    position = (len(sorted_values) - 1) * p
    lo = int(math.floor(position))
    hi = int(math.ceil(position))
    if lo == hi:
        return sorted_values[lo]
    weight = position - lo
    return sorted_values[lo] * (1 - weight) + sorted_values[hi] * weight


def interval_summary(draws):
    valid = sorted(x for x in draws if x is not None and math.isfinite(x))
    if not valid:
        return {
            "valid_replicates": 0,
            "ci_95_lower": None,
            "ci_95_upper": None,
            "bootstrap_probability_spread_positive": None,
        }
    return {
        "valid_replicates": len(valid),
        "ci_95_lower": percentile(valid, 0.025),
        "ci_95_upper": percentile(valid, 0.975),
        "bootstrap_probability_spread_positive": sum(x > 0 for x in valid) / len(valid),
    }


def mean(values):
    return sum(values) / len(values) if values else None


MIN_ISSUER_CLUSTERS_FOR_INTERVAL = 10
MIN_EFFECTIVE_CALENDAR_BLOCKS_FOR_INTERVAL = 5


def cluster_bootstrap(paired_issuer_differences, reps, seed):
    n = len(paired_issuer_differences)
    point = mean(paired_issuer_differences)
    if n < MIN_ISSUER_CLUSTERS_FOR_INTERVAL:
        return {
            "method": "issuer_paired_cluster_bootstrap",
            "inference_status": "INSUFFICIENT_ISSUER_CLUSTERS_FOR_95PCT_INTERVAL",
            "n_clusters": n,
            "point_estimate_equal_weighted_issuer_spread": point,
            **interval_summary([]),
        }
    rng = random.Random(seed)
    draws = []
    for _ in range(reps):
        sample = [paired_issuer_differences[rng.randrange(n)] for _ in range(n)]
        draws.append(mean(sample))
    return {
        "method": "issuer_paired_cluster_bootstrap",
        "inference_status": "INTERVAL_CALCULATED",
        "n_clusters": n,
        "point_estimate_equal_weighted_issuer_spread": point,
        **interval_summary(draws),
    }


def moving_block_bootstrap(monthly_spreads, block_length, reps, seed):
    n = len(monthly_spreads)
    valid_months = sum(x is not None for x in monthly_spreads)
    point = mean([x for x in monthly_spreads if x is not None])
    if n == 0 or valid_months < 2:
        return {"method": "calendar_moving_block_bootstrap",
                "inference_status": "INSUFFICIENT_VALID_MONTHS",
                "block_length_months": block_length,
                "calendar_months": n,
                "months_with_both_buckets": valid_months,
                "effective_nonoverlapping_blocks": 0,
                "point_estimate_mean_monthly_spread": point,
                **interval_summary([])}
    block = max(1, min(block_length, n))
    effective_blocks = valid_months / block
    if effective_blocks < MIN_EFFECTIVE_CALENDAR_BLOCKS_FOR_INTERVAL:
        return {
            "method": "calendar_moving_block_bootstrap",
            "inference_status": "INSUFFICIENT_EFFECTIVE_CALENDAR_BLOCKS_FOR_95PCT_INTERVAL",
            "block_length_months": block,
            "calendar_months": n,
            "months_with_both_buckets": valid_months,
            "effective_nonoverlapping_blocks": effective_blocks,
            "point_estimate_mean_monthly_spread": point,
            **interval_summary([]),
        }
    rng = random.Random(seed)
    draws = []
    max_start = max(0, n - block)
    for _ in range(reps):
        sampled = []
        while len(sampled) < n:
            start = rng.randint(0, max_start)
            sampled.extend(monthly_spreads[start:start + block])
        usable = [x for x in sampled[:n] if x is not None]
        if usable:
            draws.append(mean(usable))
    return {
        "method": "calendar_moving_block_bootstrap",
        "inference_status": "INTERVAL_CALCULATED",
        "block_length_months": block,
        "calendar_months": n,
        "months_with_both_buckets": valid_months,
        "effective_nonoverlapping_blocks": effective_blocks,
        "point_estimate_mean_monthly_spread": point,
        **interval_summary(draws),
    }


def analyze(rows, metric, lookback, multiple_field, percentile_field, horizon, seed):
    suffix = f"{horizon}m"
    ret_field = f"future_{suffix}_annualized_return"
    raw_return_field = f"future_{suffix}_cumulative_return"

    issuer_bucket_returns = defaultdict(lambda: defaultdict(list))
    month_issuer_bucket_returns = defaultdict(lambda: defaultdict(lambda: defaultdict(list)))
    cheap_rows = []
    expensive_rows = []

    for row in rows:
        multiple = num(row.get(multiple_field))
        pct_bucket = bucket_for(row.get(percentile_field))
        annualized = num(row.get(ret_field))
        cumulative = num(row.get(raw_return_field))
        valuation_date = row.get("valuation_observation_date", "")
        if multiple is None or multiple <= 0 or pct_bucket is None:
            continue
        if annualized is None or cumulative is None or len(valuation_date) < 7:
            continue
        issuer = (row.get("code") or "").split(".")[0]
        month = valuation_date[:7]
        issuer_bucket_returns[issuer][pct_bucket].append(annualized)
        month_issuer_bucket_returns[month][pct_bucket][issuer].append(annualized)
        if pct_bucket == "cheap":
            cheap_rows.append(row)
        else:
            expensive_rows.append(row)

    paired = []
    for issuer, groups in issuer_bucket_returns.items():
        cheap = mean(groups.get("cheap", []))
        expensive = mean(groups.get("expensive", []))
        if cheap is not None and expensive is not None:
            paired.append(cheap - expensive)

    month_spreads = {}
    for month, groups in month_issuer_bucket_returns.items():
        cheap_by_issuer = [mean(v) for v in groups.get("cheap", {}).values()]
        expensive_by_issuer = [mean(v) for v in groups.get("expensive", {}).values()]
        cheap_mean = mean(cheap_by_issuer)
        expensive_mean = mean(expensive_by_issuer)
        if cheap_mean is not None and expensive_mean is not None:
            month_spreads[month] = cheap_mean - expensive_mean

    if month_issuer_bucket_returns:
        all_months = sorted(month_issuer_bucket_returns)
        first, last = month_index(all_months[0]), month_index(all_months[-1])
        calendar_spreads = [
            month_spreads.get(month_label(i))
            for i in range(first, last + 1)
        ]
    else:
        calendar_spreads = []

    cheap_values = [num(r[ret_field]) for r in cheap_rows]
    expensive_values = [num(r[ret_field]) for r in expensive_rows]
    issuer_boot = cluster_bootstrap(paired, BOOTSTRAP_REPS, seed)
    time_boot = moving_block_bootstrap(calendar_spreads, horizon, BOOTSTRAP_REPS, seed + 1)

    return {
        "valuation_metric": metric,
        "percentile_lookback": lookback,
        "horizon_months": horizon,
        "cheap_bucket": "0-20",
        "expensive_bucket": "80-100",
        "n_cheap_observations": len(cheap_rows),
        "n_expensive_observations": len(expensive_rows),
        "n_cheap_issuers": len({(r.get("code") or "").split(".")[0] for r in cheap_rows}),
        "n_expensive_issuers": len({(r.get("code") or "").split(".")[0] for r in expensive_rows}),
        "pooled_observation_mean_annualized_return_spread": (
            mean(cheap_values) - mean(expensive_values)
            if cheap_values and expensive_values else None
        ),
        "paired_issuer_mean_annualized_return_spread": mean(paired),
        "paired_issuers": len(paired),
        "months_with_both_buckets": len(month_spreads),
        "issuer_cluster_bootstrap": issuer_boot,
        "calendar_block_bootstrap": time_boot,
    }


def main():
    if not PANEL.exists() or not AUDIT_IN.exists():
        raise SystemExit("Forward-return panel and audit must exist before bootstrap.")
    with PANEL.open("r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    source_audit = json.loads(AUDIT_IN.read_text(encoding="utf-8"))
    results = []
    for i, (metric, lookback, multiple_field, percentile_field) in enumerate(SPECS):
        for j, horizon in enumerate(HORIZONS):
            results.append(analyze(
                rows, metric, lookback, multiple_field, percentile_field,
                horizon, SEED_BASE + i * 100 + j * 2,
            ))

    payload = {
        "status": "EXPLORATORY_DEPENDENCE_AWARE_BOOTSTRAP",
        "generated_at_utc": __import__("datetime").datetime.utcnow().isoformat() + "Z",
        "input_panel_sha256": source_audit.get("output_sha256"),
        "input_panel_rows": len(rows),
        "bootstrap_replicates_per_method": BOOTSTRAP_REPS,
        "random_seed_base": SEED_BASE,
        "estimand": "Equal-weighted average annualized-return difference: cheapest 0-20 percentile minus most expensive 80-100 percentile.",
        "methods": {
            "issuer_cluster": "First compute each issuer's mean annualized return in each extreme bucket; retain issuers with both buckets; resample paired issuer differences with replacement.",
            "calendar_block": "For each calendar month, compute equal-weighted issuer-level cross-sectional returns in each extreme bucket; form a monthly spread; resample contiguous monthly blocks with block length equal to the forward horizon.",
        },
        "caveats": [
            "The two bootstrap intervals address different dependence dimensions and are reported separately; neither is a causal test.",
            "Longer horizons imply fewer effectively independent calendar blocks; interpret 36- and 60-month block intervals cautiously.",
            "The current curated 44-issuer universe has survivorship and selection bias; historical valuation vintage remains unverified.",
            "The input return series must pass HFQ price integrity checks; QFQ series with negative adjusted prices are not admissible.",
            "95% issuer-cluster intervals are suppressed when fewer than 10 paired issuers are available; calendar block intervals are suppressed when fewer than five effective valid blocks remain.",
            "The bootstrap share of positive resamples is not a conventional p-value and must not be presented as one.",
            "No multiple-testing adjustment across the 12 metric/lookback/horizon combinations is applied in this exploratory stage.",
        ],
        "results": results,
    }
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({
        "status": payload["status"],
        "input_panel_rows": len(rows),
        "results": results,
        "output_file": str(OUT.relative_to(ROOT)),
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
