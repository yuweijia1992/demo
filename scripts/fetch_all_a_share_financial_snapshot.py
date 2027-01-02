#!/usr/bin/env python3
"""Fetch latest all-A-share financial quality snapshot from Eastmoney Data Center.

The result is a latest-report cross-section, not a historical point-in-time
database. Report date and announcement date are kept separately. FCF is
computed from year-to-date operating cash flow less cash capex.
"""
from __future__ import annotations
import csv, hashlib, json, math, time, urllib.parse, urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/"data/a-share-valuation-v2"
RAW=OUT/"raw"
RAW.mkdir(parents=True,exist_ok=True)
ENDPOINT="https://datacenter-web.eastmoney.com/api/data/v1/get"
BASE_HEADERS={"User-Agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/132.0 Safari/537.36",
 "Accept":"application/json, text/plain, */*","Referer":"https://data.eastmoney.com/","Accept-Language":"zh-CN,zh;q=0.9"}
REPORT_DATES=["2026-09-30","2026-06-30","2026-03-31","2025-12-31"]

def sha(p):
    h=hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda:f.read(1024*1024),b""):h.update(b)
    return h.hexdigest()

def num(v):
    try:
        x=float(str(v).replace(",","").strip())
        return x if math.isfinite(x) else None
    except Exception:return None

def first_present(*values):
    """Return the first non-empty value; numeric zero is a valid observation."""
    for value in values:
        if value is not None and str(value).strip() != "":
            return value
    return ""

def first_number(*values):
    """Return the first parseable finite number, preserving a legitimate zero."""
    for value in values:
        parsed = num(value)
        if parsed is not None:
            return parsed
    return None

def fetch_page(report,field,date,page):
    params={"reportName":report,"columns":"ALL","quoteColumns":"","pageSize":"5000","pageNumber":str(page),
      "sortColumns":"SECURITY_CODE","sortTypes":"1","source":"WEB","client":"WEB",
      "filter":f"({field}='{date}')"}
    url=ENDPOINT+"?"+urllib.parse.urlencode(params)
    req=urllib.request.Request(url,headers=BASE_HEADERS)
    with urllib.request.urlopen(req,timeout=35) as resp: payload=json.loads(resp.read().decode("utf-8"))
    result=payload.get("result")
    if not isinstance(result,dict):raise RuntimeError(f"{report} {date}: missing result")
    data=result.get("data")
    if not isinstance(data,list):raise RuntimeError(f"{report} {date}: missing data")
    return data,int(result.get("pages") or 1),int(result.get("count") or len(data))

def fetch_report(report,field):
    attempts=[]
    for date in REPORT_DATES:
        try:
            data,pages,count=fetch_page(report,field,date,1)
            if not data:
                attempts.append({"date":date,"rows":0,"count":count});continue
            all_rows=list(data)
            for page in range(2,pages+1):
                more,_,_=fetch_page(report,field,date,page);all_rows.extend(more);time.sleep(.15)
            return date,all_rows,{"report":report,"filter_field":field,"date":date,"rows":len(all_rows),"provider_count":count,"pages":pages,"attempts":attempts}
        except Exception as exc:
            attempts.append({"date":date,"error":repr(exc)[:400]})
    raise RuntimeError(f"{report} no report date returned data: {attempts}")

def write_raw(name,date,rows):
    path=RAW/f"all-a-share-{name}-{date}.json"
    path.write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding="utf-8")
    return path

