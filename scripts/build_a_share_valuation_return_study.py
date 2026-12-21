#!/usr/bin/env python3
"""Link historical A-share valuation observations, announcement-date-aware fundamentals,
and subsequent adjusted-price outcomes for the curated 49-issuer research universe.

Important: historical valuation vendor vintage is not yet independently verified.
Adjusted (hfq) prices are a wealth-growth proxy, not an official index TRI.
This study is exploratory and is not an admissible causal trading backtest until
all admission gates in the audit pass.
"""
from __future__ import annotations
import csv, hashlib, json, math, os, time
from collections import defaultdict
from statistics import median
from datetime import date, datetime
from pathlib import Path
import pandas as pd
import requests
import akshare as ak

# Bound all provider calls so one stalled quote server cannot hang the monthly job.
_original_session_request = requests.sessions.Session.request
def _request_with_timeout(self, method, url, **kwargs):
    kwargs.setdefault("timeout", 15)
    return _original_session_request(self, method, url, **kwargs)
requests.sessions.Session.request = _request_with_timeout

ROOT = Path(__file__).resolve().parents[1]
UNIVERSE = ROOT / "data/valuation-history/universe.json"
VALUATION = ROOT / "data/valuation-history/generated/valuation-monthly.csv"
FINANCIAL = ROOT / "data/financial-standardized/company-financials-2021-2025.json"
REPORTS = ROOT / "data/valuation-model/issuer-report-index-49.json"
RAW = ROOT / "data/valuation-return-study/raw"
OUT = ROOT / "data/valuation-return-study"
PRICE_DIR = RAW / "hfq"
HORIZONS = (12, 36, 60)
PUBLIC_FINANCIAL_EXPORT = os.getenv("PUBLIC_DATA_REPUBLISH_LICENSE_APPROVED", "").strip().upper() == "YES"
METRICS = {
    "revenue": ("income", "revenue"),
    "net_profit_parent": ("income", "netProfitParent"),
    "basic_eps": ("income", "basicEps"),
    "total_assets": ("balance", "totalAssets"),
    "parent_equity": ("balance", "parentEquity"),
    "operating_cash_flow": ("cashflow", "operatingCashFlow"),
    "capex": ("cashflow", "capex"),
}

def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()

def iso(v):
    if v in (None, "", "null"): return None
    try: return date.fromisoformat(str(v)[:10]).isoformat()
    except Exception: return None

def num(v):
    try:
        x = float(str(v).replace(",", "").strip())
        return x if math.isfinite(x) else None
    except Exception: return None

def canonical(code):
    s = str(code or "").strip().upper()
    return s.split(".")[0]

def code_to_symbol(code):
    return canonical(code)

def load_financial_pit():
    if not FINANCIAL.exists(): return {}, {"status": "MISSING"}
    payload = json.loads(FINANCIAL.read_text(encoding="utf-8"))
    reports = {}
    if REPORTS.exists():
        rp = json.loads(REPORTS.read_text(encoding="utf-8"))
        reports = {canonical(r.get("code")): r for r in rp.get("records", []) if r.get("code")}
    out = defaultdict(lambda: defaultdict(list))
    audit = {"companies": len(payload.get("companies", [])), "metric_observations": 0,
             "missing_announcement_dates": 0, "official_report_dates": 0}
    for co in payload.get("companies", []):
        code = canonical(co.get("primaryListingCode") or co.get("code", "").split("/")[0])
        issuer = co.get("issuerName") or co.get("name") or ""
        rep = reports.get(code, {})
        for annual in co.get("annual", []):
            year = str(annual.get("year") or "")
            for metric, (section, field) in METRICS.items():
                sec = annual.get(section) or {}
                rec = ((sec.get("fields") or {}).get(field) or {})
                value = num(rec.get("value"))
                if value is None: continue
                known = iso(sec.get("announcementDate"))
                official = (rep.get("annualReports") or {}).get(year)
                if official and iso(official.get("announcementDate")):
                    known = iso(official.get("announcementDate"))
                    audit["official_report_dates"] += 1
                if not known:
                    audit["missing_announcement_dates"] += 1
                    continue
                out[code][metric].append({
                    "value": value, "available_at": known,
                    "report_period": iso(sec.get("reportDate")),
                    "fiscal_year": year, "issuer": issuer,
                    "provider": sec.get("provider"), "source_url": sec.get("sourceUrl"),
                    "source_verification": rec.get("sourceVerification", "pending"),
                    "announcement_date_source": "official_issuer_report_index" if official and iso(official.get("announcementDate")) == known else "provider_announcement_field"
                })
                audit["metric_observations"] += 1
    for code in out:
        for metric in out[code]:
            out[code][metric].sort(key=lambda x: (x["available_at"], x["report_period"] or ""))
    audit["status"] = "PARTIAL" if audit["missing_announcement_dates"] else "OK"
    return out, audit

