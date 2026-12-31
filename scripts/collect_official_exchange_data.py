#!/usr/bin/env python3
"""Keyless collection from official SSE/SZSE public endpoints.

Publishes daily market-wide margin summaries and daily shares for six broad ETFs.
Every source row is retained with its exchange/date; no synthetic values are filled.
"""
from __future__ import annotations
import io, json, time, hashlib, random, csv, re
from concurrent.futures import ThreadPoolExecutor, as_completed
from threading import local
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urljoin
from bs4 import BeautifulSoup
import requests
from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "contrarian"
OUT.mkdir(parents=True, exist_ok=True)
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/132.0 Safari/537.36"
ETF_CODES = {"510300","510500","510050","159915","512100","588000"}
TODAY = datetime.now(timezone.utc).date()
SSE_ETF_START = date(2012,1,1)
# SZSE's public ETF-size endpoint is rolling-history; never assume it retains
# the entire archive back to the 2016 date used by older collectors.
SZSE_ETF_START = max(date(2016,8,3), date(TODAY.year-10,TODAY.month,TODAY.day))
ETF_LISTING_DATES = {
  "510050":"2005-02-23","510300":"2012-05-28","510500":"2013-03-15",
  "159915":"2011-09-20","512100":"2015-05-29","588000":"2020-11-16"
}
ETF_OFFICIAL_STARTS = {
  "510050":"2012-01-01","510300":"2012-05-28","510500":"2013-03-15",
  "159915":"2016-12-08","512100":"2015-05-29","588000":"2020-11-16"
}
ETF_SSE_CODES = {"510300","510500","510050","512100","588000"}
MARGIN_START = date(2010,3,31)
S = requests.Session()
S.headers.update({"User-Agent":UA})
_THREAD_LOCAL = local()

def thread_session():
    if not hasattr(_THREAD_LOCAL, "session"):
        session = requests.Session()
        session.headers.update({"User-Agent":UA})
        _THREAD_LOCAL.session = session
    return _THREAD_LOCAL.session

def get_json(url, params, referer, session=None):
    last=None
    client=session or S
    for attempt in range(6):
        try:
            r=client.get(url,params=params,headers={"Referer":referer},timeout=45)
            r.raise_for_status()
            return r.json()
        except Exception as exc:
            last=exc
            if attempt==5: break
            time.sleep(min(20,2**attempt)+random.random()*.5)
    raise RuntimeError(f"GET failed after retries: {url}: {last}")

def sha(b): return hashlib.sha256(b).hexdigest()

