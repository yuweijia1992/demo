#!/usr/bin/env python3
"""Build asset-level real RMB return tests from the audited monthly matrix.

Portfolio-level returns are intentionally not calculated: regional equity and
bond sub-weights are not yet fully specified, and official HSI TRI history is
not present. ETF proxies remain separately labeled.
"""
from __future__ import annotations
import csv, json, math, hashlib, random, statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MATRIX = ROOT / "data/investment-monthly.csv"
MANIFEST = ROOT / "data/investment-monthly-manifest.json"
MONTHLY_OUT = ROOT / "data/investment-real-return-monthly.csv"
REPORT_OUT = ROOT / "data/investment-real-return-tests.json"

ASSETS = [
    ("csi300_total_return_pct", "CSI 300 total return", "index_total_return", "Third-party monthly copy of CSI 300 total-return index; source and methodology are documented in the monthly manifest."),
    ("sp500_total_return_cny_pct", "S&P 500 total return, CNY", "index_total_return_fx_converted", "S&P 500 total-return index converted to CNY; third-party historical collector, not an investable fund."),
    ("gold_cny_return_pct", "Gold price, CNY", "price_return", "Monthly-average gold spot-price return; price return only, not a coupon/dividend total-return asset."),
    ("hang_seng_etf_2800_total_return_cny_pct", "Tracker Fund 2800.HK, CNY", "etf_total_return_proxy", "Investable ETF proxy for Hong Kong equities; not official Hang Seng TRI."),
    ("china_bond_wealth_return_cny_pct", "ChinaBond Aggregate Wealth", "bond_total_wealth_index", "ChinaBond CBA00201 total-wealth index; source redistribution terms require separate confirmation."),
    ("cny_cash_return_pct", "CSI Money Market Index H11025", "cash_total_return_index", "Official CSIndex money-market total-return index; pre-publication history is backfilled."),
    ("china_treasury_etf_511010_total_return_cny_pct", "China Treasury ETF 511010", "etf_total_return_proxy", "Investable China government-bond ETF proxy; not the ChinaBond aggregate wealth index."),
    ("us_agg_etf_total_return_cny_pct", "US Aggregate Bond ETF AGG, CNY", "etf_total_return_proxy", "US aggregate bond ETF total-return proxy converted to CNY."),
    ("us_ief_7_10y_etf_total_return_cny_pct", "US Treasury 7-10y ETF IEF, CNY", "etf_total_return_proxy", "US Treasury 7-10y investable ETF proxy; not an official 7-10y Treasury index."),
    ("us_shy_1_3y_etf_total_return_cny_pct", "US Treasury 1-3y ETF SHY, CNY", "etf_total_return_proxy", "US Treasury 1-3y investable ETF proxy."),
    ("fxi_china_largecap_etf_total_return_cny_pct", "China Large-Cap ETF FXI, CNY", "etf_total_return_proxy", "Offshore China large-cap ETF proxy; not a Hang Seng TRI substitute."),
    ("efa_developed_markets_etf_total_return_cny_pct", "Developed Markets ETF EFA, CNY", "etf_total_return_proxy", "Developed-markets ex-US/Canada ETF proxy; country and issuer overlap must be reviewed."),
    ("eem_emerging_markets_etf_total_return_cny_pct", "Emerging Markets ETF EEM, CNY", "etf_total_return_proxy", "Emerging-markets ETF proxy; includes China and Taiwan exposures.")
]
HORIZONS = (36, 60, 120)
BLOCK_LENGTHS = (12, 24, 36)
BOOTSTRAP_PATHS = 3000

def number(value):
    try:
        x = float(value)
        return x if math.isfinite(x) else None
    except (TypeError, ValueError):
        return None

def month_number(month):
    y, m = map(int, month.split("-"))
    return y * 12 + m - 1

def percentile(values, p):
    if not values:
        return None
    ordered = sorted(values)
    pos = (len(ordered) - 1) * p
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return ordered[lo]
    return ordered[lo] * (hi - pos) + ordered[hi] * (pos - lo)

