#!/usr/bin/env python3
"""Fetch public monthly S&P 500 valuation histories and the separate RMB-gold series.

S&P 500 trailing PE uses DQYDJ's monthly historical table. CAPE first uses the
public Robert Shiller CSV mirror (ODC-PDDL); Multpl is a fallback only. Source
and raw-file SHA256 remain attached to every row. Only complete months enter
the common matrix; CAPE and trailing PE are always separate metrics.
"""
from __future__ import annotations

import csv
import hashlib
import json
import math
import re
import time
from datetime import datetime, timezone
from html.parser import HTMLParser
from io import StringIO
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/index-valuation"
RAW = OUT / "raw"
RAW.mkdir(parents=True, exist_ok=True)

SHILLER_CSV = "https://raw.githubusercontent.com/datasets/s-and-p-500/main/data/data.csv"
MULTPL_CAPE = "https://www.multpl.com/shiller-pe/table/by-month"
DQYDJ_PE = "https://dqydj.com/sp-500-pe-ratio/"

class TableParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows, self.row, self.cell = [], None, None
    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.row = []
        elif tag in ("td", "th") and self.row is not None:
            self.cell = []
        elif tag == "br" and self.cell is not None:
            self.cell.append(" ")
    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append(data)
    def handle_endtag(self, tag):
        if tag in ("td", "th") and self.cell is not None:
            self.row.append(" ".join(" ".join(self.cell).split()))
            self.cell = None
        elif tag == "tr" and self.row is not None:
            if self.row:
                self.rows.append(self.row)
            self.row = None

def fetch(url: str) -> str:
    req = Request(url, headers={
        "User-Agent": "Mozilla/5.0 (compatible; InvestmentLabResearch/1.1)",
        "Accept": "text/csv,text/html,application/octet-stream,*/*",
    })
    with urlopen(req, timeout=35) as response:
        return response.read().decode("utf-8-sig", "replace")

def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()

def num(value):
    try:
        x = float(str(value).replace(",", "").replace("$", "").strip())
        return x if math.isfinite(x) and x > 0 else None
    except Exception:
        return None

def percentile(values, current):
    return (
        100 * (sum(x < current for x in values) + 0.5 * sum(x == current for x in values)) / len(values)
        if values else None
    )

def collect_shiller_cape(text: str):
    reader = csv.DictReader(StringIO(text))
    if not reader.fieldnames or not {"Date", "PE10"}.issubset(set(reader.fieldnames)):
        raise RuntimeError(f"Shiller CSV missing Date/PE10; columns={reader.fieldnames}")
    out = {}
    for row in reader:
        raw_date = str(row.get("Date", "")).strip()
        match = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", raw_date)
        if not match:
            continue
        year, month, day = map(int, match.groups())
        if day != 1:
            continue
        value = num(row.get("PE10"))
        if value:
            out[f"{year:04d}-{month:02d}"] = (raw_date, value)
    return out

def collect_multpl_cape(html: str):
    parser = TableParser()
    parser.feed(html)
    out = {}
    for row in parser.rows:
        if len(row) < 2:
            continue
        try:
            dt = datetime.strptime(row[0].strip(), "%b %d, %Y").date()
        except ValueError:
            continue
        if dt.day != 1:
            continue
        value = num(row[1])
        if value:
            out[dt.strftime("%Y-%m")] = (dt.isoformat(), value)
    return out

def collect_dqydj(html: str):
    parser = TableParser()
    parser.feed(html)
    out = {}
    for row in parser.rows:
        if len(row) < 3:
            continue
        match = re.fullmatch(r"(0[1-9]|1[0-2])-(18\d{2}|19\d{2}|20\d{2}|21\d{2})", row[0].strip())
        if not match:
            continue
        month = f"{match.group(2)}-{match.group(1)}"
        value = num(row[-1])
        if value:
            out[month] = (month + "-01", value)
    return out