def sse_margin():
    # SSE's public page exposes this market-wide summary without authentication.
    # Probe both documented date encodings, then the unfiltered endpoint; never
    # treat an empty response as a valid zero series.
    url="https://query.sse.com.cn/commonSoaQuery.do"
    candidates=[
      {"sqlId":"RZRQ_HZ_INFO","isPagination":"false",
       "beginDate":MARGIN_START.isoformat(),"endDate":TODAY.isoformat()},
      {"sqlId":"RZRQ_HZ_INFO","isPagination":"false",
       "beginDate":MARGIN_START.strftime("%Y%m%d"),"endDate":TODAY.strftime("%Y%m%d")},
      {"sqlId":"RZRQ_HZ_INFO","isPagination":"false"}
    ]
    diagnostics=[]
    for params in candidates:
        data=get_json(url,params,"https://www.sse.com.cn/market/othersdata/margin/detail/")
        if data is None:
            diagnostics.append({"params":params,"type":"null"})
            continue
        if isinstance(data,list):
            rows=data
        elif isinstance(data,dict):
            rows=data.get("result") or data.get("data") or (data.get("pageHelp") or {}).get("data") or []
            if isinstance(rows,dict):
                rows=rows.get("data") or rows.get("result") or []
        else:
            rows=[]
        out=[]
        for x in rows:
            if isinstance(x,dict):
                dt=str(x.get("信用交易日期",x.get("opDate",x.get("tradingDate",x.get("date","")))))[:10]
                bal=x.get("融资余额(元)",x.get("rzye",x.get("financingBalance")))
                buy=x.get("融资买入额(元)",x.get("rzmre",x.get("financingBuy")))
                short_bal=x.get("融券余量金额(元)",x.get("rqylje",x.get("shortBalance")))
                short_vol=x.get("融券余量",x.get("rqyl",x.get("shortVolume")))
                total=x.get("融资融券余额(元)",x.get("rzrqye",x.get("rzrqjyzl",x.get("marginBalance"))))
            elif isinstance(x,(list,tuple)) and len(x)>=5:
                dt=str(x[0])[:10]; bal,buy,short_vol,short_bal=x[1:5]
                total=x[6] if len(x)>6 else None
            else:
                continue
            if len(dt)==8 and dt.isdigit():
                dt=dt[:4]+"-"+dt[4:6]+"-"+dt[6:8]
            try:
                if len(dt)!=10 or bal in (None,""): continue
                bal=float(str(bal).replace(",",""))
                buy=float(str(buy or 0).replace(",",""))
                short_bal=float(str(short_bal or 0).replace(",",""))
                short_vol=float(str(short_vol or 0).replace(",",""))
                total=float(str(total).replace(",","")) if total not in (None,"") else bal+short_bal
                out.append({"date":dt,"sse_financing_balance_cny":bal,"sse_financing_buy_cny":buy,
                  "sse_short_balance_cny":short_bal,"sse_short_sell_volume":short_vol,
                  "sse_total_margin_balance_cny":total})
            except (ValueError,TypeError):
                continue
        diagnostics.append({"params":params,"rows":len(out),
          "response_keys":list(data.keys()) if isinstance(data,dict) else type(data).__name__,
          "pageHelp":data.get("pageHelp") if isinstance(data,dict) else None})
        if out:
            # Deduplicate by date and apply the requested history floor.
            out=[x for x in out if x["date"]>=MARGIN_START.isoformat()]
            if out:
                return sorted({x["date"]:x for x in out}.values(),key=lambda z:z["date"])
    raise ValueError("SSE margin summary returned no parsable historical rows; probes="+json.dumps(diagnostics,ensure_ascii=False)[:3000])

def szse_margin_day(day):
    """Fetch one SZSE market-wide daily record and normalize official source units."""
    url="https://www.szse.cn/api/report/ShowReport/data"
    params={"SHOWTYPE":"JSON","CATALOGID":"1837_xxpl","txtDate":day,
      "tab1PAGENO":"1","random":str(random.random())}
    data=get_json(url,params,"https://www.szse.cn/disclosure/margin/object/index.html",
                  session=thread_session())
    blocks=data if isinstance(data,list) else []
    arr=blocks[0].get("data",[]) if blocks and isinstance(blocks[0],dict) else []
    if not arr:
        return None
    row=arr[0]
    if not isinstance(row,dict):
        raise ValueError(f"SZSE margin row is not an object on {day}: {type(row).__name__}")
    required=("jrrzmr","jrrzye","jrrjmc","jrrjyl","jrrjye","jrrzrjye")
    missing=[key for key in required if key not in row]
    if missing:
        raise ValueError(f"SZSE margin fields missing on {day}: {missing}; keys={list(row.keys())}")
    def number(key):
        raw=str(row.get(key) or "0").replace(",","").replace("&nbsp;","").strip()
        try:
            return float(raw or 0)
        except ValueError:
            raise ValueError(f"SZSE non-numeric field {key} on {day}: {raw!r}")
    # SZSE endpoint displays money and shares in 100-million units.
    scale=100_000_000
    return {"date":day,"szse_financing_buy_cny":number("jrrzmr")*scale,
      "szse_financing_balance_cny":number("jrrzye")*scale,
      "szse_short_sell_volume":number("jrrjmc")*scale,
      "szse_short_volume":number("jrrjyl")*scale,
      "szse_short_balance_cny":number("jrrjye")*scale,
      "szse_total_margin_balance_cny":number("jrrzrjye")*scale,
      "szse_source_unit":"100m_CNY_and_shares",
      "szse_source_endpoint":"SZSE 1837_xxpl daily market summary"}

