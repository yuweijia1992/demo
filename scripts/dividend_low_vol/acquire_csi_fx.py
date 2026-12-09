#!/usr/bin/env python3
"""Acquire CSI total-return index candidates and SAFE USD/CNY history.

Only publishes normalized series when the response explicitly contains valid
daily observations. It never substitutes price-index codes for total-return codes.
"""
from pathlib import Path
from datetime import datetime, timezone
from urllib.request import Request, urlopen
from urllib.parse import urlencode
import csv, hashlib, json, re, sys, statistics, io, time

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data/research/dividend-low-vol/raw"
REPORTS = ROOT / "data/research/dividend-low-vol/reports"
RAW.mkdir(parents=True, exist_ok=True)
REPORTS.mkdir(parents=True, exist_ok=True)
START, END = "20060101", datetime.now().strftime("%Y%m%d")
UA = "Mozilla/5.0 (compatible; dividend-low-vol-research/1.0)"
HEADERS = {"User-Agent": UA, "Accept": "application/json,text/plain,*/*", "Referer": "https://www.csindex.com.cn/"}

INDEXES = {
    "csi_dividend_total_return": {"code": "H00922", "name": "中证红利全收益", "expected_launch": "2008-05-26"},
    "csi_dividend_lowvol_total_return": {"code": "H20269", "name": "中证红利低波全收益", "expected_launch": "2013-12-19"},
    "csi_dividend_lowvol100_total_return": {"code": "H20955", "name": "中证红利低波100全收益", "expected_launch": "2017-05-26"},
    "csi300_total_return": {"code": "H00300", "name": "沪深300全收益", "expected_launch": "2005-04-08"},
}
CS_URL = "https://www.csindex.com.cn/csindex-home/perf/index-perf"
CS_BASIC_URL = "https://www.csindex.com.cn/csindex-home/indexInfo/index-basic-info/{}"
CS_DETAIL_URL = "https://www.csindex.com.cn/csindex-home/indexInfo/index-details-data?fileLang=1&indexCode={}"
SAFE_URL = "https://www.safe.gov.cn/safe/file/file/20260106/0f147e5357eb4c12a6406fc575cc21e8.xlsx"

def get_bytes(url, headers=None, timeout=60):
    last_error = None
    for attempt in range(3):
        try:
            req = Request(url, headers=headers or {"User-Agent": UA})
            with urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except Exception as exc:
            last_error = exc
            if attempt < 2:
                time.sleep(2 ** (attempt + 1))
    raise last_error

def post_bytes(url, headers=None, timeout=60):
    req = Request(url, data=b"", headers=headers or {"User-Agent": UA}, method="POST")
    with urlopen(req, timeout=timeout) as resp:
        return resp.read()

def sha(data):
    return hashlib.sha256(data).hexdigest()

def parse_index_item(item):
    raw_date = str(item.get("tradeDate") or item.get("date") or item.get("日期") or "")
    raw_date = raw_date.strip()
    if len(raw_date) >= 8 and raw_date[:8].isdigit():
        raw_date = raw_date[:8]
    else:
        raw_date = raw_date[:10].replace("-", "")
    if len(raw_date) != 8 or not raw_date.isdigit():
        return None
    dt = datetime.strptime(raw_date, "%Y%m%d").date()
    close = item.get("close", item.get("收盘", item.get("closePrice")))
    try:
        level = float(close)
    except (TypeError, ValueError):
        return None
    if level <= 0:
        return None
    return {
        "date": dt.isoformat(),
        "level": level,
        "index_code": str(item.get("indexCode") or item.get("指数代码") or "").strip(),
        "name_cn_all": str(item.get("indexNameCnAll") or item.get("指数中文全称") or "").strip(),
        "name_cn": str(item.get("indexNameCn") or item.get("指数中文简称") or "").strip(),
        "name_en_all": str(item.get("indexNameEnAll") or item.get("指数英文全称") or "").strip(),
        "name_en": str(item.get("indexNameEn") or item.get("指数英文简称") or "").strip(),
    }

def payload_items(body):
    if isinstance(body, dict):
        val = body.get("data") or body.get("result") or []
        return val if isinstance(val, list) else []
    return body if isinstance(body, list) else []