def compound(returns):
    value = 1.0
    for r in returns:
        value *= 1.0 + r
    return value

def annualized(returns):
    if not returns:
        return None
    gross = compound(returns)
    if gross <= 0:
        return -1.0
    return gross ** (12.0 / len(returns)) - 1.0

def max_drawdown(returns):
    wealth = peak = 1.0
    worst = 0.0
    for r in returns:
        wealth *= 1.0 + r
        peak = max(peak, wealth)
        if peak > 0:
            worst = min(worst, wealth / peak - 1.0)
    return worst

def contiguous_segments(items):
    segments, current = [], []
    prior = None
    for item in items:
        idx = month_number(item["month"])
        if prior is not None and idx != prior + 1:
            if current:
                segments.append(current)
            current = []
        current.append(item)
        prior = idx
    if current:
        segments.append(current)
    return segments

def rolling_horizon(returns, horizon):
    vals = []
    for end in range(horizon, len(returns) + 1):
        window = returns[end-horizon:end]
        total = compound(window) - 1.0
        ann = annualized(window)
        vals.append({"total_return": total, "annualized_return": ann})
    return vals

def block_bootstrap(returns, horizon, block_length, seed):
    if len(returns) < block_length:
        return None
    starts = list(range(0, len(returns) - block_length + 1))
    rng = random.Random(seed)
    annualized_results, total_results = [], []
    for _ in range(BOOTSTRAP_PATHS):
        path = []
        while len(path) < horizon:
            start = rng.choice(starts)
            take = min(block_length, horizon - len(path))
            path.extend(returns[start:start+take])
        gross = compound(path)
        total = gross - 1.0
        ann = gross ** (12.0 / horizon) - 1.0 if gross > 0 else -1.0
        total_results.append(total)
        annualized_results.append(ann)
    return {
        "paths": BOOTSTRAP_PATHS,
        "block_months": block_length,
        "annualized_return_median": statistics.median(annualized_results),
        "annualized_return_p05": percentile(annualized_results, 0.05),
        "annualized_return_p95": percentile(annualized_results, 0.95),
        "total_return_median": statistics.median(total_results),
        "probability_negative_total_return": sum(x < 0 for x in total_results) / len(total_results)
    }


def block_bootstrap_segments(segments, horizon, block_length, seed):
    """Bootstrap within one contiguous source segment per path; never bridge data gaps."""
    eligible = [seg for seg in segments if len(seg) >= horizon and len(seg) >= block_length]
    if not eligible:
        return None
    weights = [len(seg)-block_length+1 for seg in eligible]
    total_weight = sum(weights)
    rng = random.Random(seed)
    annualized_results, total_results = [], []
    for _ in range(BOOTSTRAP_PATHS):
        pick = rng.randrange(total_weight)
        chosen = eligible[-1]
        for seg, weight in zip(eligible, weights):
            if pick < weight:
                chosen = seg
                break
            pick -= weight
        path = []
        starts = len(chosen)-block_length+1
        while len(path) < horizon:
            start = rng.randrange(starts)
            take = min(block_length, horizon-len(path))
            path.extend(chosen[start:start+take])
        gross = compound(path)
        total = gross-1.0
        ann = gross**(12.0/horizon)-1.0 if gross>0 else -1.0
        total_results.append(total)
        annualized_results.append(ann)
    return {
        "paths":BOOTSTRAP_PATHS,"block_months":block_length,
        "segments_eligible":len(eligible),
        "annualized_return_median":statistics.median(annualized_results),
        "annualized_return_p05":percentile(annualized_results,0.05),
        "annualized_return_p95":percentile(annualized_results,0.95),
        "total_return_median":statistics.median(total_results),
        "probability_negative_total_return":sum(x<0 for x in total_results)/len(total_results)
    }