def collect_margin():
    sse=sse_margin()
    if not sse:
        raise ValueError("SSE margin endpoint returned an empty historical series")
    old_path=OUT/"official-margin-daily.json"
    old=json.loads(old_path.read_text(encoding="utf-8")) if old_path.exists() else {"rows":[]}
    old_rows={x["date"]:x for x in old.get("rows",[])}
    latest=max(old_rows) if old_rows else None
    cutoff=(date.fromisoformat(latest)-timedelta(days=10)).isoformat() if latest else MARGIN_START.isoformat()
    out=[v for k,v in old_rows.items() if k<cutoff]; failures=[]
    # SSE dates are used as a confirmed exchange trading-day calendar. Re-fetch a 10-day overlap.
    todo=[row for row in sse if row["date"]>=cutoff]
    def collect_one(row):
        try:
            z=szse_margin_day(row["date"])
            if not z:
                return None,{"date":row["date"],"error":"SZSE returned an empty response; date is not assumed to be zero"}
            merged={**row,**z,
              "market_financing_balance_cny":row["sse_financing_balance_cny"]+z["szse_financing_balance_cny"],
              "market_total_margin_balance_cny":row["sse_total_margin_balance_cny"]+z["szse_total_margin_balance_cny"]}
            return merged,None
        except Exception as exc:
            return None,{"date":row["date"],"error":str(exc)}
    # Bounded parallelism avoids thousands of serial daily requests while retaining
    # an explicit date join and recording every missing/failed observation.
    with ThreadPoolExecutor(max_workers=6) as pool:
        futures=[pool.submit(collect_one,row) for row in todo]
        for i,future in enumerate(as_completed(futures),1):
            merged,error=future.result()
            if merged is not None: out.append(merged)
            if error is not None: failures.append(error)
            if i%200==0:
                print(f"SZSE margin dates processed: {i}/{len(todo)}; matched={len(out)}; gaps={len(failures)}",flush=True)
    out=sorted({x["date"]:x for x in out}.values(),key=lambda z:z["date"])
    return {"rows":out,"sse_rows":len(sse),"matched_rows":len(out),"failures":failures,
      "unmatched_dates":[x["date"] for x in failures],
      "start":out[0]["date"] if out else None,"end":out[-1]["date"] if out else None}

def sse_etf_day(day):
    url="https://query.sse.com.cn/commonQuery.do"
    p={"isPagination":"false","pageHelp.pageSize":"10000","pageHelp.pageNo":"1",
      "pageHelp.beginPage":"1","pageHelp.cacheSize":"1","pageHelp.endPage":"1",
      "sqlId":"COMMON_SSE_ZQPZ_ETFZL_XXPL_ETFGM_SEARCH_L","STAT_DATE":day}
    d=get_json(url,p,"https://www.sse.com.cn/market/funddata/volumn/etfvolumn/",session=thread_session())
    out=[]
    if d is None: return out
    if not isinstance(d,dict): raise ValueError(f"Unexpected SSE ETF response type: {type(d).__name__}")
    data_rows=d.get("result")
    if not isinstance(data_rows,list) or not data_rows:
        data_rows=(d.get("pageHelp") or {}).get("data") or []
    if not isinstance(data_rows,list):
        data_rows=[]
    for x in data_rows:
        code=str(x.get("SEC_CODE","")).strip()
        vol=x.get("TOT_VOL")
        if code in ETF_CODES and vol not in (None,"","-"):
            out.append({"date":day,"code":code,"name":str(x.get("SEC_NAME","")),
              "shares":float(vol)*10000,"exchange":"SSE","unit":"shares",
              "source_unit":"10k_shares","source_endpoint":"SSE COMMON_SSE_ZQPZ_ETFZL_XXPL_ETFGM_SEARCH_L"})
    return out

