#!/usr/bin/env python3
"""Derive a long-run Shiller-based US equity total-return proxy.

This is an index-level reconstruction from monthly average prices and the
source's annualized dividend series. It is NOT the official S&P 500 Total
Return index and must remain a separate long-history sample.
"""
from __future__ import annotations

import csv
import hashlib
import json
import math
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "data/index-pit/us/shiller-sp500-monthly.csv"
OUTPUT = ROOT / "data/index-pit/us/shiller-sp500-long-total-return.csv"
AUDIT = ROOT / "data/index-pit/us/shiller-sp500-long-total-return-audit.json"

def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()

def number(row: dict[str, str], key: str) -> float | None:
    raw = (row.get(key) or "").strip()
    if not raw:
        return None
    try:
        value = float(raw)
    except ValueError:
        return None
    return value if math.isfinite(value) else None

def main() -> None:
    if not SOURCE.exists():
        raise RuntimeError(f"Missing source file: {SOURCE}")
    source_hash = sha256(SOURCE)
    with SOURCE.open("r", encoding="utf-8-sig", newline="") as f:
        source_rows = list(csv.DictReader(f))
    if not source_rows:
        raise RuntimeError("Shiller source CSV is empty")

    dates = [r.get("Date", "")[:7] for r in source_rows]
    if dates != sorted(dates) or len(set(dates)) != len(dates):
        raise RuntimeError("Shiller monthly dates are unsorted or duplicated")
    expected = []
    y, m = map(int, dates[0].split("-"))
    for _ in dates:
        expected.append(f"{y:04d}-{m:02d}")
        m += 1
        if m == 13:
            y, m = y + 1, 1
    if dates != expected:
        raise RuntimeError("Shiller source has missing calendar months; no gap filling permitted")

    fields = [
        "month", "sp500_price_monthly_avg", "dividend_annualized",
        "earnings_annualized", "cpi_index", "cape_pe10",
        "nominal_total_return_pct", "real_total_return_pct",
        "nominal_total_return_index_base100", "real_total_return_index_base100",
    ]
    output_rows = []
    nominal_index = 100.0
    real_index = 100.0
    previous_price = previous_cpi = None
    valid_returns = 0
    index_chain_valid = True
    for i, row in enumerate(source_rows):
        month = dates[i]
        price = number(row, "SP500")
        dividend = number(row, "Dividend")
        earnings = number(row, "Earnings")
        cpi = number(row, "Consumer Price Index")
        cape = number(row, "PE10")
        if price is None or price <= 0 or cpi is None or cpi <= 0:
            raise RuntimeError(f"Invalid price/CPI at {month}")
        nominal_ret = real_ret = None
        if i > 0:
            if previous_price is None or previous_cpi is None:
                raise RuntimeError(f"Missing prior price/CPI at {month}")
            # Shiller Dividend is annualized. If it is not published for a
            # terminal/incomplete month, preserve the missing return; never
            # forward-fill dividends or silently treat them as zero.
            if dividend is not None:
                nominal_gross = (price + dividend / 12.0) / previous_price
                inflation_gross = cpi / previous_cpi
                if nominal_gross <= 0 or inflation_gross <= 0:
                    raise RuntimeError(f"Non-positive gross return/inflation at {month}")
                real_gross = nominal_gross / inflation_gross
                nominal_ret = (nominal_gross - 1.0) * 100.0
                real_ret = (real_gross - 1.0) * 100.0
                # Once a month is missing, a continuous cumulative index cannot
                # be claimed beyond that point. Monthly returns remain usable.
                if index_chain_valid:
                    nominal_index *= nominal_gross
                    real_index *= real_gross
                valid_returns += 1
            else:
                index_chain_valid = False
        output_rows.append({
            "month": month,
            "sp500_price_monthly_avg": f"{price:.8f}",
            "dividend_annualized": "" if dividend is None else f"{dividend:.8f}",
            "earnings_annualized": "" if earnings is None else f"{earnings:.8f}",
            "cpi_index": f"{cpi:.8f}",
            "cape_pe10": "" if cape is None else f"{cape:.8f}",
            "nominal_total_return_pct": "" if nominal_ret is None else f"{nominal_ret:.10f}",
            "real_total_return_pct": "" if real_ret is None else f"{real_ret:.10f}",
            "nominal_total_return_index_base100": f"{nominal_index:.10f}" if index_chain_valid else "",
            "real_total_return_index_base100": f"{real_index:.10f}" if index_chain_valid else "",
        })
        previous_price, previous_cpi = price, cpi

    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    with OUTPUT.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(output_rows)

    audit = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "status": "PASS_DERIVATION_QA",
        "source_file": str(SOURCE.relative_to(ROOT)),
        "source_sha256": source_hash,
        "output_file": str(OUTPUT.relative_to(ROOT)),
        "output_sha256": sha256(OUTPUT),
        "rows": len(output_rows),
        "valid_monthly_returns": valid_returns,
        "months_missing_dividend": sum(1 for r in source_rows if number(r, "Dividend") is None),
        "cumulative_index_valid_through": next((r["month"] for r in reversed(output_rows) if r["nominal_total_return_index_base100"] != ""), dates[0]),
        "coverage_start": dates[0],
        "coverage_end": dates[-1],
        "duplicate_months": 0,
        "missing_calendar_months": 0,
        "formula": {
            "nominal_monthly_gross_return": "(P_t + D_t/12) / P_(t-1)",
            "real_monthly_gross_return": "nominal_monthly_gross_return / (CPI_t/CPI_(t-1))",
            "index": "previous index level multiplied by monthly gross return; base 100 at first month",
        },
        "interpretation": "Shiller-based reconstructed long-run US equity total-return proxy; not the official S&P 500 Total Return index and not directly investable.",
        "limitations": [
            "Uses monthly average prices and an annualized dividend series; D/12 is an approximation to monthly cash dividends.",
            "No tax, transaction cost, withholding or fund fee adjustment.",
            "Months without an observed dividend retain blank returns; no dividend forward-fill or zero imputation is performed. Cumulative indices stop after the first such gap.",
            "Shiller source is a historical index-level compilation, not a constituent-level point-in-time database.",
            "Dividend/earnings public-release timestamps are unavailable; this file is for realized return measurement, not by itself a PIT predictor panel.",
            "Pre-1957 observations represent predecessor US market history, not the modern S&P 500.",
            "Real returns use the source CPI series as currently revised; historical vintage CPI is not reconstructed.",
        ],
    }
    AUDIT.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: audit[k] for k in ("status", "rows", "valid_monthly_returns", "coverage_start", "coverage_end", "output_sha256")}, indent=2))

if __name__ == "__main__":
    main()