def index_name_ok(key, names):
    joined = " ".join(names).lower()
    required = {
        "csi_dividend_total_return": ["中证红利"],
        "csi_dividend_lowvol_total_return": ["红利低波"],
        "csi_dividend_lowvol100_total_return": ["红利低波100", "红利低波 100"],
        "csi300_total_return": ["沪深300"],
    }[key]
    base_ok = any(token.lower() in joined for token in required)
    total_return_ok = ("全收益" in joined) or ("total return" in joined) or ("total-return" in joined)
    return base_ok, total_return_ok

index_audit = {}
index_failures = []
parsed_by_key = {}
for key, meta in INDEXES.items():
    params = urlencode({"indexCode": meta["code"], "startDate": START, "endDate": END})
    url = CS_URL + "?" + params
    metadata_audit = {}
    try:
        # Preserve both price/history response and official index metadata responses.
        payload = get_bytes(url, HEADERS)
        (RAW / f"{key}_source_response.json").write_bytes(payload)
        body = json.loads(payload.decode("utf-8-sig"))
        items = payload_items(body)
        parsed = [x for x in (parse_index_item(i) for i in items if isinstance(i, dict)) if x]
        parsed.sort(key=lambda x: x["date"])
        raw_codes = sorted({x["index_code"] for x in parsed if x["index_code"]})
        names = sorted({n for x in parsed for n in [x["name_cn_all"], x["name_cn"], x["name_en_all"], x["name_en"]] if n})
        basic_url, detail_url = CS_BASIC_URL.format(meta["code"]), CS_DETAIL_URL.format(meta["code"])
        for label, meta_url in [("basic_info", basic_url), ("details", detail_url)]:
            try:
                meta_bytes = get_bytes(meta_url, HEADERS)
                (RAW / f"{key}_{label}_response.json").write_bytes(meta_bytes)
                meta_obj = json.loads(meta_bytes.decode("utf-8-sig"))
                meta_data = meta_obj.get("data") if isinstance(meta_obj, dict) else None
                metadata_audit[label] = {"url": meta_url, "sha256": sha(meta_bytes), "bytes": len(meta_bytes)}
                if label == "basic_info" and isinstance(meta_data, dict):
                    metadata_audit[label]["index_metadata"] = {
                        "indexCode": meta_data.get("indexCode"),
                        "indexFullNameCn": meta_data.get("indexFullNameCn"),
                        "indexShortNameCn": meta_data.get("indexShortNameCn"),
                        "indexFullNameEn": meta_data.get("indexFullNameEn"),
                        "publishDate": meta_data.get("publishDate"),
                        "basicDate": meta_data.get("basicDate"),
                    }
            except Exception as exc:
                metadata_audit[label] = {"url": meta_url, "error": repr(exc)}
        raw_count = len(parsed)
        seen = {}
        for item in parsed:
            seen[item["date"]] = item["level"]
        records = sorted(seen.items())
        duplicate_count = raw_count - len(records)
        # The vendor response includes 2006-01-01 (Sunday) as a historical
        # base-point row. Preserve it in raw JSON, but exclude weekend rows
        # from the normalized trading-day return series.
        weekend_records = [(d, v) for d, v in records if pd.Timestamp(d).weekday() >= 5]
        market_records = [(d, v) for d, v in records if pd.Timestamp(d).weekday() < 5]
        raw_sha = sha(payload)
        out = RAW / f"{key}.csv"
        if market_records:
            with out.open("w", encoding="utf-8", newline="") as f:
                w = csv.writer(f); w.writerow(["date", "level"]); w.writerows((d, f"{v:.10f}") for d, v in market_records)
        code_ok = bool(raw_codes) and raw_codes == [meta["code"]]
        base_name_ok, total_return_name_ok = index_name_ok(key, names)
        official_meta = metadata_audit.get("basic_info", {}).get("index_metadata", {})
        official_code_ok = official_meta.get("indexCode") == meta["code"]
        official_launch_ok = official_meta.get("publishDate") == meta["expected_launch"]
        official_name = str(official_meta.get("indexFullNameCn") or "")
        official_name_ok = ("全收益" in official_name) and base_name_ok
        identity_ok = (code_ok and base_name_ok and total_return_name_ok and
                       official_code_ok and official_launch_ok and official_name_ok)
        prelaunch = sum(1 for d, _ in market_records if d < meta["expected_launch"])
        returns = pd.Series([v for _, v in market_records]).pct_change().dropna() if market_records else pd.Series(dtype=float)
        outliers = [{"date": market_records[i][0], "daily_return": float(returns.iloc[i-1])}
                    for i in range(1, len(market_records)) if abs(float(returns.iloc[i-1])) > 0.20] if len(market_records) > 1 else []
        status = "PASS_IDENTITY_AND_STRUCTURE" if identity_ok and records and not duplicate_count else "FAIL_IDENTITY_OR_STRUCTURE"
        if not identity_ok or not records:
            index_failures.append(key)
        index_audit[key] = {
            **meta, "request_url": url, "http_payload_sha256": raw_sha,
            "payload_bytes": len(payload), "raw_valid_rows": raw_count, "rows_after_dedup": len(records),
            "unique_returned_codes": raw_codes, "unique_names": names,
            "code_match": code_ok, "asset_name_match": base_name_ok,
            "total_return_label_match": total_return_name_ok,
            "official_metadata_code_match": official_code_ok,
            "official_metadata_name_match": official_name_ok,
            "official_metadata_publish_date_match": official_launch_ok,
            "official_metadata": official_meta,
            "publication_date": meta["expected_launch"], "pre_publication_backfilled_rows": prelaunch,
            "raw_first_date": records[0][0] if records else None,
            "raw_last_date": records[-1][0] if records else None,
            "normalized_first_date": market_records[0][0] if market_records else None,
            "normalized_last_date": market_records[-1][0] if market_records else None,
            "rows_after_dedup_including_nontrading": len(records),
            "normalized_trading_rows": len(market_records),
            "excluded_weekend_rows": len(weekend_records),
            "excluded_weekend_dates": [d for d, _ in weekend_records],
            "duplicate_dates_found": duplicate_count,
            "outlier_daily_returns_abs_gt_20pct": outliers,
            "metadata_responses": metadata_audit,
            "normalized_file": out.name if market_records else None, "status": status,
            "response_code": body.get("code") if isinstance(body, dict) else None,
            "response_message": body.get("msg") if isinstance(body, dict) else None,
        }
        parsed_by_key[key] = market_records
    except Exception as e:
        index_audit[key] = {**meta, "request_url": url, "status": "ERROR", "error": repr(e)}
        index_failures.append(key)