def _normalize_price_frame(df):
    if df is None or df.empty:
        raise RuntimeError("empty price history")
    aliases = {
        "日期":"date", "date":"date", "trade_date":"date",
        "收盘":"close", "close":"close", "收盘价":"close",
    }
    df = df.rename(columns={k:v for k,v in aliases.items() if k in df.columns})
    if "date" not in df.columns or "close" not in df.columns:
        raise RuntimeError(f"unexpected price columns: {list(df.columns)}")
    df = df[["date", "close"]].copy()
    df["date"] = pd.to_datetime(df["date"], errors="coerce").dt.strftime("%Y-%m-%d")
    df["close"] = pd.to_numeric(df["close"], errors="coerce")
    df = df.dropna(subset=["date", "close"]).sort_values("date").drop_duplicates("date")
    if len(df) < 30:
        raise RuntimeError(f"too few price rows: {len(df)}")
    nonpositive = int((df["close"] <= 0).sum())
    if nonpositive:
        raise RuntimeError(f"HFQ series contains {nonpositive} non-positive close values")
    return df

def fetch_prices(securities, start_date, end_date):
    PRICE_DIR.mkdir(parents=True, exist_ok=True)
    manifests, failures = [], []
    for i, sec in enumerate(securities, 1):
        code = sec["securityCode"]
        if sec.get("market") != "CN":
            continue
        symbol = code_to_symbol(code)
        path = PRICE_DIR / f"{symbol}.csv"
        df = None
        source = None
        # Reuse an audited HFQ cache if it already reaches the requested end date.
        if path.exists():
            try:
                cached = _normalize_price_frame(pd.read_csv(path, dtype={"date":str}))
                if cached["date"].iloc[-1] >= (datetime.strptime(end_date,"%Y%m%d").date().isoformat()):
                    df, source = cached, "cached prior audited HFQ series"
            except Exception:
                df = None
        errors = []
        if df is None:
            # Primary: Eastmoney. Fallback: Tencent daily history. Keep provider in manifest.
            providers = [
                ("Tencent via AKShare stock_zh_a_hist_tx (hfq)",
                 lambda: ak.stock_zh_a_hist_tx(symbol=("sh" if symbol.startswith(("6","9")) else "sz")+symbol,
                                               start_date=start_date, end_date=end_date,
                                               adjust="hfq")),
                ("Eastmoney via AKShare stock_zh_a_hist_em (hfq fallback)",
                 lambda: ak.stock_zh_a_hist_em(symbol=symbol, period="daily",
                                              start_date=start_date, end_date=end_date,
                                              adjust="hfq")),
            ]
            for label, getter in providers:
                try:
                    df = _normalize_price_frame(getter())
                    source = label
                    break
                except Exception as exc:
                    errors.append(label + ": " + repr(exc)[:350])
                    df = None
                    # Do not hammer the same provider after a rate-limit response.
                    if "RateLimit" in repr(exc) or "断开了连接" in repr(exc):
                        continue
            if df is None:
                failures.append({"code":code,"error":" | ".join(errors)[:1000]})
                continue
            df.to_csv(path, index=False, encoding="utf-8-sig")
        dates = pd.to_datetime(df["date"], errors="coerce")
        interval_days = dates.diff().dt.days
        interval_returns = df["close"].pct_change()
        valid_interval = interval_returns.notna() & interval_days.notna()
        short_gap_returns = interval_returns[valid_interval & (interval_days <= 4)]
        if valid_interval.any():
            max_interval_index = interval_returns[valid_interval].abs().idxmax()
            max_interval_return = float(abs(interval_returns.loc[max_interval_index]))
            max_interval_days = int(interval_days.loc[max_interval_index])
        else:
            max_interval_return, max_interval_days = None, None
        manifests.append({"code":code,"rows":len(df),"first_date":df.date.iloc[0],
                          "last_date":df.date.iloc[-1],"file":str(path.relative_to(ROOT)),
                          "min_close":float(df["close"].min()),"max_close":float(df["close"].max()),
                          "max_abs_return_between_observations":max_interval_return,
                          "calendar_days_for_max_abs_return":max_interval_days,
                          "max_abs_return_gap_le_4_calendar_days":float(short_gap_returns.abs().max()) if len(short_gap_returns) else None,
                          "return_gt_30pct_gap_le_4_calendar_days_count":int((short_gap_returns.abs()>0.30).sum()),
                          "sha256":sha(path),"source":source})
        # Conservative pacing to reduce the chance of upstream throttling.
        if i % 2 == 0: time.sleep(2)
    return manifests, failures

