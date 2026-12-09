#!/usr/bin/env python3
"""Official SPTR ingestion gate + optional Lixinger historical valuation acquisition.

SPTR is never inferred from SPX. A daily S&P DJI Total Return export must be
placed in raw/sptr_official_export.csv together with metadata JSON.
Lixinger is a separately labelled third-party source and requires LIXINGER_TOKEN.
"""
from pathlib import Path
from datetime import datetime
from urllib.request import Request, urlopen
import os, json, hashlib, csv, time
import pandas as pd

ROOT=Path(__file__).resolve().parents[2]
BASE=ROOT/"data/research/dividend-low-vol"
RAW=BASE/"raw"; REPORTS=BASE/"reports"
RAW.mkdir(parents=True,exist_ok=True); REPORTS.mkdir(parents=True,exist_ok=True)
UA="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36"

def digest(p):
    h=hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda:f.read(1024*1024),b""): h.update(b)
    return h.hexdigest()

result={"generated_at":datetime.now().astimezone().isoformat(),"sptr":{},"valuation":{}}

# Licensed/official SPTR history: fail closed unless the source export and metadata exist.
sptr_file=RAW/"sptr_official_export.csv"
sptr_meta_file=RAW/"sptr_official_export_metadata.json"
if not sptr_file.exists() or not sptr_meta_file.exists():
    result["sptr"]={
        "status":"BLOCKED_WAITING_FOR_OFFICIAL_SPDJI_EXPORT",
        "expected_file":"raw/sptr_official_export.csv",
        "expected_metadata":"raw/sptr_official_export_metadata.json",
        "required_metadata":{
            "publisher":"S&P Dow Jones Indices",
            "index_name":"S&P 500",
            "index_code":"SPTR",
            "return_type":"TOTAL RETURN",
            "frequency":"Daily",
            "export_date":"YYYY-MM-DD",
            "coverage_start":"YYYY-MM-DD",
            "coverage_end":"YYYY-MM-DD",
            "page_url":"https://www.spglobal.com/spdji/en/indices/equity/sp-500/"
        },
        "note":"S&P DJI's public website provides up to five years of daily history; older history requires subscription/licensed access. Do not substitute SPX Price Return."
    }
else:
    try:
        meta=json.loads(sptr_meta_file.read_text(encoding="utf-8"))
        required={
            "publisher":"S&P Dow Jones Indices","index_code":"SPTR",
            "return_type":"TOTAL RETURN","frequency":"Daily"
        }
        bad={k:{"expected":v,"actual":meta.get(k)} for k,v in required.items() if meta.get(k)!=v}
        df=pd.read_csv(sptr_file)
        if not {"date","level"}.issubset(df.columns):
            bad["columns"]={"expected":["date","level"],"actual":list(df.columns)}
        else:
            df["date"]=pd.to_datetime(df["date"],errors="coerce")
            df["level"]=pd.to_numeric(df["level"],errors="coerce")
            df=df.dropna(subset=["date","level"]).sort_values("date")
            dup=int(df.date.duplicated().sum())
            df=df.drop_duplicates("date",keep="last")
            bad_values=int((df.level<=0).sum())
            weekend=int((df.date.dt.day_of_week>=5).sum())
            if len(df)<2: bad["rows"]="fewer than two observations"
            if dup: bad["duplicates"]=dup
            if bad_values: bad["nonpositive_levels"]=bad_values
            if weekend: bad["weekend_observations"]=weekend
            if meta.get("coverage_start") and df.date.min().strftime("%Y-%m-%d")!=meta["coverage_start"]:
                bad["coverage_start"]={"metadata":meta["coverage_start"],"actual":df.date.min().strftime("%Y-%m-%d")}
            if meta.get("coverage_end") and df.date.max().strftime("%Y-%m-%d")!=meta["coverage_end"]:
                bad["coverage_end"]={"metadata":meta["coverage_end"],"actual":df.date.max().strftime("%Y-%m-%d")}
            if not bad:
                out=RAW/"sptr_official_daily.csv"
                df.assign(date=df.date.dt.strftime("%Y-%m-%d"))[["date","level"]].to_csv(out,index=False)
        result["sptr"]={
            "status":"PASS" if not bad else "FAIL_METADATA_OR_DAILY_QA",
            "metadata":meta,"rows":int(len(df)) if "df" in locals() else 0,
            "first_date":df.date.min().strftime("%Y-%m-%d") if "df" in locals() and len(df) else None,
            "last_date":df.date.max().strftime("%Y-%m-%d") if "df" in locals() and len(df) else None,
            "duplicates_removed":dup if "dup" in locals() else None,
            "max_abs_daily_return":float(df.level.pct_change().abs().max()) if "df" in locals() and len(df)>1 else None,
            "source_file_sha256":digest(sptr_file),
            "normalized_file":"sptr_official_daily.csv" if not bad else None,
            "failures":bad
        }
    except Exception as exc:
        result["sptr"]={"status":"ERROR","error":repr(exc)}

