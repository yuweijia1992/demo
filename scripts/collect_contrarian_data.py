#!/usr/bin/env python3
"""Collect public VIX history and optional Tushare margin/ETF datasets.

Raw Tushare outputs are intentionally written to the runner workspace and are NOT
committed to the public repository. Confirm redistribution rights before publishing.
"""
from __future__ import annotations
import hashlib, json, os, sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import requests

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "contrarian"
OUT.mkdir(parents=True, exist_ok=True)
STATUS = OUT / "collection-status.json"
VIX_URL = "https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv"
FRED_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv?id=VIXCLS"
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
    from io import BytesIO
    return pd.read_csv(BytesIO(r.content))


def collect_vix() -> dict:
    errors = []
    for source, url in [("CBOE", VIX_URL), ("FRED_VIXCLS", FRED_URL)]:
        try:
            df = download_csv(url)
            cols = {str(c).strip().upper(): c for c in df.columns}
            date_col = cols.get("DATE")
            value_col = cols.get("CLOSE") or cols.get("VIXCLS")
            if not date_col or not value_col:
                raise ValueError(f"unexpected columns: {list(df.columns)}")
            out = pd.DataFrame({
                "date": pd.to_datetime(df[date_col], errors="coerce"),
                "vix_close": pd.to_numeric(df[value_col], errors="coerce")
            }).dropna().sort_values("date")
            out = out.drop_duplicates("date", keep="last")
            out["date"] = out["date"].dt.strftime("%Y-%m-%d")
            if len(out) < 5000:
                raise ValueError(f"unexpectedly short VIX history: {len(out)} rows")
            path = OUT / "vix_daily.csv"
            out.to_csv(path, index=False)
            return {"status":"DOWNLOADED", "source":source, "source_url":url,
                    "rows":int(len(out)), "start":out.date.iloc[0], "end":out.date.iloc[-1],
                    "sha256":sha256(path), "file":str(path.relative_to(ROOT))}
        except Exception as e:
            errors.append(f"{source}: {e}")
    return {"status":"FAILED", "errors":errors}


def collect_tushare() -> dict:
    token = os.getenv("TUSHARE_TOKEN")
    if not token:
        return {"status":"BLOCKED_NO_TOKEN", "note":"No TUSHARE_TOKEN in runner environment; no request attempted."}
    try:
        import tushare as ts
        pro = ts.pro_api(token)
    except Exception as e:
        return {"status":"FAILED_INIT", "error":str(e)}

    results = {}
    # Annual chunks keep the daily exchange aggregate under the API row cap.
    margin_parts = []
    for year in range(2010, int(END_DATE[:4]) + 1):
        start, end = f"{year}0101", f"{year}1231"
        try:
            d = pro.margin(start_date=start, end_date=end)
            if d is not None and not d.empty:
                margin_parts.append(d)
        except Exception as e:
            results.setdefault("margin_errors", []).append(f"{year}: {e}")
    if margin_parts:
        margin = pd.concat(margin_parts, ignore_index=True).drop_duplicates(["trade_date","exchange_id"])
        margin = margin.sort_values(["trade_date","exchange_id"])
        # Preserve provider observations and derive a clearly labelled SSE+SZSE aggregate.
        daily = margin[margin.exchange_id.isin(["SSE","SZSE"])].groupby("trade_date", as_index=False)[
            ["rzye","rzmre","rzche","rqye","rzrqye"]
        ].sum()
        daily["source"] = "Tushare margin; SSE+SZSE sum"
        daily.to_csv(OUT / "margin_exchange_daily.csv", index=False)
        results["margin"] = {"status":"DOWNLOADED","rows":int(len(daily)),
            "start":str(daily.trade_date.min()),"end":str(daily.trade_date.max()),
            "file":str((OUT / "margin_exchange_daily.csv").relative_to(ROOT)),
            "sha256":sha256(OUT / "margin_exchange_daily.csv"),
            "provider_rows":int(len(margin))}
    else:
        results["margin"] = {"status":"NO_ROWS_OR_PERMISSION_ERROR"}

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
        etf.to_csv(OUT / "etf_share_size_daily.csv", index=False)
        # Approximate primary-market net subscription value; not secondary turnover.
        etf["shares_delta_10k"] = etf.groupby("ts_code")["total_share"].diff()
        etf["nav_proxy"] = pd.to_numeric(etf.get("unit_nav"), errors="coerce") if "unit_nav" in etf else pd.NA
        results["etf"] = {"status":"DOWNLOADED","rows":int(len(etf)),
            "codes":sorted(etf.ts_code.unique().tolist()),
            "start":str(etf.trade_date.min()),"end":str(etf.trade_date.max()),
            "file":str((OUT / "etf_share_size_daily.csv").relative_to(ROOT)),
            "sha256":sha256(OUT / "etf_share_size_daily.csv"),
            "note":"Tushare etf_share_size fields may not include NAV in all versions; share changes are not yet converted to net flow."}
    else:
        results["etf"] = {"status":"NO_ROWS_OR_PERMISSION_ERROR","errors":etf_errors}

    return results


def main():
    status = {
        "schema_version":"1.0",
        "generated_at":datetime.now(timezone.utc).isoformat(),
        "data_classification":"source observations; raw vendor data not automatically published",
        "vix":collect_vix(),
        "tushare":collect_tushare()
    }
    STATUS.write_text(json.dumps(status, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(status, ensure_ascii=False, indent=2))
    # VIX is independently useful; Tushare permissions are allowed to be absent.
    if status["vix"]["status"] != "DOWNLOADED":
        sys.exit(1)

if __name__ == "__main__":
    main()