def main():
    observations = []
    errors = {}
    source_counts = {}
    now = datetime.now()
    cutoff = f"{now.year - 1:04d}-12" if now.month == 1 else f"{now.year:04d}-{now.month - 1:02d}"

    # CAPE: prefer the Shiller source mirror; use Multpl only if the raw mirror fails.
    cape_data = None
    cape_source = None
    cape_raw_file = None
    cape_raw_hash = None
    cape_errors = []
    for url, parser, filename, label in [
        (SHILLER_CSV, collect_shiller_cape, "sp500_shiller_monthly.csv", "Robert Shiller monthly data via datasets/s-and-p-500"),
        (MULTPL_CAPE, collect_multpl_cape, "sp500_cape_multpl.html", "Multpl/Shiller CAPE table"),
    ]:
        try:
            text = fetch(url)
            data = parser(text)
            if len(data) < 120:
                raise RuntimeError(f"Only {len(data)} monthly observations parsed")
            cape_data, cape_source = data, {"url": url, "label": label}
            cape_raw_file = RAW / filename
            cape_raw_file.write_text(text, encoding="utf-8")
            cape_raw_hash = sha256_text(text)
            break
        except Exception as exc:
            cape_errors.append(f"{url}: {type(exc).__name__}: {exc}")
    if cape_data is not None:
        source_counts["sp500_cape"] = {
            "parsed_months": len(cape_data),
            "used_months": sum("2006-01" <= m <= cutoff for m in cape_data),
            "first_month": min(cape_data), "last_month": max(cape_data),
            "source_url": cape_source["url"], "source_name": cape_source["label"],
            "raw_file": str(cape_raw_file.relative_to(ROOT)),
            "raw_sha256": cape_raw_hash, "status": "OK",
        }
        for month, (observed_date, value) in sorted(cape_data.items()):
            if "2006-01" <= month <= cutoff:
                observations.append({
                    "date": month, "asset": "S&P 500", "metric": "CAPE",
                    "value": value, "observed_date": observed_date,
                    "source": cape_source["label"], "source_url": cape_source["url"],
                    "method": "Robert Shiller PE10/CAPE; monthly first-of-month observation",
                    "frequency": "monthly", "raw_file": str(cape_raw_file.relative_to(ROOT)),
                    "raw_file_sha256": cape_raw_hash,
                })
    else:
        errors["sp500_cape"] = " | ".join(cape_errors)[:1000]
        source_counts["sp500_cape"] = {"status": "ERROR", "errors": cape_errors}

    # Trailing PE: retain DQYDJ as a distinct monthly series and never mix with CAPE.
    try:
        html = fetch(DQYDJ_PE)
        data = collect_dqydj(html)
        if len(data) < 120:
            raise RuntimeError(f"Only {len(data)} monthly observations parsed; expected at least 120")
        raw_file = RAW / "sp500_pe_ttm_dqydj.html"
        raw_file.write_text(html, encoding="utf-8")
        raw_hash = sha256_text(html)
        source_counts["sp500_pe_ttm"] = {
            "parsed_months": len(data),
            "used_months": sum("2006-01" <= m <= cutoff for m in data),
            "first_month": min(data), "last_month": max(data),
            "source_url": DQYDJ_PE, "source_name": "DQYDJ S&P 500 trailing PE monthly table",
            "raw_file": str(raw_file.relative_to(ROOT)), "raw_sha256": raw_hash,
            "status": "OK",
        }
        for month, (observed_date, value) in sorted(data.items()):
            if "2006-01" <= month <= cutoff:
                observations.append({
                    "date": month, "asset": "S&P 500", "metric": "PE_TTM",
                    "value": value, "observed_date": observed_date,
                    "source": "DQYDJ", "source_url": DQYDJ_PE,
                    "method": "DQYDJ reported monthly trailing P/E; provider methodology retained as source-specific",
                    "frequency": "monthly", "raw_file": str(raw_file.relative_to(ROOT)),
                    "raw_file_sha256": raw_hash,
                })
    except Exception as exc:
        errors["sp500_pe_ttm"] = f"{type(exc).__name__}: {exc}"
        source_counts["sp500_pe_ttm"] = {"status": "ERROR", "error": str(exc)[:500]}
    time.sleep(0.5)

    # RMB gold spot-price series is ancillary; it is not a stock index PE/PB series.
    matrix = ROOT / "data/investment-monthly.csv"
    if matrix.exists():
        with matrix.open(encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f):
                value = num(row.get("gold_cny_per_oz_monthly_avg", ""))
                month = str(row.get("date", ""))[:7]
                if value and month and month <= cutoff:
                    observations.append({
                        "date": month, "asset": "Gold (CNY)", "metric": "CNY_per_troy_ounce",
                        "value": value, "observed_date": month + "-01",
                        "source": "World Bank Pink Sheet gold monthly average × monthly USD/CNY",
                        "source_url": "https://thedocs.worldbank.org/en/doc/74e8be41ceb20fa0da750cda2f6b9e4e-0050012026/world-bank-commodities-price-data-the-pink-sheet",
                        "method": "Gold USD/troy oz monthly average × USD/CNY monthly average",
                        "frequency": "monthly", "raw_file": "data/investment-monthly.csv",
                        "raw_file_sha256": "",
                    })

    # Preserve A-share / Hang Seng series written by the companion collector.
    # This script owns only S&P 500 PE/CAPE and ancillary RMB gold spot history.
    # Replace only groups that refreshed successfully; retain last-good history on source errors.
    owned_groups = {(row["asset"], row["metric"]) for row in observations}
    matrix_out = OUT / "valuation-monthly-partial.csv"
    prior_rows = []
    if matrix_out.exists():
        with matrix_out.open(encoding="utf-8-sig", newline="") as f:
            prior_rows = [
                row for row in csv.DictReader(f)
                if (row.get("asset", ""), row.get("metric", "")) not in owned_groups
            ]
    columns = [
        "date", "asset", "metric", "value", "observed_date", "source", "source_url",
        "source_field", "method", "frequency", "raw_file", "raw_file_sha256",
        "5Y_n", "5Y_percentile", "5Y_min", "5Y_max",
        "10Y_n", "10Y_percentile", "10Y_min", "10Y_max",
    ]
    # Preserve supplemental source-specific provenance columns already present
    # in the shared matrix (e.g. official HSI report_date/page/PDF SHA256).
    for extra in sorted({key for row in prior_rows for key in row if key not in columns}):
        columns.append(extra)
    observations.sort(key=lambda row: (row["asset"], row["metric"], row["date"]))
    merged = prior_rows + [
        {key: ("" if value is None else str(value)) for key, value in row.items()
         if key in columns}
        for row in observations
    ]
    merged.sort(key=lambda row: (row.get("asset", ""), row.get("metric", ""), row.get("date", "")))
    groups = {}
    for row in merged:
        groups.setdefault((row.get("asset", ""), row.get("metric", "")), []).append(row)
    for key, items in groups.items():
        items.sort(key=lambda row: row["date"])
        for i, item in enumerate(items):
            for years, window in (("5Y", 60), ("10Y", 120)):
                sample = [row["value"] for row in items[max(0, i - window + 1):i + 1]]
                item[f"{years}_n"] = len(sample)
                item[f"{years}_percentile"] = round(percentile(sample, item["value"]), 4) if len(sample) >= window else None
                item[f"{years}_min"] = min(sample) if len(sample) >= window else None
                item[f"{years}_max"] = max(sample) if len(sample) >= window else None

    with matrix_out.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=columns)
        writer.writeheader()
        writer.writerows(merged)

    latest = {}
    for (asset, metric), items in groups.items():
        item = items[-1]
        latest[f"{asset}|{metric}"] = {
            key: item.get(key) for key in (
                "date", "value", "5Y_n", "5Y_percentile", "5Y_min", "5Y_max",
                "10Y_n", "10Y_percentile", "10Y_min", "10Y_max",
                "source", "source_url", "raw_file_sha256",
            )
        }
    expected = [
        ("S&P 500", "PE_TTM"), ("S&P 500", "CAPE"),
        ("S&P 500", "PB"),
        ("CSI 300", "PE_TTM"), ("CSI 300", "PB"),
        ("SSE 50", "PE_TTM"), ("SSE 50", "PB"),
        ("CSI 500", "PE_TTM"), ("CSI 500", "PB"),
        ("CSI 1000", "PE_TTM"), ("CSI 1000", "PB"),
        ("Hang Seng", "PE_TTM"), ("Hang Seng", "PB"),
        ("NASDAQ 100", "PE_TTM"), ("NASDAQ 100", "PB"),
    ]
    audit = {
        "schema_version": "0.5",
        "status": "PARTIAL" if errors or any(key not in groups for key in expected) else "OK",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "completed_month_cutoff": cutoff,
        "coverage": {
            "assets_metrics": len(groups), "observations": len(observations),
            "start": min((row["date"] for row in observations), default=None),
            "end": max((row["date"] for row in observations), default=None),
        },
        "sources": source_counts,
        "latest": latest,
        "errors": errors,
        "missing_index_metrics": [f"{asset}|{metric}" for asset, metric in expected if (asset, metric) not in groups],
        "limitations": [
            "The matrix includes only observed public data series; no missing monthly values are interpolated or forward-filled.",
            "S&P 500 trailing PE and CAPE are separate metrics from different source series and must not be compared as identical definitions.",
            "CAPE prefers the public Robert Shiller CSV mirror (ODC-PDDL); Multpl is a fallback if the raw mirror is unavailable.",
            "S&P 500 PB lacks a verified continuous monthly raw source and remains missing.",
            "Nasdaq-100 complete monthly PE/PB history is unavailable in Siblis free tier; sparse snapshots are not promoted to monthly observations.",
            "HSI values, if fetched, are from Eniu's public index chart endpoint via AKShare; its redistribution/licensing terms need independent review.",
            "A-share PE/PB values come from Legulegu's explicitly selected rolling TTM PE and PB fields; each index/provider/metric is kept distinct.",
            "Only completed calendar months enter the matrix; incomplete current month is excluded.",
            "Gold is a spot-price history indicator, not a stock index PE/PB valuation metric.",
        ],
    }
    (OUT / "valuation-source-audit.json").write_text(
        json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps({
        "coverage": audit["coverage"], "sources": source_counts,
        "latest": latest, "errors": errors,
        "missing_index_metrics": audit["missing_index_metrics"],
    }, ensure_ascii=False, indent=2))

if __name__ == "__main__":
    main()