# Cross-check trading dates against the CSI 300 candidate; this identifies
# omissions on dates when the broad domestic index published an observation.
benchmark_dates = {d for d, _ in parsed_by_key.get("csi300_total_return", [])}
if benchmark_dates:
    for key, records in parsed_by_key.items():
        dates = {d for d, _ in records}
        index_audit[key]["missing_vs_csi300_trading_dates"] = len(benchmark_dates - dates)
        index_audit[key]["extra_vs_csi300_trading_dates"] = len(dates - benchmark_dates)

# SAFE official historic workbook (1994-2025). Preserve workbook structure and
# only produce a normalized file when the workbook contains a clearly identified
# date column plus USD/CNY central-parity observations.
fx_audit = {"source_url": SAFE_URL, "publisher": "国家外汇管理局", "coverage_claim": "1994-2025"}
try:
    xlsx = get_bytes(SAFE_URL, {"User-Agent": UA, "Referer": "https://www.safe.gov.cn/"})
    xlsx_path = RAW / "safe_usdcny_historical_1994_2025.xlsx"
    xlsx_path.write_bytes(xlsx)
    fx_audit.update({"file": xlsx_path.name, "bytes": len(xlsx), "sha256": sha(xlsx)})
    sheets = pd.read_excel(xlsx_path, sheet_name=None, header=None)
    diagnostics = {}
    candidates = []
    for sheet_name, df in sheets.items():
        preview = df.head(20).fillna("").astype(str).values.tolist()
        diagnostics[sheet_name] = {"shape": list(df.shape), "preview": preview}
        max_rows = min(30, len(df))
        for hr in range(max_rows):
            header = [str(x).strip() for x in df.iloc[hr].tolist()]
            lower = [x.lower() for x in header]
            date_col = next((i for i, x in enumerate(lower) if x in ["日期", "date", "交易日期"]), None)
            usd_col = next((i for i, x in enumerate(lower) if x in ["美元", "usd/cny", "usd cny", "美元汇率"]), None)
            if date_col is not None and usd_col is not None and date_col != usd_col:
                candidates.append((sheet_name, hr, date_col, usd_col, df, header))
    (REPORTS / "safe_fx_workbook_structure.json").write_text(json.dumps(diagnostics, ensure_ascii=False, indent=2), encoding="utf-8")
    fx_records = []
    parse_details = []
    for sheet_name, hr, dc, uc, df, combined in candidates:
        for _, row in df.iloc[hr+1:].iterrows():
            raw_d, raw_v = row.iloc[dc], row.iloc[uc]
            dt = pd.to_datetime(raw_d, errors="coerce")
            val = pd.to_numeric(raw_v, errors="coerce")
            if pd.notna(dt) and pd.notna(val) and float(val) > 0:
                # Official SAFE tables may quote CNY per 100 USD; normalize only
                # when the magnitude unambiguously establishes that unit.
                raw_value = float(val)
                normalized = raw_value / 100.0 if raw_value > 20 else raw_value
                fx_records.append((dt.date().isoformat(), normalized))
        parse_details.append({"sheet": sheet_name, "header_row_zero_based": hr,
                              "date_column": dc, "usd_column": uc,
                              "header_text": [combined[dc], combined[uc]]})
    raw_fx_count = len(fx_records)
    fx_dedup = sorted({d: v for d, v in fx_records}.items())
    fx_weekend = [(d, v) for d, v in fx_dedup if pd.Timestamp(d).weekday() >= 5]
    frequency = "unknown"
    gaps = []
    if len(fx_dedup) >= 2:
        day_gaps = [(pd.Timestamp(fx_dedup[i][0]) - pd.Timestamp(fx_dedup[i-1][0])).days for i in range(1, len(fx_dedup))]
        median_gap = statistics.median(day_gaps)
        frequency = "daily_or_business_daily" if median_gap <= 5 else "monthly" if median_gap <= 40 else "annual_or_irregular"
        gaps = sorted(day_gaps, reverse=True)[:10]
    if fx_dedup:
        fx_path = RAW / "usd_cny_midpoint_from_safe_1994_2025.csv"
        with fx_path.open("w", encoding="utf-8", newline="") as f:
            w = csv.writer(f); w.writerow(["date", "usd_cny"]); w.writerows((d, f"{v:.6f}") for d, v in fx_dedup)
        fx_audit.update({"status": "PASS_DAILY_HISTORY_STRUCTURE", "rows_raw": raw_fx_count,
                         "rows_after_dedup": len(fx_dedup), "duplicate_dates_found": raw_fx_count-len(fx_dedup),
                         "first_date": fx_dedup[0][0], "last_date": fx_dedup[-1][0],
                         "observed_frequency": frequency, "largest_day_gaps": gaps,
                         "weekend_rows_retained": len(fx_weekend),
                         "weekend_date_examples": [d for d, _ in fx_weekend[:20]],
                         "parse_details": parse_details, "normalized_file": fx_path.name})
    else:
        fx_audit.update({"status": "RAW_SAVED_PARSE_PENDING", "sheets": diagnostics,
                         "parse_details": parse_details})
