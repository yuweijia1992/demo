#!/usr/bin/env python3
"""Fetch a dated all-A-share valuation cross-section from Eastmoney Data Center.

Uses RPT_VALUEANALYSIS_DET filtered by trade date, avoiding Push2 quote endpoints
that may temporarily rate-limit GitHub-hosted runners. This is a current snapshot,
not a historical point-in-time panel.
"""
from __future__ import annotations
import csv, hashlib, json, time, urllib.parse, urllib.request
from datetime import datetime, timezone, timedelta
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/"data/a-share-valuation-v2"
RAW=OUT/"raw"
RAW.mkdir(parents=True,exist_ok=True)
ENDPOINT="https://datacenter-web.eastmoney.com/api/data/v1/get"
REFERER="https://data.eastmoney.com/gzfx/detail/"

def sha(p):
    h=hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda:f.read(1024*1024),b""):h.update(b)
    return h.hexdigest()

def request_page(day,page):
    params={
      "reportName":"RPT_VALUEANALYSIS_DET","columns":"ALL","quoteColumns":"",
      "pageSize":"5000","pageNumber":str(page),"sortColumns":"SECURITY_CODE",
      "sortTypes":"1","source":"WEB","client":"WEB",
      "filter":f"(TRADE_DATE='{day}')"
    }
    url=ENDPOINT+"?"+urllib.parse.urlencode(params)
    req=urllib.request.Request(url,headers={
      "User-Agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/132.0 Safari/537.36",
      "Accept":"application/json, text/plain, */*","Referer":REFERER,
      "Accept-Language":"zh-CN,zh;q=0.9"
    })
    with urllib.request.urlopen(req,timeout=25) as resp:
        payload=json.loads(resp.read().decode("utf-8"))
    result=payload.get("result")
    if not isinstance(result,dict): raise RuntimeError(f"missing result for {day}: {str(payload)[:300]}")
    data=result.get("data")
    if not isinstance(data,list): raise RuntimeError(f"missing result.data for {day}")
    return data,int(result.get("pages") or 1),int(result.get("count") or len(data))

def first(row,*keys):
    for k in keys:
        v=row.get(k)
        if v is not None and str(v).strip().lower() not in ("","none","nan","null"): return v
    return ""

def main():
    now=datetime.now(timezone.utc)
    diagnostics=[]; selected_day=None; raw_rows=[]
    # Try latest calendar day and preceding trading days; no inferred date.
    for back in range(0,11):
        day=(now.date()-timedelta(days=back)).isoformat()
        try:
            data,pages,count=request_page(day,1)
            if not data:
                diagnostics.append({"date":day,"status":"EMPTY","count":count}); continue
            raw_rows.extend(data)
            for page in range(2,pages+1):
                more,_,_=request_page(day,page); raw_rows.extend(more)
                time.sleep(.2)
            selected_day=day
            diagnostics.append({"date":day,"status":"OK","reported_count":count,"pages":pages,"rows":len(raw_rows)})
            break
        except Exception as exc:
            diagnostics.append({"date":day,"status":"ERROR","error":repr(exc)[:500]})
            time.sleep(.8)
    if not raw_rows or not selected_day: raise RuntimeError(f"no daily valuation cross-section returned: {diagnostics}")
    # Preserve the complete provider response, including fields not yet mapped.
    raw=RAW/"all-a-share-eastmoney-datacenter-raw.json"
    raw.write_text(json.dumps({"trade_date":selected_day,"retrieved_at_utc":now.isoformat(),"rows":raw_rows},ensure_ascii=False,indent=2),encoding="utf-8")
    rows=[]; seen=set()
    for r in raw_rows:
        code=str(first(r,"SECURITY_CODE","SECURITYCODE")).strip()
        if not code or code in seen: continue
        seen.add(code)
        rows.append({
          "code":code,"name":first(r,"SECURITY_NAME_ABBR","SECURITY_NAME","SECURITYNAME"),
          "as_of_date":selected_day,"retrieved_at_utc":now.isoformat(),
          "price":first(r,"CLOSE_PRICE","NEW_PRICE"),
          "change_pct":first(r,"CHANGE_RATE","CHANGE_RATE_PCT"),
          "pe_ttm":first(r,"PE_TTM"),"pe_lyr":first(r,"PE_LYR"),
          "pb":first(r,"PB_MRQ","PB_LF"),"ps_ttm":first(r,"PS_TTM"),
          "turnover":first(r,"TURNOVER_RATE"),"total_mv":first(r,"TOTAL_MARKET_CAP"),
          "float_mv":first(r,"NOTLIMITED_MARKETCAP_A","CIRCULATING_MARKET_CAP"),
          "volume":first(r,"TRADE_AMOUNT","VOLUME"),"amount":first(r,"TRADE_MONEY","AMOUNT"),
          "pe_field":"PE_TTM","pb_field":"PB_MRQ",
          "source":"Eastmoney Data Center RPT_VALUEANALYSIS_DET",
          "source_url":"https://data.eastmoney.com/gzfx/detail/"
        })
    if len(rows)<1000: raise RuntimeError(f"Suspiciously small A-share cross-section: {len(rows)} rows; refusing to overwrite last-good snapshot.")
    fields=["code","name","as_of_date","retrieved_at_utc","price","change_pct","pe_ttm","pe_lyr","pb","ps_ttm",
      "turnover","total_mv","float_mv","volume","amount","pe_field","pb_field","source","source_url"]
    target=OUT/"all-a-share-current-snapshot.csv"
    tmp=OUT/"all-a-share-current-snapshot.tmp.csv"
    with tmp.open("w",encoding="utf-8-sig",newline="") as f:
        w=csv.DictWriter(f,fieldnames=fields,extrasaction="ignore");w.writeheader();w.writerows(rows)
    tmp.replace(target)
    audit={"status":"OK","source":"Eastmoney Data Center RPT_VALUEANALYSIS_DET",
      "source_url":"https://data.eastmoney.com/gzfx/detail/","retrieved_at_utc":now.isoformat(),
      "as_of_date":selected_day,"rows":len(rows),"unique_codes":len(seen),
      "duplicate_codes":len(raw_rows)-len(seen),"provider_rows":len(raw_rows),
      "date_attempts":diagnostics,"raw_file":str(raw.relative_to(ROOT)),"raw_sha256":sha(raw),
      "output_file":str(target.relative_to(ROOT)),"output_sha256":sha(target),
      "limitations":["这是当日横截面快照，不是历史估值序列或公告时点(PIT)数据库。",
        "PE_TTM/PB_MRQ/PS_TTM严格沿用数据源字段；亏损/无效值保持空或来源原值。",
        "市值单位及个别辅助字段沿用数据源原始单位；未确认单位的字段只作展示前需复核。",
        "仅当有效证券数不少于1000时才替换最后成功快照；抓取失败或结果异常不会覆盖旧文件。"]}
    (OUT/"all-a-share-snapshot-audit.json").write_text(json.dumps(audit,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(audit,ensure_ascii=False,indent=2),flush=True)

if __name__=="__main__":main()
