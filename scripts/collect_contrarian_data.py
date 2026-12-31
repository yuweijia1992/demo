#!/usr/bin/env python3
# Refresh execution note: scheduled/manual runs should always be based on the current main head.
"""Collect VIX history and optional Tushare margin/ETF observations.

Raw source files stay in the ephemeral runner. Only non-reconstructable monthly
risk features are written to the public dashboard; verify applicable data rights
before any external redistribution.
"""
from __future__ import annotations
import hashlib, json, os, sys
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path

import pandas as pd
import requests

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "contrarian"
OUT.mkdir(parents=True, exist_ok=True)
STATUS = OUT / "collection-status.json"
SIGNALS = OUT / "vix-monthly-signals.json"
VIX_URL = "https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv"
ETF_BASKET = ["510300.SH", "510500.SH", "510050.SH", "159915.SZ", "512100.SH", "588000.SH"]
START_DATE = "20100101"
END_DATE = datetime.now(timezone.utc).strftime("%Y%m%d")


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def download_csv(url: str) -> pd.DataFrame:
    r = requests.get(url, timeout=60, headers={"User-Agent": "InvestmentLab research data audit"})
    r.raise_for_status()
    return pd.read_csv(BytesIO(r.content))


def collect_vix() -> dict:
    try:
        df = download_csv(VIX_URL)
        cols = {str(c).strip().upper(): c for c in df.columns}
        date_col, value_col = cols.get("DATE"), cols.get("CLOSE")
        if date_col is None or value_col is None:
            raise ValueError(f"unexpected columns: {list(df.columns)}")
        daily = pd.DataFrame({
            "date": pd.to_datetime(df[date_col], errors="coerce"),
            "close": pd.to_numeric(df[value_col], errors="coerce")
        }).dropna().sort_values("date").drop_duplicates("date", keep="last")
        if len(daily) < 5000:
            raise ValueError(f"history unexpectedly short: {len(daily)} rows")

        # Daily percentile ranks are calculated internally; only monthly features
        # are published, not raw VIX closes or daily observations.
        def last_rank(x):
            return float((x.iloc[:-1] <= x.iloc[-1]).mean() * 100) if len(x) > 1 else float("nan")

        daily["pct_1y"] = daily["close"].rolling(252, min_periods=200).apply(last_rank, raw=False)
        daily["pct_5y"] = daily["close"].rolling(1260, min_periods=1000).apply(last_rank, raw=False)
        daily["z_1y"] = (daily["close"] - daily["close"].rolling(252, min_periods=200).mean()) / daily["close"].rolling(252, min_periods=200).std()
        daily["month"] = daily["date"].dt.to_period("M").astype(str)
        current_month = pd.Timestamp.now(tz="UTC").tz_localize(None).to_period("M")
        completed = daily[daily["date"].dt.to_period("M") < current_month].copy()
        monthly = completed.groupby("month", as_index=False).tail(1).copy()
        if monthly.empty:
            raise ValueError("no completed calendar month available for monthly signal")

        def regime(row):
            p = row["pct_5y"] if pd.notna(row["pct_5y"]) else row["pct_1y"]
            if pd.isna(p):
                return "INSUFFICIENT_HISTORY"
            if p >= 90 or row["close"] >= 30:
                return "EXTREME_STRESS"
            if p >= 75 or row["close"] >= 25:
                return "ELEVATED_STRESS"
            if p <= 20:
                return "LOW_VOLATILITY"
            return "NORMAL"

        monthly["regime"] = monthly.apply(regime, axis=1)
        published = monthly[["month", "pct_1y", "pct_5y", "z_1y", "regime"]].copy()
        published = published.astype(object).where(pd.notna(published), None)
        records = published.to_dict(orient="records")
        payload = {
            "schema_version":"1.0",
            "source":"Cboe VIX historical daily close; transformed to monthly percentile/z-score regime features",
            "source_url":"https://www.cboe.com/tradable-products/vix/vix-historical-data/",
            "method":"Monthly last-trading-day features; rolling 252/1260 trading-day percentile ranks and 252-day z-score. Raw daily levels are not published.",
            "generated_at":datetime.now(timezone.utc).isoformat(),
            "rows":records
        }
        SIGNALS.write_text(json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
        return {"status":"DOWNLOADED_AND_TRANSFORMED","source":"Cboe","source_url":VIX_URL,
                "raw_rows_internal":int(len(daily)), "start":daily.date.min().strftime("%Y-%m-%d"),
                "end":daily.date.max().strftime("%Y-%m-%d"), "monthly_signal_rows":len(records),
                "signals_file":str(SIGNALS.relative_to(ROOT)), "signals_sha256":sha256(SIGNALS)}
    except Exception as e:
        return {"status":"FAILED","error":str(e)}


def collect_tushare() -> dict:
    token = os.getenv("TUSHARE_TOKEN")
    if not token:
        return {"status":"BLOCKED_NO_TOKEN","note":"Set repository Actions secret TUSHARE_TOKEN and ensure account permissions."}
    try:
        import tushare as ts
        pro = ts.pro_api(token)
    except Exception as e:
        return {"status":"FAILED_INIT","error":str(e)}

    results = {}
    margin_parts = []
    for year in range(2010, int(END_DATE[:4]) + 1):
        try:
            d = pro.margin(start_date=f"{year}0101", end_date=f"{year}1231")
            if d is not None and not d.empty:
                margin_parts.append(d)
        except Exception as e:
            results.setdefault("margin_errors", []).append(f"{year}: {e}")
    if margin_parts:
        margin = pd.concat(margin_parts, ignore_index=True).drop_duplicates(["trade_date","exchange_id"])
        margin = margin.sort_values(["trade_date","exchange_id"])
        fields = ["rzye","rzmre","rzche","rqye","rzrqye"]
        daily = margin[margin.exchange_id.isin(["SSE","SZSE"])].groupby("trade_date", as_index=False)[fields].sum()
        results["margin"] = {"status":"RETRIEVED_IN_RUNNER_ONLY","rows":int(len(daily)),
            "start":str(daily.trade_date.min()),"end":str(daily.trade_date.max()),
            "sha256_internal":hashlib.sha256(daily.to_csv(index=False).encode()).hexdigest(),
            "note":"Raw licensed/vendor observations are not committed to the public repository."}
    else:
        results["margin"] = {"status":"NO_ROWS_OR_PERMISSION_ERROR","errors":results.get("margin_errors",[])}

    etf_parts, etf_errors = [], []
    for code in ETF_BASKET:
        try:
            d = pro.etf_share_size(ts_code=code, start_date=START_DATE, end_date=END_DATE)
            if d is not None and not d.empty:
                etf_parts.append(d)
        except Exception as e:
            etf_errors.append(f"{code}: {e}")
    if etf_parts:
        etf = pd.concat(etf_parts, ignore_index=True).drop_duplicates(["trade_date","ts_code"])
        etf = etf.sort_values(["ts_code","trade_date"])
        results["etf"] = {"status":"RETRIEVED_IN_RUNNER_ONLY","rows":int(len(etf)),
            "codes":sorted(etf.ts_code.unique().tolist()),
            "start":str(etf.trade_date.min()),"end":str(etf.trade_date.max()),
            "sha256_internal":hashlib.sha256(etf.to_csv(index=False).encode()).hexdigest(),
            "note":"Share changes are not equivalent to net cash flows; raw vendor observations are not published."}
    else:
        results["etf"] = {"status":"NO_ROWS_OR_PERMISSION_ERROR","errors":etf_errors}
    return results


def main():
    vix = collect_vix()
    ts_data = collect_tushare()
    status = {
        "schema_version":"1.1",
        "generated_at":datetime.now(timezone.utc).isoformat(),
        "vix":vix,
        "margin":ts_data.get("margin", {"status":ts_data.get("status","NOT_RUN")}),
        "etf":ts_data.get("etf", {"status":ts_data.get("status","NOT_RUN")}),
        "tushare_errors":{k:v for k,v in ts_data.items() if k.endswith("_errors")},
        "publication_policy":"Only derived monthly VIX features are published. Raw VIX/Tushare observations remain in the ephemeral runner; confirm redistribution rights before publication."
    }
    STATUS.write_text(json.dumps(status, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(json.dumps(status, ensure_ascii=False, indent=2))
    if vix.get("status") != "DOWNLOADED_AND_TRANSFORMED":
        sys.exit(1)

if __name__ == "__main__":
    main()