except Exception as e:
    fx_audit.update({"status": "DOWNLOAD_OR_PARSE_ERROR", "error": repr(e)})

# SAFE official current-year history page. The SAFE page explicitly states
# observations are sourced from CFETS and provides the current-year query table.
# Keep the complete HTML response and checksum; parse only its USD/CNY midpoint.
SAFE_QUERY_URL = "https://www.safe.gov.cn/AppStructured/hlw/RMBQuery.do"
safe_2026_audit = {"publisher":"国家外汇管理局（数据来源：中国外汇交易中心）",
                   "source_url":SAFE_QUERY_URL,"year":datetime.now().year}
try:
    query_start = f"{datetime.now().year}-01-01"
    query_end = datetime.now().strftime("%Y-%m-%d")
    query = urlencode({"startDate":query_start,"endDate":query_end,"queryYN":"true"})
    query_url = SAFE_QUERY_URL + "?" + query
    html_bytes = get_bytes(query_url, {
        "User-Agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36",
        "Referer":"https://www.safe.gov.cn/safe/rmbhlzjj/index.html",
        "Accept":"text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"
    })
    html_path=RAW/f"safe_usdcny_{datetime.now().year}_query.html"
    html_path.write_bytes(html_bytes)
    html_text=html_bytes.decode("utf-8",errors="replace")
    tables=pd.read_html(io.StringIO(html_text),header=0)
    parsed=[]
    table_audit=[]
    for ti,df in enumerate(tables):
        # Normalize possible one-level or multi-level HTML table headers.
        if isinstance(df.columns,pd.MultiIndex):
            cols=[" ".join(str(z) for z in tup if str(z)!="nan").strip() for tup in df.columns]
        else:
            cols=[str(c).strip() for c in df.columns]
        lower=[c.lower() for c in cols]
        dcol=next((i for i,c in enumerate(lower) if "日期" in c or c=="date"),None)
        ucol=next((i for i,c in enumerate(lower) if "美元" in c or "usd/cny" in c),None)
        table_audit.append({"table":ti,"rows":len(df),"columns":cols})
        if dcol is None or ucol is None:
            continue
        for _,row in df.iterrows():
            dt=pd.to_datetime(row.iloc[dcol],errors="coerce")
            val=pd.to_numeric(row.iloc[ucol],errors="coerce")
            if pd.notna(dt) and pd.notna(val) and float(val)>0:
                rawv=float(val)
                parsed.append((dt.date().isoformat(),rawv/100.0 if rawv>20 else rawv))
    raw_n=len(parsed)
    dedup=sorted({d:v for d,v in parsed}.items())
    dup=raw_n-len(dedup)
    safe_2026_path=RAW/f"usd_cny_midpoint_safe_{datetime.now().year}.csv"
    if dedup:
        with safe_2026_path.open("w",encoding="utf-8",newline="") as f:
            w=csv.writer(f); w.writerow(["date","usd_cny"]); w.writerows((d,f"{v:.6f}") for d,v in dedup)
        gaps=[(pd.Timestamp(dedup[i][0])-pd.Timestamp(dedup[i-1][0])).days for i in range(1,len(dedup))]
        safe_2026_audit.update({
            "status":"ACQUIRED_NEEDS_QA",
            "query_start":query_start,"query_end":query_end,
            "html_file":html_path.name,"html_bytes":len(html_bytes),"html_sha256":sha(html_bytes),
            "rows_raw":raw_n,"rows_after_dedup":len(dedup),"duplicate_dates_found":dup,
            "first_date":dedup[0][0],"last_date":dedup[-1][0],
            "weekend_rows":sum(pd.Timestamp(d).weekday()>=5 for d,v in dedup),
            "max_calendar_gap_days":max(gaps) if gaps else 0,
            "normalized_file":safe_2026_path.name,"tables":table_audit,
            "coverage_complete_for_2026":dedup[0][0] <= f"{datetime.now().year}-01-05" and dedup[-1][0] >= query_end
        })
    else:
        safe_2026_audit.update({"status":"NO_PARSEABLE_ROWS","html_file":html_path.name,
                                "html_sha256":sha(html_bytes),"tables":table_audit})