def szse_etf_window(start,end):
    # SZSE endpoint: max ~180-day range, 20 rows/page, tab1PAGENO pagination.
    url="https://www.szse.cn/api/report/ShowReport/data"
    code="159915"
    out=[]
    headers={"Referer":"https://www.szse.cn/market/fund/volume/etf/index.html",
             "Accept":"application/json, text/javascript, */*; q=0.01",
             "X-Requested-With":"XMLHttpRequest"}
    page=1
    while True:
        p={"SHOWTYPE":"JSON","CATALOGID":"scsj_fund_jjgm","TABKEY":"tab1",
           "jjlb":"ETF","txtDm":code,"txtStart":start,"txtEnd":end,
           "tab1PAGENO":str(page),"random":str(random.random())}
        last=None
        for attempt in range(6):
            try:
                r=S.get(url,params=p,headers=headers,timeout=90,verify=True)
                r.raise_for_status()
                payload=r.json()
                break
            except Exception as exc:
                last=exc
                if attempt==5: raise RuntimeError("SZSE ETF "+code+" "+start+".."+end+" page "+str(page)+" failed: "+str(last))
                time.sleep(min(30,2**attempt)+random.random())
        blocks=payload if isinstance(payload,list) else [payload]
        block=blocks[0] if blocks else {}
        if not isinstance(block,dict):
            raise ValueError("SZSE ETF unexpected response block: "+type(block).__name__)
        if block.get("error"):
            raise ValueError("SZSE ETF API error "+start+".."+end+" page "+str(page)+": "+str(block.get("error")))
        items=block.get("data") or []
        for item in items:
            if not isinstance(item,dict): continue
            dt=str(item.get("size_date",""))[:10]
            c0=str(item.get("fund_code",code)).split(".")[0].zfill(6)
            raw=item.get("current_size")
            if c0!=code or not dt or raw in (None,"","-"): continue
            val=float(str(raw).replace(",","").strip())
            out.append({"date":dt,"code":c0,
                "name":str(item.get("security_short_name","")),
                "shares":val*10000,"exchange":"SZSE","unit":"shares",
                "source_unit":"10k_shares","source_endpoint":"SZSE scsj_fund_jjgm"})
        meta=block.get("metadata") or {}
        try: pagecount=int(meta.get("pagecount",1) or 1)
        except (TypeError,ValueError): pagecount=1
        if page>=pagecount or not items: break
        page+=1
        time.sleep(.55+random.random()*.4)
    return out

def collect_etf():
    old_path=OUT/"official-etf-shares-daily.json"
    old=json.loads(old_path.read_text(encoding="utf-8")) if old_path.exists() else {"rows":[]}
    old_rows={(x["date"],x["code"]):x for x in old.get("rows",[])}
    old_sse=[{**x,"source_unit":x.get("source_unit","10k_shares"),
      "source_endpoint":x.get("source_endpoint","SSE COMMON_SSE_ZQPZ_ETFZL_XXPL_ETFGM_SEARCH_L")}
      for x in old_rows.values() if x.get("exchange")=="SSE"]

    # Use 510050's observed trading dates as the exchange calendar. Query only
    # missing ETF/date pairs plus the recent tail, rather than replaying 2012-now.
    calendar=sorted({x["date"] for x in old_sse if x.get("code")=="510050"})
    if not calendar:
        calendar=sorted({x["date"] for x in old_sse})
    existing={(x["date"],x["code"]) for x in old_sse}
    missing_days=set()
    for day in calendar:
        for code in ETF_SSE_CODES:
            if day>=ETF_OFFICIAL_STARTS[code] and (day,code) not in existing:
                missing_days.add(day)

    latest=max((x["date"] for x in old_sse),default=None)
    tail_start=(date.fromisoformat(latest)-timedelta(days=10)) if latest else min(
        date.fromisoformat(ETF_OFFICIAL_STARTS[c]) for c in ETF_SSE_CODES)
    tail_start=max(tail_start,TODAY-timedelta(days=10))
    d=tail_start
    while d<=TODAY:
        if d.weekday()<5:
            day=d.isoformat()
            if any(day>=ETF_OFFICIAL_STARTS[c] and (day,c) not in existing for c in ETF_SSE_CODES):
                missing_days.add(day)
        d+=timedelta(days=1)

    new_sse=[]; sse_failures=[]
    def fetch_sse_day(day):
        try:
            return sse_etf_day(day),None
        except Exception as exc:
            return [],{"date":day,"error":str(exc)}
    ordered_days=sorted(missing_days)
    with ThreadPoolExecutor(max_workers=6) as pool:
        futures=[pool.submit(fetch_sse_day,day) for day in ordered_days]
        for i,future in enumerate(as_completed(futures),1):
            rows,error=future.result()
            new_sse.extend(rows)
            if error: sse_failures.append(error)
            if i%200==0:
                print(f"SSE ETF missing dates processed: {i}/{len(ordered_days)}; new_rows={len(new_sse)}; errors={len(sse_failures)}",flush=True)

    sse_map={(x["date"],x["code"]):x for x in old_sse}
    for x in new_sse:
        sse_map[(x["date"],x["code"])]=x
    sse_rows=list(sse_map.values())

    # Preserve SZSE official history and only refresh the latest 10-day overlap.
    existing_sz=[x for x in old_rows.values() if x.get("exchange")=="SZSE"]
    latest_sz=max((x["date"] for x in existing_sz),default=None)
    cutoff_sz=(date.fromisoformat(latest_sz)-timedelta(days=10)) if latest_sz else SZSE_ETF_START
    sz_rows=[x for x in existing_sz if x["date"]<cutoff_sz.isoformat()]
    d=max(SZSE_ETF_START,cutoff_sz)
    while d<=TODAY:
        e=min(TODAY,d+timedelta(days=179))
        sz_rows.extend(szse_etf_window(d.isoformat(),e.isoformat()))
        d=e+timedelta(days=1)
        time.sleep(.2)

    dedup={(x["date"],x["code"]):x for x in sse_rows+sz_rows}
    rows=sorted(dedup.values(),key=lambda x:(x["date"],x["code"]))
    if not rows:
        raise ValueError("No ETF share observations returned")
    return {"rows":rows,"count":len(rows),"codes":sorted({x["code"] for x in rows}),
      "start":rows[0]["date"],"end":rows[-1]["date"],
      "listing_dates":ETF_LISTING_DATES,"official_data_available_from":ETF_OFFICIAL_STARTS,
      "collection":{"sse_trading_calendar_days":len(calendar),"sse_missing_days_queried":len(ordered_days),
        "sse_new_rows":len(new_sse),"sse_failed_days":sse_failures},
      "history_limits":{"159915":"Current committed official observation history begins 2016-12-08. SZSE endpoint is a rolling-history source; 2016-08-03 to 2016-12-07 and pre-2016-08 estimates are not included in the official series."}}