# Lixinger official Open API (third-party market-data vendor). No token is stored
# in the repository; GitHub Actions can provide it via repository secret.
token=os.getenv("LIXINGER_TOKEN","").strip()
codes=["000922","H30269","930955","000300"]
valuation_rows=[]
chunks=[]
if not token:
    result["valuation"]={
        "status":"BLOCKED_WAITING_FOR_LIXINGER_TOKEN",
        "provider":"理杏仁开放平台（第三方）",
        "required_secret":"LIXINGER_TOKEN",
        "indices":codes,
        "metrics":["pe_ttm","pb","dyr"],
        "history_policy":"按每个指数拆成不超过10年的请求区间；保留原始JSON与API覆盖范围。",
        "note":"官方CSI指数资料可用于核对定义；长期历史PE/PB/股息率的日频面板当前没有可直接匿名下载的公开完整档案。"
    }
else:
    api="https://open.lixinger.com/api/cn/index/fundamental"
    for code in codes:
        periods=[("2006-01-01","2015-12-31"),("2016-01-01","2025-12-31"),("2026-01-01",datetime.now().strftime("%Y-%m-%d"))]
        for start,end in periods:
            body={"token":token,"stockCodes":[code],"startDate":start,"endDate":end,
                  "metricsList":["pe_ttm","pb","dyr","cp"]}
            try:
                req=Request(api,data=json.dumps(body).encode("utf-8"),
                            headers={"User-Agent":UA,"Content-Type":"application/json","Accept":"application/json"})
                with urlopen(req,timeout=60) as resp:
                    payload=resp.read()
                rawname=f"lixinger_{code}_{start}_{end}.json"
                (RAW/rawname).write_bytes(payload)
                obj=json.loads(payload.decode("utf-8-sig"))
                chunks.append({"code":code,"start":start,"end":end,"file":rawname,
                               "sha256":hashlib.sha256(payload).hexdigest(),"bytes":len(payload),
                               "response_type":type(obj).__name__,
                               "response_count":len(obj) if isinstance(obj,(list,dict)) else None})
                if isinstance(obj,list):
                    for rec in obj:
                        if isinstance(rec,dict):
                            row={"index_code":code,"start_date":start,"end_date":end,**rec}
                            valuation_rows.append(row)
            except Exception as exc:
                chunks.append({"code":code,"start":start,"end":end,"status":"ERROR","error":repr(exc)})
            time.sleep(0.25)
    if valuation_rows:
        pd.DataFrame(valuation_rows).to_csv(RAW/"lixinger_index_valuation_daily.csv",index=False)
    result["valuation"]={
        "status":"ACQUIRED_NEEDS_SCHEMA_AND_COVERAGE_QA" if valuation_rows else "API_ERRORS_OR_EMPTY_RESPONSE",
        "provider":"理杏仁开放平台（第三方）","indices":codes,
        "metrics":["PE-TTM","PB","股息率"],
        "chunks":chunks,"rows":len(valuation_rows),
        "normalized_file":"lixinger_index_valuation_daily.csv" if valuation_rows else None
    }

out=REPORTS/"sptr_and_valuation_access_audit.json"
out.write_text(json.dumps(result,ensure_ascii=False,indent=2,default=str),encoding="utf-8")
print(json.dumps({"sptr":result["sptr"].get("status"),"valuation":result["valuation"].get("status"),
                  "report":"reports/sptr_and_valuation_access_audit.json"},ensure_ascii=False))