def read_prices(manifests):
    out = {}
    for item in manifests:
        df = pd.read_csv(ROOT/item["file"], dtype={"date":str})
        df["date"] = pd.to_datetime(df["date"]).dt.date
        df["close"] = pd.to_numeric(df["close"], errors="coerce")
        out[canonical(item["code"])] = [(d, float(p)) for d,p in zip(df["date"],df["close"]) if pd.notna(p) and p>0]
    return out

def find_price(series, target, max_lag_days=7):
    for d,p in series:
        if d >= target:
            if (d-target).days <= max_lag_days: return d,p
            return None
    return None

def max_drawdown(window):
    peak = -float("inf"); worst = 0.0
    for _,p in window:
        peak = max(peak,p)
        if peak > 0: worst = min(worst,p/peak-1)
    return worst

def build_outcomes(valuation_rows, prices, financials):
    rows=[]; no_price_start=0
    for val in valuation_rows:
        code=canonical(val.get("code"))
        if code not in prices: continue
        try: observed=date.fromisoformat(val["date"][:10])
        except Exception: continue
        series=prices[code]
        start=find_price(series, observed, max_lag_days=3)
        if not start:
            no_price_start+=1
            continue
        start_day,start_px=start
        row={
            "code":val.get("code"),"issuerName":val.get("issuerName"),
            "valuation_observation_date":observed.isoformat(),
            "price_entry_date":start_day.isoformat(),"adjusted_close_entry":start_px,
            "pe_ttm":val.get("peTtm"),"pb":val.get("pb"),"ps_ttm":val.get("psTtm"),
            "pe_pct_5y":val.get("peTtmPct5Y"),"pe_pct_10y":val.get("peTtmPct10Y"),
            "pb_pct_5y":val.get("pbPct5Y"),"pb_pct_10y":val.get("pbPct10Y"),
            "valuation_source":val.get("source"),"valuation_source_url":val.get("sourceUrl"),
            "valuation_vintage_status":"NOT_VERIFIED_HISTORICAL_VENDOR_VINTAGE",
            "price_source":"per-security HFQ provider recorded in price manifest",
            "return_type":"hfq_wealth_growth_proxy_not_official_total_return_index",
            "pit_announcement_date_policy":"strictly_before_observation_date; same-day disclosure excluded when publication time is unavailable"
        }
        for metric in METRICS:
            # Announcement timestamps are not consistently available. If the
            # filing date equals the valuation observation date, conservatively
            # exclude it rather than assume it was public before that day's close.
            eligible=[x for x in financials.get(code,{}).get(metric,[]) if x["available_at"]<observed.isoformat()]
            item=eligible[-1] if eligible else None
            row[metric+"_pit_value"]=item["value"] if item and PUBLIC_FINANCIAL_EXPORT else ""
            row[metric+"_report_period"]=item["report_period"] if item else ""
            row[metric+"_available_at"]=item["available_at"] if item else ""
            row[metric+"_announcement_date_source"]=item["announcement_date_source"] if item else ""
            row[metric+"_source_verification"]=item["source_verification"] if item else ""
        for months in HORIZONS:
            target=date(observed.year+(observed.month-1+months)//12,
                        (observed.month-1+months)%12+1,1)
            # Preserve day-of-month where possible; clamp month end.
            import calendar
            day=min(observed.day,calendar.monthrange(target.year,target.month)[1])
            target=date(target.year,target.month,day)
            end=find_price(series,target,max_lag_days=7)
            suffix=f"{months}m"
            if not end:
                row[f"future_{suffix}_end_date"]=""
                row[f"future_{suffix}_cumulative_return"]=""
                row[f"future_{suffix}_annualized_return"]=""
                row[f"future_{suffix}_max_drawdown"]=""
                row[f"future_{suffix}_negative"]=""; continue
            end_day,end_px=end
            window=[(d,p) for d,p in series if start_day<=d<=end_day]
            ret=end_px/start_px-1
            row[f"future_{suffix}_end_date"]=end_day.isoformat()
            row[f"future_{suffix}_cumulative_return"]=ret
            row[f"future_{suffix}_annualized_return"]=(end_px/start_px)**(12/months)-1
            row[f"future_{suffix}_max_drawdown"]=max_drawdown(window)
            row[f"future_{suffix}_negative"]=ret<0
        rows.append(row)
    return rows,no_price_start