def sha256(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()

def main():
    if not MATRIX.exists() or not MANIFEST.exists():
        raise RuntimeError("Monthly matrix or manifest missing")
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    with MATRIX.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        rows = list(reader)
    if len(rows) != manifest.get("row_count"):
        raise RuntimeError("Monthly matrix row count does not match manifest; refusing to build stale real-return report")
    for field in ("china_cpi_index_2015_100","china_cpi_mom_pct","china_cpi_yoy_pct"):
        actual = sum(1 for row in rows if number(row.get(field)) is not None)
        expected = manifest.get("coverage",{}).get(field,{}).get("count")
        if actual != expected:
            raise RuntimeError(f"Monthly matrix/manifest coverage mismatch for {field}: csv={actual}, manifest={expected}")
    monthly_output, report_assets = [], []
    for field, name, kind, caveat in ASSETS:
        raw = []
        for row in rows:
            nominal = number(row.get(field))
            cpi = number(row.get("china_cpi_mom_pct"))
            if nominal is None or cpi is None:
                continue
            cpi_gross = 1.0 + cpi / 100.0
            if cpi_gross <= 0:
                continue
            real = (1.0 + nominal / 100.0) / cpi_gross - 1.0
            raw.append({
                "month": row["date"],
                "nominal_return_pct": nominal,
                "cpi_mom_pct": cpi,
                "real_return_pct": real * 100.0
            })
        segments = contiguous_segments(raw)
        if not segments:
            report_assets.append({
                "field": field, "name": name, "type": kind, "status": "NO_COMMON_CPI_SAMPLE",
                "caveat": caveat, "observations": 0
            })
            continue
        segment_returns = [[x["real_return_pct"] / 100.0 for x in seg] for seg in segments]
        for seg in segments:
            for item in seg:
                monthly_output.append({
                    "month": item["month"], "asset_field": field, "asset_name": name,
                    "series_type": kind, "nominal_return_cny_pct": f'{item["nominal_return_pct"]:.8f}',
                    "china_cpi_mom_pct": f'{item["cpi_mom_pct"]:.8f}',
                    "real_return_cny_pct": f'{item["real_return_pct"]:.8f}'
                })
        segment_details = []
        for seg, rets in zip(segments, segment_returns):
            segment_details.append({
                "coverage_start": seg[0]["month"], "coverage_end": seg[-1]["month"],
                "observations": len(seg),
                "total_real_return": compound(rets)-1.0,
                "annualized_real_return": annualized(rets),
                "max_drawdown": max_drawdown(rets),
                "annualized_volatility": statistics.stdev(rets)*math.sqrt(12) if len(rets)>1 else None
            })
        all_returns = [r for seg in segment_returns for r in seg]
        worst_segment_dd = min(x["max_drawdown"] for x in segment_details)
        asset = {
            "field": field, "name": name, "type": kind, "status": "PASS_ASSET_SAMPLE",
            "caveat": caveat, "observations": len(raw),
            "coverage_start": segments[0][0]["month"], "coverage_end": segments[-1][-1]["month"],
            "segments_found": len(segments), "segment_details": segment_details,
            "full_sample_total_real_return": compound(all_returns)-1.0 if len(segments)==1 else None,
            "full_sample_annualized_real_return": annualized(all_returns) if len(segments)==1 else None,
            "full_sample_max_drawdown": worst_segment_dd,
            "worst_segment_max_drawdown": worst_segment_dd,
            "full_sample_annualized_volatility": statistics.stdev(all_returns)*math.sqrt(12) if len(all_returns)>1 else None,
            "effective_nonoverlapping_120m_windows_floor": sum(len(seg)//120 for seg in segment_returns),
            "horizons": {}
        }
        for horizon in HORIZONS:
            rolling = []
            for rets in segment_returns:
                rolling.extend(rolling_horizon(rets, horizon))
            if not rolling:
                asset["horizons"][str(horizon)] = {"status": "INSUFFICIENT_SAMPLE", "windows": 0}
                continue
            totals = [x["total_return"] for x in rolling]
            anns = [x["annualized_return"] for x in rolling]
            boot = {}
            for block_length in BLOCK_LENGTHS:
                seed = 20261208 + horizon * 100 + block_length + sum(ord(c) for c in field)
                boot[str(block_length)] = block_bootstrap_segments(segment_returns, horizon, block_length, seed)
            asset["horizons"][str(horizon)] = {
                "status": "PASS",
                "windows": len(rolling),
                "overlapping_windows": True,
                "segments_contributing": sum(1 for rets in segment_returns if len(rets)>=horizon),
                "total_return_median": statistics.median(totals),
                "total_return_p05": percentile(totals, 0.05),
                "total_return_p95": percentile(totals, 0.95),
                "probability_negative_total_return": sum(x < 0 for x in totals) / len(totals),
                "annualized_return_median": statistics.median(anns),
                "annualized_return_p05": percentile(anns, 0.05),
                "annualized_return_p95": percentile(anns, 0.95),
                "block_bootstrap": boot
            }
        report_assets.append(asset)
    MONTHLY_OUT.parent.mkdir(parents=True, exist_ok=True)
    with MONTHLY_OUT.open("w", encoding="utf-8", newline="") as f:
        cols = ["month","asset_field","asset_name","series_type","nominal_return_cny_pct","china_cpi_mom_pct","real_return_cny_pct"]
        writer = csv.DictWriter(f, fieldnames=cols)
        writer.writeheader()
        writer.writerows(sorted(monthly_output, key=lambda x: (x["asset_field"], x["month"])))
    report = {
        "generated_at": manifest.get("generated_at"),
        "status": "PASS_ASSET_LEVEL_ONLY" if any(a.get("status") == "PASS_ASSET_SAMPLE" for a in report_assets) else "BLOCKED",
        "matrix_file": "data/investment-monthly.csv",
        "matrix_generated_at": manifest.get("generated_at"),
        "matrix_sha256": sha256(MATRIX),
        "manifest_sha256": sha256(MANIFEST),
        "cpi_coverage": manifest.get("coverage", {}).get("china_cpi_mom_pct", {}),
        "real_return_monthly_file": "data/investment-real-return-monthly.csv",
        "real_return_monthly_sha256": sha256(MONTHLY_OUT),
        "bootstrap_paths_per_case": BOOTSTRAP_PATHS,
        "block_lengths_months": list(BLOCK_LENGTHS),
        "horizons_months": list(HORIZONS),
        "assets": report_assets,
        "portfolio_level": {
            "status": "NOT_CALCULATED",
            "reason": "Official HSI TRI history is not present, regional equity and bond sub-weights are not finalized, and proxy assets must not be silently substituted into an official-index portfolio."
        },
        "methodology": [
            "Real CNY monthly return=(1+nominal CNY return)/(1+China CPI month-on-month inflation)-1.",
            "Only months with both a valid nominal return and CPI observation are included; no interpolation, forward-fill or missing-as-zero.",
            "All contiguous common-sample segments are retained; rolling windows are calculated inside segments only. Bootstrap paths select one eligible segment and never bridge a missing-data gap.",
            "36/60/120-month rolling windows overlap; their negative-return probabilities are descriptive and are not independent Bernoulli trials.",
            "Block bootstrap resamples contiguous monthly blocks of 12, 24 and 36 months with replacement; 3,000 paths per horizon/block-length case and fixed deterministic seeds.",
            "Gold is a spot-price return, not a dividend/coupon total return. ETF proxies include fund fee/tracking effects. Official index fields remain distinct from ETF proxies.",
            "No full portfolio result is calculated."
        ]
    }
    REPORT_OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "status": report["status"],
        "cpi_coverage": report["cpi_coverage"],
        "assets_with_sample": sum(a.get("status") == "PASS_ASSET_SAMPLE" for a in report_assets),
        "assets_total": len(report_assets),
        "output_sha256": report["real_return_monthly_sha256"]
    }, ensure_ascii=False, indent=2))

if __name__ == "__main__":
    main()
