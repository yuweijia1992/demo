#!/usr/bin/env python3
"""Chronological holdout comparison for A-share valuation percentile signals.

This is a fixed-period descriptive validation, not model training. It compares
the cheapest 0-20% and most expensive 80-100% observations in three pre-declared
signal-date windows. Monthly observations overlap, so results include issuer
counts and an equal-weighted issuer-paired spread; no conventional p-values are
reported.
"""
from __future__ import annotations

import csv
import hashlib
import json
import math
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "data/valuation-return-study"
PANEL = BASE / "a-share-valuation-forward-returns.csv"
MAIN_AUDIT = BASE / "a-share-valuation-forward-returns-audit.json"
OUT_JSON = BASE / "a-share-valuation-chronological-splits.json"
OUT_CSV = BASE / "a-share-valuation-chronological-splits.csv"

SPLITS = (
    ("early_2006_2012", "2006-01", "2012-12"),
    ("middle_2013_2018", "2013-01", "2018-12"),
    ("recent_holdout_2019_2021", "2019-01", "2021-12"),
)
HORIZONS = (12, 36, 60)
SPECS = (
    ("PE", "5Y", "pe_ttm", "pe_pct_5y"),
    ("PE", "10Y", "pe_ttm", "pe_pct_10y"),
    ("PB", "5Y", "pb", "pb_pct_5y"),
    ("PB", "10Y", "pb", "pb_pct_10y"),
)


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def num(value):
    try:
        x = float(str(value).strip())
        return x if math.isfinite(x) else None
    except (TypeError, ValueError):
        return None


def bucket(pct):
    p = num(pct)
    if p is None or p < 0 or p > 100:
        return None
    if p <= 20:
        return "cheap_0_20"
    if p > 80:
        return "expensive_80_100"
    return None


def summarize(items, horizon):
    suffix = f"{horizon}m"
    annual = [num(r.get(f"future_{suffix}_annualized_return")) for r in items]
    cumulative = [num(r.get(f"future_{suffix}_cumulative_return")) for r in items]
    drawdowns = [num(r.get(f"future_{suffix}_max_drawdown")) for r in items]
    annual = [x for x in annual if x is not None]
    cumulative = [x for x in cumulative if x is not None]
    drawdowns = [x for x in drawdowns if x is not None]
    issuers = {str(r.get("code", "")).split(".")[0] for r in items}
    return {
        "n_observations": len(items),
        "n_unique_issuers": len(issuers),
        "mean_annualized_return": sum(annual) / len(annual) if annual else None,
        "median_annualized_return": median(annual) if annual else None,
        "mean_cumulative_return": sum(cumulative) / len(cumulative) if cumulative else None,
        "median_cumulative_return": median(cumulative) if cumulative else None,
        "negative_return_probability": sum(x < 0 for x in cumulative) / len(cumulative) if cumulative else None,
        "mean_max_drawdown": sum(drawdowns) / len(drawdowns) if drawdowns else None,
    }