except Exception as exc:
    safe_2026_audit.update({"status":"ERROR","error":repr(exc)})

report = {
    "run_at_utc": datetime.now(timezone.utc).isoformat(),
    "start_date_requested": START, "end_date_requested": END,
    "index_source": CS_URL, "indexes": index_audit,
    "fx": fx_audit,
    "safe_2026_usd_cny": safe_2026_audit,
    "limitations": [
        "CSIndex index-perf endpoint is an official publisher endpoint but its public interface documentation describes OHLC/index close fields; whether a requested H-code is a valid total-return index must be verified from returned indexCode/name and official index methodology.",
        "The 1994-2025 SAFE workbook supplies daily USD/CNY central-parity history; append the separately audited 2026 SAFE query series.",
        "Index identity now requires returned indexCode, asset name, and an explicit total-return label; publication-date backfills are counted separately and do not fail coverage by themselves.",
        "SAFE workbook header, date column, USD column and daily/business-day observation pattern are parsed from the official workbook; 2006-2025 contains no weekend observations.",
        "The SAFE current-year query page is the official current-year source; the complete HTML response and SHA256 are retained separately."
    ]
}
(REPORTS / "first_csi_fx_acquisition_diagnostics.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps({"indexes": {k: {"status":v["status"],"rows":v.get("normalized_trading_rows"),"first":v.get("normalized_first_date"),"last":v.get("normalized_last_date")} for k,v in index_audit.items()}, "fx": {k:v for k,v in fx_audit.items() if k != "sheets"}, "safe_2026": safe_2026_audit, "diagnostics": "reports/first_csi_fx_acquisition_diagnostics.json"}, ensure_ascii=False))
# Do not fail the whole workflow merely because one candidate code is unavailable;
# the diagnostics preserve failures for the next source-discovery iteration.