def fetch_f10_main(date):
    """Optional direct F10 main financial indicators, including ROIC when exposed."""
    params={"type":"RPT_F10_FINANCE_MAINFINADATA","sty":"APP_F10_MAINFINADATA","quoteColumns":"",
      "filter":f"(REPORT_DATE='{date}')","p":"1","ps":"5000","sr":"-1",
      "st":"REPORT_DATE","source":"HSF10","client":"PC"}
    url="https://datacenter.eastmoney.com/securities/api/data/v1/get?"+urllib.parse.urlencode(params)
    req=urllib.request.Request(url,headers={**BASE_HEADERS,"Origin":"https://emweb.securities.eastmoney.com",
      "Referer":"https://emweb.securities.eastmoney.com/"})
    with urllib.request.urlopen(req,timeout=35) as resp: payload=json.loads(resp.read().decode("utf-8"))
    result=payload.get("result") or {}
    data=result.get("data") if isinstance(result,dict) else None
    if not isinstance(data,list):raise RuntimeError(f"F10 mainfinadata returned no data for {date}")
    provider_count=int(result.get("count") or len(data))
    pages=int(result.get("pages") or math.ceil(provider_count/5000) or 1)
    rows=list(data)
    for page in range(2,pages+1):
        params["p"]=str(page)
        url="https://datacenter.eastmoney.com/securities/api/data/v1/get?"+urllib.parse.urlencode(params)
        req=urllib.request.Request(url,headers={**BASE_HEADERS,"Origin":"https://emweb.securities.eastmoney.com",
          "Referer":"https://emweb.securities.eastmoney.com/"})
        with urllib.request.urlopen(req,timeout=35) as resp: payload=json.loads(resp.read().decode("utf-8"))
        rows.extend((payload.get("result") or {}).get("data") or [])
        time.sleep(.15)
    if len(rows)<1000:raise RuntimeError(f"F10 mainfinadata coverage too small: {len(rows)}")
    return rows,{"report":"RPT_F10_FINANCE_MAINFINADATA","report_date":date,"rows":len(rows),
      "provider_count":provider_count,"pages":pages,"has_roic":any("ROIC" in x or "ROIC_TTM" in x for x in rows)}

