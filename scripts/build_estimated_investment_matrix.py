#!/usr/bin/env python3
"""Build a separately audited estimated/proxy monthly investment matrix.

The canonical raw matrix is never modified. Missing observations are replaced only
where a documented alternate source or explicit model exists. Every field has a
quality flag, source and method. Values are percentage points, matching the raw
monthly matrix convention.
"""
from __future__ import annotations
import csv
import hashlib
import json
import math
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data/investment-monthly.csv"
OUT = ROOT / "data/investment-monthly-estimated.csv"
AUDIT = ROOT / "data/investment-estimation-audit.json"

CSI300_ALT = ROOT / "data/research/dividend-low-vol/monthly/csi300_total_return_month_end.csv"
DIVIDEND = ROOT / "data/research/dividend-low-vol/monthly/csi_dividend_total_return_month_end.csv"
FIVE_EQUITY = ROOT / "data/research/dividend-low-vol/monthly/five_equity_common_monthly_returns.csv"
HSI_PRICE = ROOT / "data/index-valuation/ndx-hsi-price-proxies-monthly.csv"
HSI_ROUNDUP = ROOT / "data/index-pit/hk/hsi-monthly-roundup-values.csv"

def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()

def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))

def number(value):
    try:
        x = float(value)
        return x if math.isfinite(x) else None
    except (TypeError, ValueError):
        return None

def truth(value):
    return str(value).strip().lower() in {"1", "true", "yes", "y"}

def month_num(month: str) -> int:
    y, m = map(int, month.split("-"))
    return y * 12 + m - 1

def month_shift(month: str, n: int) -> str:
    x = month_num(month) + n
    return f"{x // 12:04d}-{x % 12 + 1:02d}"

def level_returns(rows, level_field="level"):
    out = {}
    ordered = sorted(rows, key=lambda x: x["month"])
    prior = None
    for row in ordered:
        month = row["month"]
        level = number(row.get(level_field))
        complete_flag = row.get("is_complete_month", row.get("is_complete", "true"))
        if not truth(complete_flag) or level is None or level <= 0:
            prior = (month, level) if level and level > 0 else None
            continue
        if prior and month_num(month) == month_num(prior[0]) + 1 and prior[1] > 0:
            out[month] = level / prior[1] - 1
        prior = (month, level)
    return out

