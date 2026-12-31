#!/usr/bin/env python3
import json, time, hashlib, random
from datetime import datetime, timezone
import requests
UA="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/132.0 Safari/537.36"
S=requests.Session(); S.headers.update({"User-Agent":UA,"Accept":"application/json, text/plain, */*"})
def get_json(url,params,referer):
    last=None
    for attempt in range(4):
        try:
            r=S.get(url,params=params,headers={"Referer":referer},timeout=45); r.raise_for_status()
            return r.json(),r.content
        except Exception as e:
            last=e
            if attempt<3: time.sleep(1.5*(attempt+1))
    raise RuntimeError(str(last))
KEYS=("jrrzmr","jrrzye","jrrjmc","jrrjyl","jrrjye","jrrzrjye")
def norm(row): return [round(float(str(row[k]).replace(",","").strip()),2) for k in KEYS]
def main():
    sse,sse_raw=get_json("https://query.sse.com.cn/commonSoaQuery.do",{"sqlId":"RZRQ_HZ_INFO","isPagination":"false"},"https://www.sse.com.cn/market/othersdata/margin/detail/")
    rows=sse.get("result") or []
    if isinstance(rows,dict): rows=rows.get("data") or rows.get("result") or []
    dates=sorted({str(x.get("opDate",""))[:8] for x in rows if x.get("opDate")})
    dates=[f"{d[:4]}-{d[4:6]}-{d[6:8]}" for d in dates if len(d)==8 and d.isdigit()]
    bulk,bulk_raw=get_json("https://www.szse.cn/api/report/ShowReport/data",{"SHOWTYPE":"JSON","CATALOGID":"1837_xxpl","TABKEY":"tab1","tab1PAGENO":"1","random":str(random.random())},"https://www.szse.cn/disclosure/margin/object/index.html")
    if not isinstance(bulk,list) or not bulk or not isinstance(bulk[0].get("data"),list): raise ValueError("Unexpected SZSE bulk response")
    bulk_rows=bulk[0]["data"]; bulk_values=[norm(x) for x in bulk_rows]; n=len(dates)
    indices=sorted(set([0,1,n//8,n//4,n//2,3*n//4,7*n//8,n-2,n-1])); samples=[]
    for idx in indices:
        if idx<0 or idx>=n or idx>=len(bulk_rows): continue
        day=dates[idx]
        daily,_=get_json("https://www.szse.cn/api/report/ShowReport/data",{"SHOWTYPE":"JSON","CATALOGID":"1837_xxpl","txtDate":day,"tab1PAGENO":"1","random":str(random.random())},"https://www.szse.cn/disclosure/margin/object/index.html")
        if not isinstance(daily,list) or not daily or not daily[0].get("data"): raise ValueError(f"No daily SZSE record for {day}")
        daily_values=norm(daily[0]["data"][0]); asc=bulk_values[idx]; desc=bulk_values[len(bulk_values)-1-idx]
        positions=[k for k,row in enumerate(bulk_rows) if norm(row)==daily_values]; samples.append({"index":idx,"date":day,"daily":daily_values,"bulk_ascending":asc,"bulk_descending":desc,"ascending_match":asc==daily_values,"descending_match":desc==daily_values,"matching_bulk_positions":positions})
    result={"generated_at_utc":datetime.now(timezone.utc).isoformat(),"sse_rows":len(rows),"sse_unique_dates":n,"sse_first_date":dates[0] if dates else None,"sse_last_date":dates[-1] if dates else None,"szse_bulk_rows":len(bulk_rows),"sse_raw_sha256":hashlib.sha256(sse_raw).hexdigest(),"szse_bulk_raw_sha256":hashlib.sha256(bulk_raw).hexdigest(),"bulk_first":bulk_values[0] if bulk_values else None,"bulk_last":bulk_values[-1] if bulk_values else None,"bulk_row_keys":list(bulk_rows[0].keys()) if bulk_rows and isinstance(bulk_rows[0],dict) else None,"bulk_block_keys":list(bulk[0].keys()),"bulk_row_samples":{str(i):bulk_rows[i] for i in sorted(set([0,1,508,1017,2035,3052,3561,len(bulk_rows)-2,len(bulk_rows)-1])) if 0<=i<len(bulk_rows)},"sample_checks":samples,"ascending_matches":sum(x["ascending_match"] for x in samples),"descending_matches":sum(x["descending_match"] for x in samples),"sample_count":len(samples),"safe_to_align_ascending":len(samples)>=7 and all(x["ascending_match"] for x in samples) and n==len(bulk_rows),"safe_to_align_descending":len(samples)>=7 and all(x["descending_match"] for x in samples) and n==len(bulk_rows)}
    print(json.dumps(result,ensure_ascii=False,indent=2))
    with open("/tmp/szse-margin-bulk-alignment.json","w",encoding="utf-8") as f: json.dump(result,f,ensure_ascii=False,indent=2)
if __name__=="__main__": main()