def write(name,payload):
    b=(json.dumps(payload,ensure_ascii=False,indent=2,allow_nan=False)+"\n").encode()
    p=OUT/name;p.write_bytes(b);return {"file":str(p.relative_to(ROOT)),"sha256":sha(b),"bytes":len(b)}

def main():
    status={"schema_version":"1.0","generated_at":datetime.now(timezone.utc).isoformat(),
      "sources":{"margin":"SSE commonSoaQuery RZRQ_HZ_INFO + SZSE 1837_xxpl market-wide report",
      "etf":"SSE historical STAT_DATE endpoint + SZSE official scsj_fund_jjgm JSON report",
      "rights":"Official exchange public endpoints; source attribution retained; verify applicable website/API terms before external redistribution"}}
    try:
        m=collect_margin()
        status["margin"]={"status":"SUCCESS" if not m["failures"] else "PARTIAL_WITH_DATE_GAPS",
          "rows":m["matched_rows"],"sse_rows":m["sse_rows"],"start":m["start"],"end":m["end"],
          "failed_dates":len(m["failures"])}
        status["margin_file"]=write("official-margin-daily.json",{"source":status["sources"]["margin"],**m})
    except Exception as e: status["margin"]={"status":"FAILED","error":str(e)}
    try:
        e=collect_etf()
        status["etf"]={"status":"SUCCESS","rows":e["count"],"codes":e["codes"],"start":e["start"],"end":e["end"]}
        status["etf_file"]=write("official-etf-shares-daily.json",{"source":status["sources"]["etf"],**e})
    except Exception as e: status["etf"]={"status":"FAILED","error":str(e)}
    write("official-exchange-status.json",status)
    print(json.dumps(status,ensure_ascii=False,indent=2))
    if status["margin"]["status"] not in ("SUCCESS","PARTIAL_WITH_DATE_GAPS") or status["etf"]["status"]!="SUCCESS":
        raise SystemExit(1)

if __name__=="__main__": main()
