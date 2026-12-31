#!/usr/bin/env python3
import json, hashlib
from datetime import datetime, timezone
import requests

UA="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/132.0 Safari/537.36"
S=requests.Session(); S.headers.update({"User-Agent":UA,"Accept":"application/json, text/plain, */*"})

def inspect(name,url,params,referer):
    out={"name":name,"url":url,"params":params}
    try:
        r=S.get(url,params=params,headers={"Referer":referer},timeout=45)
        out.update({"http_status":r.status_code,"content_type":r.headers.get("content-type"),
                    "bytes":len(r.content),"response_sha256":hashlib.sha256(r.content).hexdigest()})
        r.raise_for_status()
        j=r.json()
        if isinstance(j,dict):
            out["top_keys"]=list(j.keys())
            rows=j.get("result") or j.get("data") or []
            if isinstance(rows,dict): rows=rows.get("data") or rows.get("result") or []
            out["row_container_type"]=type(rows).__name__
            out["rows_count"]=len(rows) if isinstance(rows,list) else None
            if isinstance(rows,list) and rows:
                x=rows[0]; out["first_row_type"]=type(x).__name__
                if isinstance(x,dict):
                    out["first_row_keys"]=list(x.keys())
                    out["first_row_data_type"]=type(x.get("data")).__name__
                    out["first_row_data"]=x.get("data") if isinstance(x.get("data"),list) else None
                    out["first_row"]=x
                elif isinstance(x,list):
                    out["first_row_len"]=len(x); out["first_row"]=x
        elif isinstance(j,list):
            out["top_type"]="list"; out["top_len"]=len(j)
            if j and isinstance(j[0],dict):
                out["first_block_keys"]=list(j[0].keys())
                data=j[0].get("data") or []
                out["block_data_len"]=len(data) if isinstance(data,list) else None
                if isinstance(data,list) and data:
                    out["first_item"]=data[0]
                    out["first_item_data"]=data[0].get("data") if isinstance(data[0],dict) else None
        else: out["top_type"]=type(j).__name__
    except Exception as e: out["error"]=repr(e)
    return out

def main():
    tests=[]
    tests.append(inspect("sse_queryMargin_bulk",
      "https://query.sse.com.cn/marketdata/tradedata/queryMargin.do",
      {"isPagination":"true","beginDate":"2010-03-31","endDate":"2026-12-30","tabType":"","stockCode":"",
       "pageHelp.pageSize":"5000","pageHelp.pageNo":"1","pageHelp.beginPage":"1","pageHelp.cacheSize":"1","pageHelp.endPage":"5"},
      "https://www.sse.com.cn/"))
    tests.append(inspect("sse_RZRQ_HZ_INFO",
      "https://query.sse.com.cn/commonSoaQuery.do",
      {"sqlId":"RZRQ_HZ_INFO","isPagination":"false"},
      "https://www.sse.com.cn/market/othersdata/margin/detail/"))
    for label,params in [
      ("szse_recent_tab1",{"SHOWTYPE":"JSON","CATALOGID":"1837_xxpl","TABKEY":"tab1","txtDate":"2026-12-30","tab1PAGENO":"1","random":"0.12345"}),
      ("szse_earliest_tab1",{"SHOWTYPE":"JSON","CATALOGID":"1837_xxpl","TABKEY":"tab1","txtDate":"2010-03-31","tab1PAGENO":"1","random":"0.23456"}),
      ("szse_no_date_tab1",{"SHOWTYPE":"JSON","CATALOGID":"1837_xxpl","TABKEY":"tab1","tab1PAGENO":"1","random":"0.34567"}),
      ("szse_recent_without_tabkey",{"SHOWTYPE":"JSON","CATALOGID":"1837_xxpl","txtDate":"2026-12-30","tab1PAGENO":"1","random":"0.45678"})
    ]:
      tests.append(inspect(label,"https://www.szse.cn/api/report/ShowReport/data",params,
        "https://www.szse.cn/disclosure/margin/object/index.html"))
    result={"generated_at_utc":datetime.now(timezone.utc).isoformat(),"tests":tests}
    print(json.dumps(result,ensure_ascii=False,indent=2))
    with open("/tmp/official-margin-api-probe.json","w",encoding="utf-8") as f:
        json.dump(result,f,ensure_ascii=False,indent=2)
if __name__=="__main__": main()