def main():
    if not PANEL.is_file() or not MAIN_AUDIT.is_file():
        raise SystemExit("Forward return panel and its main audit are required.")
    with PANEL.open("r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    main_audit = json.loads(MAIN_AUDIT.read_text(encoding="utf-8"))

    output_rows = []
    for split_name, start_month, end_month in SPLITS:
        split_rows = [r for r in rows if start_month <= (r.get("valuation_observation_date", "")[:7]) <= end_month]
        for metric, lookback, multiple_field, pct_field in SPECS:
            for horizon in HORIZONS:
                eligible = []
                for row in split_rows:
                    multiple = num(row.get(multiple_field))
                    signal_bucket = bucket(row.get(pct_field))
                    annualized = num(row.get(f"future_{horizon}m_annualized_return"))
                    cumulative = num(row.get(f"future_{horizon}m_cumulative_return"))
                    if multiple is None or multiple <= 0 or signal_bucket is None:
                        continue
                    if annualized is None or cumulative is None:
                        continue
                    eligible.append((row, signal_bucket))

                cheap = [r for r, b in eligible if b == "cheap_0_20"]
                expensive = [r for r, b in eligible if b == "expensive_80_100"]
                cheap_stats = summarize(cheap, horizon)
                expensive_stats = summarize(expensive, horizon)

                issuer_cells = defaultdict(lambda: defaultdict(list))
                for row, b in eligible:
                    issuer = str(row.get("code", "")).split(".")[0]
                    value = num(row.get(f"future_{horizon}m_annualized_return"))
                    if value is not None:
                        issuer_cells[issuer][b].append(value)
                paired_spreads = []
                for issuer, groups in issuer_cells.items():
                    cheap_values = groups.get("cheap_0_20", [])
                    expensive_values = groups.get("expensive_80_100", [])
                    if cheap_values and expensive_values:
                        paired_spreads.append(
                            sum(cheap_values) / len(cheap_values)
                            - sum(expensive_values) / len(expensive_values)
                        )

                cheap_mean = cheap_stats["mean_annualized_return"]
                expensive_mean = expensive_stats["mean_annualized_return"]
                spread = cheap_mean - expensive_mean if cheap_mean is not None and expensive_mean is not None else None
                output_rows.append({
                    "split": split_name,
                    "signal_start_month": start_month,
                    "signal_end_month": end_month,
                    "valuation_metric": metric,
                    "percentile_lookback": lookback,
                    "horizon_months": horizon,
                    "cheap_bucket": "0-20",
                    "expensive_bucket": "80-100",
                    "cheap_n": cheap_stats["n_observations"],
                    "cheap_issuers": cheap_stats["n_unique_issuers"],
                    "cheap_mean_annualized_return": cheap_mean,
                    "cheap_median_annualized_return": cheap_stats["median_annualized_return"],
                    "cheap_negative_return_probability": cheap_stats["negative_return_probability"],
                    "cheap_mean_max_drawdown": cheap_stats["mean_max_drawdown"],
                    "expensive_n": expensive_stats["n_observations"],
                    "expensive_issuers": expensive_stats["n_unique_issuers"],
                    "expensive_mean_annualized_return": expensive_mean,
                    "expensive_median_annualized_return": expensive_stats["median_annualized_return"],
                    "expensive_negative_return_probability": expensive_stats["negative_return_probability"],
                    "expensive_mean_max_drawdown": expensive_stats["mean_max_drawdown"],
                    "pooled_mean_annualized_spread": spread,
                    "paired_issuer_count": len(paired_spreads),
                    "issuer_equal_weighted_mean_spread": (
                        sum(paired_spreads) / len(paired_spreads) if paired_spreads else None
                    ),
                    "inference_status": (
                        "DESCRIPTIVE_ONLY; MONTHLY OBSERVATIONS OVERLAP; NO P_VALUE"
                        if len(paired_spreads) >= 10 else
                        "LOW_PAIRED_ISSUER_COUNT; DESCRIPTIVE_ONLY; NO_P_VALUE"
                    ),
                })

    fieldnames = list(output_rows[0].keys()) if output_rows else []
    with OUT_CSV.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(output_rows)

    payload = {
        "status": "CHRONOLOGICAL_HOLDOUT_DESCRIPTIVE_VALIDATION",
        "generated_at_utc": datetime.utcnow().isoformat() + "Z",
        "input_panel_sha256": main_audit.get("output_sha256"),
        "input_panel_rows": len(rows),
        "signal_date_splits": [
            {"name": name, "start_month": start, "end_month": end}
            for name, start, end in SPLITS
        ],
        "horizons_months": list(HORIZONS),
        "metrics": [{"metric": m, "lookback": lb} for m, lb, _, _ in SPECS],
        "comparison": "Historical percentile 0-20% minus 80-100%, for signals formed only within each fixed chronological period.",
        "rows": len(output_rows),
        "output_csv": str(OUT_CSV.relative_to(ROOT)),
        "output_csv_sha256": sha(OUT_CSV),
        "caveats": [
            "Period boundaries are fixed and are not optimized against returns; this is not a fitted predictive model.",
            "The 2019-2021 recent holdout is only three signal years; results should not be generalized beyond this selected 44-issuer panel.",
            "12/36/60-month outcome windows overlap across monthly signal dates. Issuer-level paired means are shown, but no conventional p-values are reported.",
            "Signals after 2021 are not used so that all three forward horizons have time to mature by the 2026 data cutoff.",
            "Historical valuation vintage, full point-in-time all-A-share universe, official total-return index and delisting recoveries remain unresolved.",
        ],
        "results": output_rows,
    }
    OUT_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({
        "status": payload["status"],
        "input_panel_rows": len(rows),
        "output_rows": len(output_rows),
        "output_csv_sha256": payload["output_csv_sha256"],
        "json_file": str(OUT_JSON.relative_to(ROOT)),
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