def main():
    if not UNIVERSE.exists() or not VALUATION.exists():
        raise SystemExit("Missing curated universe or monthly valuation data")
    universe=json.loads(UNIVERSE.read_text(encoding="utf-8"))
    securities=universe.get("securities",[])
    valuation_rows=list(csv.DictReader(VALUATION.open(encoding="utf-8-sig",newline="")))
    # Only include rows for mainland A-share primary listings.
    cn_codes={canonical(s["securityCode"]) for s in securities if s.get("market")=="CN"}
    valuation_rows=[r for r in valuation_rows if canonical(r.get("code")) in cn_codes]
    start_date="20060101"; end_date=datetime.now().strftime("%Y%m%d")
    manifests,failures=fetch_prices(securities,start_date,end_date)
    prices=read_prices(manifests)
    financials,fin_audit=load_financial_pit()
    outcomes,no_price_start=build_outcomes(valuation_rows,prices,financials)
    OUT.mkdir(parents=True,exist_ok=True)
    output=OUT/"a-share-valuation-forward-returns.csv"
    fields=list(dict.fromkeys(k for r in outcomes for k in r))
    with output.open("w",encoding="utf-8-sig",newline="") as f:
        w=csv.DictWriter(f,fieldnames=fields,extrasaction="ignore");w.writeheader();w.writerows(outcomes)
    # Four valuation-percentile definitions x three horizons. Exclude non-positive
    # PE/PB observations from their respective valuation buckets.
    bucket_labels = ("0_20", "20_50", "50_80", "80_100")
    def percentile_bucket(value):
        p = num(value)
        if p is None or p < 0 or p > 100:
            return None
        if p <= 20: return "0_20"
        if p <= 50: return "20_50"
        if p <= 80: return "50_80"
        return "80_100"

    valuation_specs = (
        ("PE", "5Y", "pe_pct_5y", "pe_ttm"),
        ("PE", "10Y", "pe_pct_10y", "pe_ttm"),
        ("PB", "5Y", "pb_pct_5y", "pb"),
        ("PB", "10Y", "pb_pct_10y", "pb"),
    )
    bucket_summaries = []
    horizon_coverage = {}
    for months in HORIZONS:
        suffix = f"{months}m"
        valid = [r for r in outcomes if num(r.get(f"future_{suffix}_annualized_return")) is not None]
        horizon_coverage[suffix] = {
            "rows_with_forward_outcome": len(valid),
            "unique_issuers": len({canonical(r.get("code")) for r in valid}),
            "rows_with_max_drawdown": sum(num(r.get(f"future_{suffix}_max_drawdown")) is not None for r in valid),
        }
        for metric_name, lookback, percentile_field, raw_multiple_field in valuation_specs:
            groups = {label: [] for label in bucket_labels}
            for r in valid:
                multiple = num(r.get(raw_multiple_field))
                # A negative/zero PE can occur when earnings are negative; it is
                # not economically interpretable as a cheap positive earnings multiple.
                if multiple is None or multiple <= 0:
                    continue
                bucket = percentile_bucket(r.get(percentile_field))
                if bucket:
                    groups[bucket].append(r)
            for bucket in bucket_labels:
                items = groups[bucket]
                if not items:
                    bucket_summaries.append({
                        "valuation_metric": metric_name, "percentile_lookback": lookback,
                        "bucket": bucket, "horizon_months": months, "n": 0,
                        "unique_issuers": 0, "mean_annualized_return": None,
                        "median_annualized_return": None, "mean_cumulative_return": None,
                        "median_cumulative_return": None, "negative_return_probability": None,
                        "mean_max_drawdown": None, "median_max_drawdown": None,
                    })
                    continue
                annualized = [num(r[f"future_{suffix}_annualized_return"]) for r in items]
                cumulative = [num(r[f"future_{suffix}_cumulative_return"]) for r in items]
                drawdowns = [num(r[f"future_{suffix}_max_drawdown"]) for r in items]
                annualized = [x for x in annualized if x is not None]
                cumulative = [x for x in cumulative if x is not None]
                drawdowns = [x for x in drawdowns if x is not None]
                bucket_summaries.append({
                    "valuation_metric": metric_name, "percentile_lookback": lookback,
                    "bucket": bucket, "horizon_months": months, "n": len(items),
                    "unique_issuers": len({canonical(r.get("code")) for r in items}),
                    "mean_annualized_return": sum(annualized) / len(annualized),
                    "median_annualized_return": median(annualized),
                    "mean_cumulative_return": sum(cumulative) / len(cumulative) if cumulative else None,
                    "median_cumulative_return": median(cumulative) if cumulative else None,
                    "negative_return_probability": sum(x < 0 for x in cumulative) / len(cumulative) if cumulative else None,
                    "mean_max_drawdown": sum(drawdowns) / len(drawdowns) if drawdowns else None,
                    "median_max_drawdown": median(drawdowns) if drawdowns else None,
                })
    # Attach the current source-audited historical-register and delisted-price
    # pilot status to the main audit. These are not included in the investable panel.
    security_master_audit_path = OUT / "historical-security-master-audit.json"
    delisted_pilot_audit_path = OUT / "delisted-price-pilot" / "delisted-price-pilot-audit.json"
    delisted_event_audit_path = OUT / "delisted-price-pilot" / "delisted-event-ledger-audit.json"
    successor_return_audit_path = OUT / "delisted-price-pilot" / "successor-share-returns" / "successor-share-post-conversion-audit.json"
    security_master_audit = (
        json.loads(security_master_audit_path.read_text(encoding="utf-8"))
        if security_master_audit_path.exists() else {}
    )
    delisted_pilot_audit = (
        json.loads(delisted_pilot_audit_path.read_text(encoding="utf-8"))
        if delisted_pilot_audit_path.exists() else {}
    )
    delisted_event_audit = (
        json.loads(delisted_event_audit_path.read_text(encoding="utf-8"))
        if delisted_event_audit_path.exists() else {}
    )
    successor_return_audit = (
        json.loads(successor_return_audit_path.read_text(encoding="utf-8"))
        if successor_return_audit_path.exists() else {}
    )
    security_master_summary = {
        "status": security_master_audit.get("status"),
        "schema_version": security_master_audit.get("schema_version"),
        "record_count": security_master_audit.get("record_count"),
        "counts_by_exchange_and_record_type": security_master_audit.get("counts_by_exchange_and_record_type"),
        "missing_listing_date_rows": security_master_audit.get("missing_listing_date_rows"),
        "official_delisted_rows_missing_exit_date": security_master_audit.get("official_delisted_rows_missing_exit_date"),
        "official_delisted_rows_with_suspension_date_only": security_master_audit.get("official_delisted_rows_with_suspension_date_only"),
        "szse_current_source": security_master_audit.get("szse_current_source"),
        "point_in_time_monthly_universe_ready": security_master_audit.get("point_in_time_monthly_universe_ready"),
    }
    delisted_pilot_summary = {
        "status": delisted_pilot_audit.get("status"),
        "candidate_count": delisted_pilot_audit.get("candidate_count"),
        "sample_size": delisted_pilot_audit.get("sample_size"),
        "successful_price_series": delisted_pilot_audit.get("successful_price_series"),
        "failed_price_series": delisted_pilot_audit.get("failed_price_series"),
        "cached_price_series_reused": delisted_pilot_audit.get("cached_price_series_reused"),
        "price_series_refetched": delisted_pilot_audit.get("price_series_refetched"),
        "coverage_status_counts": delisted_pilot_audit.get("coverage_status_counts"),
        "admissible_for_full_historical_strategy_backtest": delisted_pilot_audit.get("admissible_for_full_historical_strategy_backtest"),
        "output_sha256": delisted_pilot_audit.get("output_sha256"),
    }

    delisted_event_summary = {
        "status": delisted_event_audit.get("status"),
        "sample_rows": delisted_event_audit.get("sample_rows"),
        "event_types": delisted_event_audit.get("event_types"),
        "records_with_primary_source_urls": delisted_event_audit.get("records_with_primary_source_urls"),
        "known_share_exchange_events": delisted_event_audit.get("known_share_exchange_events"),
        "known_conditional_cash_tenders": delisted_event_audit.get("known_conditional_cash_tenders"),
        "known_otc_codes": delisted_event_audit.get("known_otc_codes"),
        "output_sha256": delisted_event_audit.get("output_sha256"),
    }

    successor_return_summary = {
        "status": successor_return_audit.get("status"),
        "documented_share_conversion_events": successor_return_audit.get("documented_share_conversion_events"),
        "successor_price_series_success": successor_return_audit.get("successor_price_series_success"),
        "successor_price_series_failures": successor_return_audit.get("successor_price_series_failures"),
        "pre_conversion_price_bridge_reconstructed": successor_return_audit.get("pre_conversion_price_bridge_reconstructed"),
        "full_old_security_lifetime_returns_reconstructed": successor_return_audit.get("full_old_security_lifetime_returns_reconstructed"),
        "cash_tenders_and_dissenting_shareholder_cash_options_excluded": successor_return_audit.get("cash_tenders_and_dissenting_shareholder_cash_options_excluded"),
        "price_files": [
            {
                "successor_code": item.get("successor_code"),
                "successor_name": item.get("successor_name"),
                "first_date": item.get("first_date"),
                "last_date": item.get("last_date"),
                "nonpositive_rows": item.get("nonpositive_rows"),
                "max_abs_return_between_observations": item.get("max_abs_return_between_observations"),
                "calendar_days_for_max_abs_return": item.get("calendar_days_for_max_abs_return"),
                "max_abs_return_gap_le_4_calendar_days": item.get("max_abs_return_gap_le_4_calendar_days"),
                "return_gt_30pct_gap_le_4_calendar_days_count": item.get("return_gt_30pct_gap_le_4_calendar_days_count"),
                "known_special_event_type": item.get("known_special_event_type"),
                "known_special_event_date": item.get("known_special_event_date"),
                "known_special_event_details": item.get("known_special_event_details"),
                "known_special_event_source_urls": item.get("known_special_event_source_urls"),
                "known_special_event_source_grade": item.get("known_special_event_source_grade"),
                "known_special_event_metadata": {
                    "restructuring_date": item.get("known_special_event_restructuring_date"),
                    "capital_reserve_shares_per_10_old_shares": item.get("known_special_event_capital_reserve_shares_per_10_old_shares"),
                    "new_shares_issued": item.get("known_special_event_new_shares_issued"),
                    "pre_restructuring_total_shares": item.get("known_special_event_pre_restructuring_total_shares"),
                    "post_restructuring_total_shares": item.get("known_special_event_post_restructuring_total_shares"),
                    "restructuring_shares_distributed_to_existing_shareholders": item.get("known_special_event_restructuring_shares_distributed_to_existing_shareholders"),
                    "stock_price_ex_right_adjustment": item.get("known_special_event_stock_price_ex_right_adjustment"),
                    "pro_rata_2017_shareholder_event": item.get("known_special_event_pro_rata_2017_shareholder_event"),
                },
            }
            for item in successor_return_audit.get("price_files", [])
        ],
        "output_csv_sha256": successor_return_audit.get("output_csv_sha256"),
    }

    # Backward-compatible key retained for existing consumers of the first pilot audit.
    legacy_pe_36m = [
        {"bucket": ("cheap_0_20" if x["bucket"] == "0_20" else
                    "below_median_20_50" if x["bucket"] == "20_50" else
                    "above_median_50_80" if x["bucket"] == "50_80" else "expensive_80_100"),
         "n": x["n"], "mean_36m_annualized_return": x["mean_annualized_return"],
         "median_36m_annualized_return": x["median_annualized_return"],
         "negative_return_share": x["negative_return_probability"]}
        for x in bucket_summaries
        if x["valuation_metric"] == "PE" and x["percentile_lookback"] == "5Y" and x["horizon_months"] == 36
    ]
    audit={
      "status":"PARTIAL_RESEARCH_OUTPUT" if failures or no_price_start else "RESEARCH_OUTPUT_GENERATED",
      "generated_at_utc":datetime.utcnow().isoformat()+"Z",
      "universe":"Curated 49-issuer universe; mainland primary listings only; not the full A-share market.",
      "universe_securities":len(cn_codes),"price_series_success":len(manifests),"price_series_failures":failures,
      "valuation_observations_input":len(valuation_rows),"outcome_rows":len(outcomes),
      "rows_without_entry_price":no_price_start,"price_files":manifests,
      "price_provider_coverage":{p:sum(1 for x in manifests if p in x.get("source","")) for p in sorted(set(x.get("source","") for x in manifests))},
      "financial_pit_audit":fin_audit,
      "historical_security_master_audit":security_master_summary,
      "delisted_price_pilot_audit":delisted_pilot_summary,
      "delisted_event_ledger_audit":delisted_event_summary,
      "delisted_successor_return_audit":successor_return_summary,
      "pit_join_policy":"Use financial facts only when official/provider announcement date is strictly earlier than the valuation observation date. Same-day announcements are excluded because publication time is not consistently available; missing dates are excluded.",
      "public_financial_value_export_approved":PUBLIC_FINANCIAL_EXPORT,
      "financial_values_export_status":"PUBLISHED_WITH_APPROVED_REPUBLISH_LICENSE" if PUBLIC_FINANCIAL_EXPORT else "BLOCKED_PENDING_EXPLICIT_REPUBLISH_LICENSE_APPROVAL; PIT availability metadata only",
      "horizon_coverage":horizon_coverage,
      "valuation_percentile_bucket_summaries":bucket_summaries,
      "pe_5y_percentile_36m_bucket_summary":legacy_pe_36m,
      "return_convention":"Daily HFQ adjusted-close ratios from the provider recorded per security in the manifest (Tencent primary; Eastmoney fallback). HFQ is used as a long-run wealth-growth proxy; it is not an official exchange total-return index. Provider adjustment conventions and corporate actions still require reconciliation.",
      "critical_gates":{
        "historical_valuation_vintage":"FAIL_NOT_INDEPENDENTLY_VERIFIED",
        "financial_announcement_date":"PARTIAL_PROVIDER_FIELDS_AND_ISSUER_REPORT_INDEX; per-row source verification retained",
        "security_universe":"FAIL_CURATED_CURRENT_ISSUERS_ONLY_SURVIVORSHIP_BIAS",
        "historical_security_master":"PARTIAL_CURRENT_AND_DELISTED_SNAPSHOT; NOT_A_POINT_IN_TIME_MONTHLY_UNIVERSE",
        "delisted_event_ledger":"SOURCE_AUDITED_24_NAME_PILOT; SHARE_EXCHANGE_AND_OTC_EVENTS_PARTIALLY_VERIFIED; NOT_A_COMPLETE_ALL_DELISTED_RETURN_SERIES",
        "delisted_successor_returns":"POST_CONVERSION_HFQ_PROXY_FOR_DOCUMENTED_SHARE_EXCHANGES_ONLY; PRE_CONVERSION_BRIDGE_AND_CASH_OPTIONS_NOT_RECONSTRUCTED",
        "delisted_securities":"PARTIAL_24_NAME_EVENT_LEDGER_AND_PRICE_PILOT; NOT_INCLUDED_IN_FORWARD_RETURN_PANEL; DAILY_POST_EXIT_TOTAL_RETURN_AND_REALIZED_RECOVERY_NOT_RECONSTRUCTED",
        "official_total_return":"MISSING",
        "hfq_adjustment_methodology":"WEALTH_GROWTH_PROXY_NOT_OFFICIALLY_RECONCILED",
        "causal_strategy_claim":"BLOCKED_UNTIL_ALL_GATES_PASS"
      },
      "interpretation":"This is a descriptive historical association sample only. It must not be described as a point-in-time investable backtest or evidence of a tradable strategy. The valuation vendor's historical calculation vintage is not independently verified, the universe is curated/current, and HFQ adjusted prices are a proxy rather than an official total-return index. A separate stratified sample of officially delisted SZSE securities has a source-audited event ledger for some share exchanges, conditional tenders and OTC transfers, plus a separate post-conversion successor HFQ wealth-growth proxy for five documented conversions; these remain outside this forward-return panel, and the old-share-to-conversion bridge, dissenting-shareholder cash options and realized recoveries are not fully reconstructed.",
      "output_file":str(output.relative_to(ROOT)),"output_sha256":sha(output)
    }
    (OUT/"a-share-valuation-forward-returns-audit.json").write_text(json.dumps(audit,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(audit,ensure_ascii=False,indent=2))

if __name__=="__main__": main()