def main():
    required_files = [RAW, CSI300_ALT, DIVIDEND, FIVE_EQUITY, HSI_PRICE, HSI_ROUNDUP]
    missing = [str(p.relative_to(ROOT)) for p in required_files if not p.exists()]
    if missing:
        raise SystemExit("Missing required estimation inputs: " + ", ".join(missing))

    raw_rows = read_csv(RAW)
    raw_by_month = {r["date"]: r for r in raw_rows}
    if len(raw_by_month) != len(raw_rows):
        raise RuntimeError("Duplicate month in canonical raw monthly matrix")

    csi300_levels = read_csv(CSI300_ALT)
    csi300_alt_returns = level_returns(csi300_levels)
    dividend_rows = read_csv(DIVIDEND)
    dividend_returns = level_returns(dividend_rows)
    dividend_meta = {r["month"]: r for r in dividend_rows}

    shiller_rows = read_csv(FIVE_EQUITY)
    shiller_cny_returns = {
        r["month"]: number(r.get("level_cny_proxy_base1000"))
        for r in shiller_rows
        if number(r.get("level_cny_proxy_base1000")) is not None
    }

    # HSI monthly grid includes provider-observed points and explicitly labelled
    # log-linear interpolations. It is used only before the 2800.HK proxy exists
    # (plus 2008-01, whose ETF return cannot be calculated from its inception level).
    hsi_prices = {}
    hsi_price_meta = {}
    for r in read_csv(HSI_PRICE):
        if r.get("index") != "HSI" or r.get("period_status") != "completed_month":
            continue
        px = number(r.get("close"))
        if px is not None and px > 0:
            hsi_prices[r["date"]] = px
            hsi_price_meta[r["date"]] = r

    hsi_yields = []
    for r in read_csv(HSI_ROUNDUP):
        if r.get("asset") == "Hang Seng" and r.get("metric") == "DIVIDEND_YIELD":
            v = number(r.get("value"))
            if v is not None and v > 0:
                hsi_yields.append(v)
    if len(hsi_yields) < 12:
        raise RuntimeError(f"Insufficient official HSI dividend-yield observations: {len(hsi_yields)}")
    hsi_yields.sort()
    hsi_yield_low = hsi_yields[0]
    hsi_yield_high = hsi_yields[-1]
    hsi_yield_base = hsi_yields[len(hsi_yields) // 2]

    # Source availability checks for deterministic model routing.
    cash_fallback_months = []
    rows_out = []
    quality_counts = {}
    for month in sorted(raw_by_month):
        raw = raw_by_month[month]
        if month < "2006-02" or month > "2026-10":
            continue

        item = {"date": month}

        # CSI 300: preserve the established monthly observation when present;
        # fill the late source cutoff from a second official CSI H00300 archive.
        csi = number(raw.get("csi300_total_return_pct"))
        if csi is not None:
            item["csi300_total_return_pct"] = csi
            item["csi300_total_return_pct_quality"] = "OBSERVED_PRIMARY_SOURCE"
            item["csi300_total_return_pct_source"] = "canonical monthly matrix: CSI 300 total-return series"
            item["csi300_total_return_pct_method"] = "use observed monthly total-return change"
        else:
            csi = csi300_alt_returns.get(month)
            if csi is not None:
                item["csi300_total_return_pct"] = csi * 100
                item["csi300_total_return_pct_quality"] = "OBSERVED_ALTERNATE_OFFICIAL_INDEX"
                item["csi300_total_return_pct_source"] = "CSI H00300 monthly total-return level archive"
                item["csi300_total_return_pct_method"] = "adjacent complete month-end index levels; no interpolation"
            else:
                item["csi300_total_return_pct"] = None

        # Dividend equity: use CSI Dividend Total Return Index H00922 for the
        # long history. Pre-launch values are provider backfills, not live history.
        div = dividend_returns.get(month)
        dmeta = dividend_meta.get(month, {})
        if div is not None:
            prelaunch = truth(dmeta.get("backfilled_before_publication"))
            item["cn_dividend_total_return_cny_pct"] = div * 100
            item["cn_dividend_total_return_cny_pct_quality"] = (
                "BACKFILLED_PRE_PUBLICATION_OFFICIAL_INDEX" if prelaunch else "OFFICIAL_INDEX_OBSERVATION"
            )
            item["cn_dividend_total_return_cny_pct_source"] = "CSI H00922 Dividend Total Return Index monthly levels"
            item["cn_dividend_total_return_cny_pct_method"] = (
                "adjacent month-end total-return index levels; historical values backfilled before 2008-05-26"
                if prelaunch else "adjacent complete month-end total-return index levels"
            )
        else:
            item["cn_dividend_total_return_cny_pct"] = None

        # Hong Kong: 2800.HK adjusted total-return proxy when available; otherwise
        # estimate pre-inception return from HSI price movement plus a yield proxy.
        hk_etf = number(raw.get("hang_seng_etf_2800_total_return_cny_pct"))
        if hk_etf is not None:
            item["hang_seng_estimated_proxy_total_return_cny_pct"] = hk_etf
            item["hang_seng_estimated_proxy_total_return_cny_pct_quality"] = "INVESTABLE_ETF_PROXY"
            item["hang_seng_estimated_proxy_total_return_cny_pct_source"] = "2800.HK adjusted total-return ETF proxy in CNY"
            item["hang_seng_estimated_proxy_total_return_cny_pct_method"] = "use observed adjusted monthly ETF return converted to CNY"
        else:
            prev_month = month_shift(month, -1)
            px_now, px_prev = hsi_prices.get(month), hsi_prices.get(prev_month)
            usd_now, usd_prev = number(raw.get("usd_cny")), number(raw_by_month.get(prev_month, {}).get("usd_cny"))
            hkd_now, hkd_prev = number(raw.get("hkd_per_usd")), number(raw_by_month.get(prev_month, {}).get("hkd_per_usd"))
            if all(v is not None and v > 0 for v in (px_now, px_prev, usd_now, usd_prev, hkd_now, hkd_prev)):
                price_ratio = px_now / px_prev
                def hk_cny_return(annual_yield_pct):
                    local_return = price_ratio * (1 + annual_yield_pct / 100) ** (1 / 12) - 1
                    fx_ratio = (usd_now / hkd_now) / (usd_prev / hkd_prev)
                    return ((1 + local_return) * fx_ratio - 1) * 100
                item["hang_seng_estimated_proxy_total_return_cny_pct"] = hk_cny_return(hsi_yield_base)
                item["hang_seng_estimated_proxy_total_return_cny_pct_quality"] = "MODELLED_HSI_PRICE_PLUS_DIVIDEND_AND_FX"
                item["hang_seng_estimated_proxy_total_return_cny_pct_source"] = (
                    "Yahoo ^HSI monthly price grid plus Hang Seng Indexes Monthly Roundup dividend-yield observations"
                )
                pmeta = hsi_price_meta.get(month, {})
                qmeta = hsi_price_meta.get(prev_month, {})
                item["hang_seng_estimated_proxy_total_return_cny_pct_method"] = (
                    f"HSI price ratio × monthly yield carry ({hsi_yield_base:.4f}% annual) × HKD/CNY FX; "
                    f"price points {pmeta.get('source_observation_status', 'unknown')}/{qmeta.get('source_observation_status', 'unknown')}"
                )
                item["hang_seng_dividend_yield_base_pct"] = hsi_yield_base
                item["hang_seng_dividend_yield_low_pct"] = hsi_yield_low
                item["hang_seng_dividend_yield_high_pct"] = hsi_yield_high
                item["hang_seng_estimated_proxy_total_return_cny_low_pct"] = hk_cny_return(hsi_yield_low)
                item["hang_seng_estimated_proxy_total_return_cny_high_pct"] = hk_cny_return(hsi_yield_high)
            else:
                item["hang_seng_estimated_proxy_total_return_cny_pct"] = None

        # S&P 500: use the existing RMB total-return series while observed; extend
        # only the missing tail with the independent Shiller-derived CNY return.
        sp = number(raw.get("sp500_total_return_cny_pct"))
        if sp is not None:
            item["sp500_total_return_cny_pct"] = sp
            item["sp500_total_return_cny_pct_quality"] = "OBSERVED_THIRD_PARTY_INDEX_TR_PROXY"
            item["sp500_total_return_cny_pct_source"] = "existing monthly S&P 500 total-return series converted to CNY"
            item["sp500_total_return_cny_pct_method"] = "observed monthly USD total-return index and USD/CNY conversion"
        else:
            sp = shiller_cny_returns.get(month)
            if sp is not None:
                item["sp500_total_return_cny_pct"] = sp * 100
                item["sp500_total_return_cny_pct_quality"] = "SHILLER_DERIVED_CNY_TOTAL_RETURN_PROXY"
                item["sp500_total_return_cny_pct_source"] = "Robert Shiller/Yale monthly series via audited five-equity CNY proxy panel"
                item["sp500_total_return_cny_pct_method"] = "monthly Shiller-derived total return converted using same-calendar-month CNY FX"
            else:
                item["sp500_total_return_cny_pct"] = None

        # China bonds and gold are directly observed in the matrix. Cash falls
        # back to the adjusted-return 511990 cash ETF only during H11025 gaps.
        for field in ("china_bond_wealth_return_cny_pct", "gold_cny_return_pct", "china_cpi_mom_pct"):
            v = number(raw.get(field))
            item[field] = v
            if v is not None:
                item[field + "_quality"] = "OBSERVED_SOURCE"
                item[field + "_source"] = "canonical monthly matrix"
                item[field + "_method"] = "use observed monthly value"

        cash = number(raw.get("cny_cash_return_pct"))
        if cash is not None:
            item["cny_cash_total_return_estimated_pct"] = cash
            item["cny_cash_total_return_estimated_pct_quality"] = "OBSERVED_H11025_MONEY_MARKET_INDEX"
            item["cny_cash_total_return_estimated_pct_source"] = "CSI H11025 money-market fund total-return index"
            item["cny_cash_total_return_estimated_pct_method"] = "observed monthly H11025 total-return change"
        else:
            fallback = number(raw.get("cash_etf_511990_total_return_cny_pct"))
            if fallback is not None:
                item["cny_cash_total_return_estimated_pct"] = fallback
                item["cny_cash_total_return_estimated_pct_quality"] = "INVESTABLE_CASH_ETF_PROXY"
                item["cny_cash_total_return_estimated_pct_source"] = "511990 cash ETF adjusted monthly total-return proxy"
                item["cny_cash_total_return_estimated_pct_method"] = "use same-month adjusted ETF return; no interpolation"
                cash_fallback_months.append(month)
            else:
                item["cny_cash_total_return_estimated_pct"] = None

        # Keep only complete, calendar-contiguous input rows. All required
        # monthly returns and CPI are necessary for the seven-sleeve FIRE model.
        core = [
            "csi300_total_return_pct", "cn_dividend_total_return_cny_pct",
            "hang_seng_estimated_proxy_total_return_cny_pct", "sp500_total_return_cny_pct",
            "china_bond_wealth_return_cny_pct", "gold_cny_return_pct",
            "cny_cash_total_return_estimated_pct", "china_cpi_mom_pct"
        ]
        if any(number(item.get(k)) is None for k in core):
            continue
        rows_out.append(item)

    if not rows_out:
        raise RuntimeError("No complete estimated common monthly rows were produced")
    expected_months = [month_shift("2006-02", i) for i in range(month_num(rows_out[-1]["date"]) - month_num("2006-02") + 1)]
    actual_months = [r["date"] for r in rows_out]
    if actual_months != expected_months:
        gaps = sorted(set(expected_months) - set(actual_months))
        raise RuntimeError("Estimated monthly sample is not continuous; missing months: " + ", ".join(gaps))
    if actual_months[0] != "2006-02" or actual_months[-1] != "2026-10":
        raise RuntimeError(f"Unexpected model sample endpoints: {actual_months[0]}..{actual_months[-1]}")

    field_names = list(rows_out[0].keys())
    with OUT.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=field_names, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows_out)

    for field in [
        "csi300_total_return_pct", "cn_dividend_total_return_cny_pct",
        "hang_seng_estimated_proxy_total_return_cny_pct", "sp500_total_return_cny_pct",
        "china_bond_wealth_return_cny_pct", "gold_cny_return_pct",
        "cny_cash_total_return_estimated_pct", "china_cpi_mom_pct"
    ]:
        quality_counts[field] = dict(Counter(r.get(field + "_quality", "OBSERVED_SOURCE") for r in rows_out))

    source_paths = [p for p in required_files]
    audit = {
        "schema_version": "1.0.0",
        "dataset_version": "estimated-proxy-1.0",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "status": "PASS_WITH_MODELLED_PROXY",
        "classification": "ESTIMATED_AND_ALTERNATE_SOURCE_NOT_OFFICIAL_COMPLETE_HISTORY",
        "dataset_file": str(OUT.relative_to(ROOT)),
        "row_count": len(rows_out),
        "date_start": actual_months[0],
        "date_end": actual_months[-1],
        "frequency": "monthly",
        "value_unit": "percentage points for *_pct return fields",
        "raw_matrix_file": str(RAW.relative_to(ROOT)),
        "raw_matrix_sha256": sha256(RAW),
        "estimated_matrix_sha256": sha256(OUT),
        "input_sha256": {str(p.relative_to(ROOT)): sha256(p) for p in source_paths},
        "field_quality_counts": quality_counts,
        "cash_fallback_months": cash_fallback_months,
        "assumptions": {
            "sample": "2006-02 to 2026-10, all months consecutive; Jan-2006 lacks prior-month CPI/return base and Nov-2026 CPI is unavailable.",
            "csi300": "Canonical monthly series retained where present; late missing months are calculated from alternate CSI H00300 complete month-end total-return levels.",
            "dividend_equity": "CSI H00922 Dividend Total Return Index substitutes for short 510880 ETF history; pre-publication values before 2008-05-26 are provider backfills, not contemporaneous investable returns.",
            "hong_kong": f"2800.HK adjusted ETF CNY return used where available; earlier periods use HSI price grid plus annual dividend-yield carry. Yield anchor median={hsi_yield_base:.4f}%, low={hsi_yield_low:.4f}%, high={hsi_yield_high:.4f}% from {len(hsi_yields)} official Hang Seng Monthly Roundup observations. Historical HSI monthly prices include log-linear interpolations between sparse provider points.",
            "us_equity": "Existing monthly S&P 500 CNY total-return series retained; missing tail extended using independent Shiller-derived RMB total-return proxy. Neither is presented as a licensed official SPTR archive.",
            "cash": "CSI H11025 retained when observed; missing months are replaced with 511990 adjusted ETF returns. 2016-09 H11025 remains blank in the raw matrix; model layer uses ETF proxy instead.",
            "bond_gold_cpi": "ChinaBond wealth candidate, RMB gold price-return proxy, and China CPI changes are taken from observed canonical monthly fields; gold is price return, not a fund total-return series.",
            "no_silent_fill": "No forward fill, zero fill, interpolation of returns, or cross-gap concatenation. Only documented alternate sources and the HSI explicit dividend-yield model are used."
        },
        "limitations": [
            "This is a modelled/proxy investable research layer, not a full official-index portfolio.",
            "H00922 pre-launch history is backfilled and not a contemporaneously investable track record.",
            "HSI pre-2800 history depends on sparse/interpolated Yahoo HSI prices and a 2020-2026 dividend-yield distribution proxy; uncertainty is high.",
            "S&P history is third-party/Shiller-derived and not licensed official SPTR.",
            "Cash proxy replacement changes instrument during 2016-09 to 2017-03; 511990 fees/tracking differences apply.",
            "ChinaBond wealth source identity/redistribution and live fund investability are not fully independently verified.",
            "Portfolio costs, tax, withholding, ETF tracking differences and execution timing are not fully modelled."
        ]
    }
    AUDIT.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "status": audit["status"], "rows": audit["row_count"],
        "range": [audit["date_start"], audit["date_end"]],
        "cash_fallback_months": cash_fallback_months,
        "quality_counts": quality_counts,
        "matrix_sha256": audit["estimated_matrix_sha256"]
    }, ensure_ascii=False, indent=2))

if __name__ == "__main__":
    main()