def main():
    now=datetime.now(timezone.utc)
    summary_date,summary,summary_meta=fetch_report("RPT_LICO_FN_CPD","REPORTDATE")
    balance_date,balance,balance_meta=fetch_report("RPT_DMSK_FN_BALANCE","REPORT_DATE")
    cash_date,cashflow,cash_meta=fetch_report("RPT_DMSK_FN_CASHFLOW","REPORT_DATE")
    f10_rows=[];f10_meta={"status":"UNAVAILABLE"}
    try:
        f10_rows,f10_meta=fetch_f10_main(summary_date)
        f10_meta["status"]="OK"
    except Exception as exc:
        f10_meta={"status":"UNAVAILABLE","error":repr(exc)[:500]}
    if len(summary)<1000:raise RuntimeError(f"summary coverage too small: {len(summary)}")
    spot_path=OUT/"all-a-share-current-snapshot.csv"
    if not spot_path.exists():raise RuntimeError("current all-A snapshot is required for universe filtering")
    with spot_path.open("r",encoding="utf-8-sig",newline="") as f:
        spot_codes={str(row.get("code","")).strip() for row in csv.DictReader(f) if row.get("code")}
    raw_summary=write_raw("financial-summary",summary_date,summary)
    raw_balance=write_raw("balance-sheet",balance_date,balance)
    raw_cash=write_raw("cash-flow",cash_date,cashflow)
    raw_f10=write_raw("f10-mainfinadata",summary_date,f10_rows) if f10_rows else None
    if raw_f10:
        f10_meta["raw_file"]=str(raw_f10.relative_to(ROOT))
        f10_meta["raw_sha256"]=sha(raw_f10)
    def index_rows(rows):
        out={}
        for r in rows:
            code=str(r.get("SECURITY_CODE") or r.get("SECUCODE") or "").strip().split(".")[0]
            if code:out[code]=r
        return out
    bmap=index_rows(balance);cmap=index_rows(cashflow);f10map=index_rows(f10_rows)
    output=[]
    filtered_not_current=0
    financial_sector_rows=0
    for r in summary:
        code=str(r.get("SECURITY_CODE","")).strip()
        if not code:continue
        if code not in spot_codes or str(r.get("SECURITY_TYPE",""))!="A股":
            filtered_not_current+=1
            continue
        industry_board=str(r.get("BOARD_NAME") or r.get("PUBLISHNAME") or "")
        is_financial=any(k in industry_board for k in ["银行","证券","保险","多元金融","非银金融"])
        if is_financial:financial_sector_rows+=1
        b=bmap.get(code,{})
        c=cmap.get(code,{})
        f10=f10map.get(code,{})
        assets=first_number(f10.get("TOTAL_ASSETS_PK"), b.get("TOTAL_ASSETS"))
        liabilities=first_number(f10.get("LIABILITY"), b.get("TOTAL_LIABILITIES"))
        debt=num(f10.get("DEBT_ASSET_RATIO"))
        if debt is None and assets and liabilities is not None:debt=liabilities/assets*100
        ocf=first_number(f10.get("NETCASH_OPERATE_PK"), c.get("NETCASH_OPERATE"))
        capex=num(c.get("CONSTRUCT_LONG_ASSET"))
        fcf=ocf-capex if ocf is not None and capex is not None and not is_financial else None
        output.append({
          "code":code,"name":r.get("SECURITY_NAME_ABBR",""),"industry_board":industry_board,"security_type":r.get("SECURITY_TYPE",""),
          "report_date":r.get("REPORTDATE") or r.get("REPORT_DATE") or summary_date,
          "notice_date":r.get("NOTICE_DATE") or r.get("EITIME") or "",
          "roe_weighted_pct":first_present(f10.get("ROEJQ"), r.get("WEIGHTAVG_ROE")),
          "roic_pct":first_present(f10.get("ROIC"), f10.get("ROIC_TTM")),
          "gross_margin_pct":first_present(f10.get("SALE_GPM"), r.get("XSMLL")),
          "eps_basic":r.get("BASIC_EPS",""),"book_value_per_share":r.get("BPS",""),
          "revenue_ytd":first_present(f10.get("TOTAL_OPERATE_INCOME"), r.get("TOTAL_OPERATE_INCOME")),
          "revenue_yoy_pct":first_present(f10.get("TOTAL_OPERATE_INCOMETZ"), r.get("YSTZ")),
          "parent_netprofit_ytd":first_present(f10.get("PARENTNETPROFIT"), r.get("PARENT_NETPROFIT")),
          "parent_netprofit_yoy_pct":first_present(f10.get("PARENTNETPROFITTZ"), r.get("SJLTZ")),
          "operating_cashflow_per_share":r.get("MGJYXJJE",""),
          "interest_coverage_ratio":f10.get("INTEREST_COVERAGE_RATIO",""),
          "interest_debt_ratio":f10.get("INTEREST_DEBT_RATIO",""),
          "capital_adequacy_pct":f10.get("NEWCAPITALADER",""),
          "npl_ratio_pct":f10.get("NONPERLOAN",""),
          "loan_provision_ratio_pct":f10.get("LOAN_PROVISION_RATIO",""),
          "net_interest_margin_pct":f10.get("NET_INTEREST_MARGIN",""),
          "total_assets":assets,"total_liabilities":liabilities,"debt_asset_ratio_pct":debt,
          "operating_cashflow_ytd":ocf,"capex_ytd":capex,"fcf_ytd":fcf,"fcf_comparable":not is_financial,
          "balance_report_date":b.get("REPORT_DATE",""),"cashflow_report_date":c.get("REPORT_DATE",""),
          "source":"Eastmoney Data Center RPT_LICO_FN_CPD + RPT_DMSK_FN_BALANCE/CASHFLOW + optional RPT_F10_FINANCE_MAINFINADATA",
          "source_url":"https://datacenter.eastmoney.com/"
        })
    if len(output)<1000:raise RuntimeError(f"joined financial snapshot too small: {len(output)}")
    fields=["code","name","industry_board","security_type","report_date","notice_date","roe_weighted_pct","roic_pct","gross_margin_pct","eps_basic","book_value_per_share",
      "revenue_ytd","revenue_yoy_pct","parent_netprofit_ytd","parent_netprofit_yoy_pct","operating_cashflow_per_share",
      "interest_coverage_ratio","interest_debt_ratio","capital_adequacy_pct","npl_ratio_pct","loan_provision_ratio_pct","net_interest_margin_pct",
      "total_assets","total_liabilities","debt_asset_ratio_pct","operating_cashflow_ytd","capex_ytd","fcf_ytd","fcf_comparable",
      "balance_report_date","cashflow_report_date","source","source_url"]
    target=OUT/"all-a-share-financial-quality-current.csv"
    tmp=OUT/"all-a-share-financial-quality-current.tmp.csv"
    with tmp.open("w",encoding="utf-8-sig",newline="") as f:
        w=csv.DictWriter(f,fieldnames=fields,extrasaction="ignore");w.writeheader();w.writerows(output)
    tmp.replace(target)
    def present(value):
        return value is not None and str(value).strip() != ""
    field_coverage = {}
    for field in fields:
        populated = sum(present(row.get(field)) for row in output)
        field_coverage[field] = {
            "non_null_count": populated,
            "missing_count": len(output) - populated,
            "coverage_ratio": round(populated / len(output), 6) if output else 0,
        }
    sector_metric_groups = {
        "banking": ["capital_adequacy_pct", "npl_ratio_pct", "loan_provision_ratio_pct", "net_interest_margin_pct"],
        "insurance": ["solvency_ratio_pct"],
        "industrial_debt": ["interest_coverage_ratio", "interest_debt_ratio", "net_debt"],
    }
    sector_specific_metric_coverage = {
        group: {
            "fields": names,
            "field_coverage": {name: field_coverage.get(name, {"non_null_count": 0, "coverage_ratio": 0}) for name in names},
            "status": "AVAILABLE" if names and all(field_coverage.get(name, {}).get("coverage_ratio", 0) > 0 for name in names) else "MISSING_OR_NOT_COLLECTED",
        }
        for group, names in sector_metric_groups.items()
    }
    critical_coverage_floor = {"roe_weighted_pct": 0.90, "roic_pct": 0.80, "revenue_yoy_pct": 0.90,
        "parent_netprofit_yoy_pct": 0.90, "debt_asset_ratio_pct": 0.90, "operating_cashflow_ytd": 0.90}
    core_coverage_ok = all(field_coverage.get(k, {}).get("coverage_ratio", 0) >= floor
                           for k, floor in critical_coverage_floor.items())
    sector_coverage_ok = all(v["status"] == "AVAILABLE" for v in sector_specific_metric_coverage.values())
    data_quality_status = "AUDITED_COVERAGE_MEETS_FLOOR" if core_coverage_ok and sector_coverage_ok else "PARTIAL_METRIC_COVERAGE"
    audit={"status":"OK","data_quality_status":data_quality_status,"coverage_floors":critical_coverage_floor,"generated_at_utc":now.isoformat(),"rows":len(output),
      "unique_codes":len({x["code"] for x in output}),"current_spot_universe":len(spot_codes),
      "filtered_not_current_or_non_a_share":filtered_not_current,"financial_sector_rows_fcf_not_comparable":financial_sector_rows,
      "summary":summary_meta,"balance":balance_meta,"cashflow":cash_meta,"f10_mainfinadata":f10_meta,
      "field_coverage":field_coverage,"sector_specific_metric_coverage":sector_specific_metric_coverage,
      "unavailable_metric_policy":{
        "roic_pct":"Only populated from the provider's direct ROIC/ROIC_TTM field; never inferred from ROE. Blank when source is unavailable.",
        "net_debt":"Not computed because interest-bearing debt and unrestricted cash are not yet separately mapped and reconciled.",
        "banking_metrics":"Capital adequacy, NPL, provision coverage and net interest margin remain blank unless the sector-specific source fields are verified.",
        "fcf_ytd":"Simplified YTD operating cash flow minus cash capex; not FCFF/FCFE. Financial institutions are marked non-comparable."
      },
      "raw_files":[{"path":str(x.relative_to(ROOT)),"sha256":sha(x)} for x in [raw_summary,raw_balance,raw_cash]+([raw_f10] if raw_f10 else [])],
      "output_file":str(target.relative_to(ROOT)),"output_sha256":sha(target),
      "limitations":["Latest-report cross-section only; not historical point-in-time financial data.",
        "Revenue, parent net profit, operating cash flow and capex are cumulative year-to-date amounts for the report period, not single-quarter values.",
        "FCF_YTD = NETCASH_OPERATE - CONSTRUCT_LONG_ASSET; this is a simplified cash FCF proxy, not enterprise FCFF/FCFE.",
        "ROIC is taken directly from F10 main-financial-indicator field ROIC when available; if the field is absent it remains blank and is never inferred from ROE.",
        "FCF is blank for banks, securities, insurers and diversified financials because operating cash flow minus capex is not comparable for financial institutions.",
        "Announcement date is kept separately; users must not use a report before its notice date in historical backtests."]}
    (OUT/"all-a-share-financial-quality-audit.json").write_text(json.dumps(audit,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(audit,ensure_ascii=False,indent=2),flush=True)

if __name__=="__main__":main()
