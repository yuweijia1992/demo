#!/usr/bin/env python3
"""Refresh the auditable RMB monthly matrix for Investment Lab V2.5.\n\n2026-12-08: add explicit identity encoding for FRED and robust FRED fallback audit.\n2026-12-08: rerun after enabling rebase-safe commit in monthly workflow.\n2026-12-08: final retry after resolving concurrent push race.

Canonical return series:
- CSI 300 price and total-return index levels from a public copy that documents
  the official CSIndex 000300 / H00300 sources.
- S&P 500 total-return index (^SP500TR) from a monthly dividend-adjusted series.
- World Bank Pink Sheet gold monthly average USD/oz.
- Federal Reserve G.5 monthly-average EXCHUS (CNY per USD).
- FRED macro indicators, sampled at the final observation in each month.

No interpolation, forward-fill or missing-as-zero is permitted. Incomplete latest
months remain marked partial and their monthly return is blank.
"""
from __future__ import annotations
import csv, io, json, math, time, hashlib, re, statistics, xml.etree.ElementTree as ET
from calendar import monthrange
from datetime import date, datetime, timezone, timedelta
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.parse import urlencode

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "investment-monthly.csv"
MANIFEST = ROOT / "data" / "investment-monthly-manifest.json"
HEADERS = [
    "date",
    "csi300_price_index_cny","csi300_price_return_pct",
    "csi300_total_return_index_cny","csi300_total_return_pct","csi300_period_status",
    "sp500_total_return_index_usd","sp500_total_return_pct","sp500_total_return_cny_pct",
    "gold_usd_oz","gold_cny_per_oz_monthly_avg","gold_cny_return_pct",
    "usd_cny","usd_cny_change_pct",
    "hang_seng_total_return_index_hkd","hang_seng_total_return_pct","hang_seng_total_return_cny_pct",
    "hang_seng_etf_2800_total_return_index_hkd","hang_seng_etf_2800_total_return_hkd_pct","hang_seng_etf_2800_total_return_cny_pct","hkd_per_usd",
    "cn_dividend_etf_510880_adj_total_return_index_cny","cn_dividend_etf_510880_total_return_cny_pct",
    "china_bond_wealth_index_cny","china_bond_wealth_return_cny_pct",
    "cny_cash_index_h11025","cash_etf_511990_adj_total_return_index_cny","cash_etf_511990_total_return_cny_pct","china_treasury_etf_511010_adj_total_return_index_cny","china_treasury_etf_511010_total_return_cny_pct",
    "us_treasury_7_10y_total_return_index_usd","us_treasury_7_10y_total_return_pct","us_treasury_7_10y_total_return_cny_pct",
    "cny_cash_rate_pct","cny_cash_return_pct","us_tbill_1m_return_pct","us_tbill_1m_return_cny_pct",
    "china_cpi_index_2015_100","china_cpi_oecd_index_2015_100","china_cpi_un_mbs_index_raw","china_cpi_mom_pct","china_cpi_yoy_pct","us_cpi_index","us_cpi_yoy_pct",
    "dgs10_pct","dfii10_pct","dxy_index","vix_index","brent_usd_bbl","fedfunds_pct","china10y_pct",
    "portfolio_return_cny_pct",
    "sp500_shiller_total_return_pct","sp500_shiller_cpi_index",
    "us_agg_etf_total_return_usd_pct","us_agg_etf_total_return_cny_pct",
    "us_ief_7_10y_etf_total_return_usd_pct","us_ief_7_10y_etf_total_return_cny_pct",
    "us_shy_1_3y_etf_total_return_usd_pct","us_shy_1_3y_etf_total_return_cny_pct",
    "fxi_china_largecap_etf_total_return_usd_pct","fxi_china_largecap_etf_total_return_cny_pct",
    "efa_developed_markets_etf_total_return_usd_pct","efa_developed_markets_etf_total_return_cny_pct",
    "eem_emerging_markets_etf_total_return_usd_pct","eem_emerging_markets_etf_total_return_cny_pct"
]
# EXCHUS is the Federal Reserve's monthly-average Chinese yuan per U.S. dollar rate.
# Daily FRED macro series are represented by the final available observation in each month.
FRED_MAP = {
    "EXHKUS":"hkd_per_usd",
    "DGS10":"dgs10_pct","DFII10":"dfii10_pct","DTWEXBGS":"dxy_index",
    "VIXCLS":"vix_index","CPIAUCSL":"us_cpi_index","FEDFUNDS":"fedfunds_pct",
    "DCOILBRENTEU":"brent_usd_bbl","CHNCPIALLMINMEI":"china_cpi_oecd_index_2015_100"
}
URLS = {
    "csi_index_levels":"https://raw.githubusercontent.com/dongzhaohe321418-lab/csi300-spmo-index/main/output/performance/index_levels.csv",
    "sp500tr":"https://raw.githubusercontent.com/vanexymx/sp500-historical-analysis/main/data/SP500TR_monthly.json",
    "gold":"https://raw.githubusercontent.com/datasets/gold-prices/main/data/monthly.csv",
    "shiller":"https://firenum.com/data/shiller-monthly.csv",
    "exchange_rates_monthly":"https://raw.githubusercontent.com/datasets/exchange-rates/main/data/monthly.csv",
    "yahoo_etf_monthly_returns":"https://raw.githubusercontent.com/HerdingAI/stock-price-returns/main/output/monthly_returns_by_ticker.csv"
}
USER_AGENT="InvestmentLabMonthlyData/2.5 (research; source attribution in manifest)"
ETF_RETURN_FIELDS={
    "AGG":("us_agg_etf_total_return_usd_pct","us_agg_etf_total_return_cny_pct"),
    "IEF":("us_ief_7_10y_etf_total_return_usd_pct","us_ief_7_10y_etf_total_return_cny_pct"),
    "SHY":("us_shy_1_3y_etf_total_return_usd_pct","us_shy_1_3y_etf_total_return_cny_pct"),
    "FXI":("fxi_china_largecap_etf_total_return_usd_pct","fxi_china_largecap_etf_total_return_cny_pct"),
    "EFA":("efa_developed_markets_etf_total_return_usd_pct","efa_developed_markets_etf_total_return_cny_pct"),
    "EEM":("eem_emerging_markets_etf_total_return_usd_pct","eem_emerging_markets_etf_total_return_cny_pct"),
}
TODAY=date.today()

def fetch(url:str,timeout:int=50)->str:
    req=Request(url,headers={"User-Agent":USER_AGENT,"Accept-Encoding":"identity"})
    with urlopen(req,timeout=timeout) as res:
        return res.read().decode("utf-8-sig")

def num(value):
    try:
        x=float(value)
        return x if math.isfinite(x) else None
    except (TypeError,ValueError):
        return None

def prev_month(month:str)->str:
    y,m=map(int,month.split("-"))
    return f"{y-1:04d}-12" if m==1 else f"{y:04d}-{m-1:02d}"

def target_months():
    # Only include completed calendar months; partial latest-source observations are
    # still included in the source columns but not converted into full-month returns.
    y,m=TODAY.year,TODAY.month-1
    if m==0:y,m=y-1,12
    start=2006*12
    stop=y*12+(m-1)
    return [f"{n//12:04d}-{n%12+1:02d}" for n in range(start,stop+1)]

def read_existing():
    out={}
    if DATA.exists():
        with DATA.open("r",encoding="utf-8-sig",newline="") as fh:
            for r in csv.DictReader(fh):
                month=str(r.get("date",""))[:7]
                if len(month)==7:
                    out[month]={k:(v or "") for k,v in r.items()}
                    out[month]["date"]=month
    return out

def ensure_rows(rows):
    # A hidden Dec-2005 row is retained only as a predecessor for Jan-2006
    # FX/asset return calculations; it is never written into the matrix output.
    months=[prev_month(target_months()[0])]+target_months()
    for month in months:
        item=rows.setdefault(month,{})
        for field in HEADERS:item.setdefault(field,"")
        item["date"]=month
    keep=set(months)
    return {m:r for m,r in rows.items() if m in keep}

def load_csi_index_levels(rows):
    """Load monthly last-observation levels for CSI 300 price and H00300 total return."""
    text=fetch(URLS["csi_index_levels"])
    monthly={}
    for r in csv.DictReader(io.StringIO(text)):
        dt=r.get("Date","")
        if len(dt)<10:continue
        month=dt[:7]
        p,tr=num(r.get("CSI300")),num(r.get("CSI300_TR"))
        if p is None or tr is None:continue
        monthly[month]={"date":dt,"price":p,"total_return":tr}
    if not monthly:raise RuntimeError("CSI index-level CSV contains no valid observations")
    for month in rows:
        obs=monthly.get(month)
        if not obs:continue
        item=rows[month]
        item["csi300_price_index_cny"]=f'{obs["price"]:.8f}'
        item["csi300_total_return_index_cny"]=f'{obs["total_return"]:.8f}'
        item["csi300_period_status"]="complete"
    last_month=max(monthly)
    last=monthly[last_month]
    try: day=int(last["date"][8:10])
    except (ValueError,TypeError):day=0
    # A latest-source observation well before calendar month-end is partial.
    if day and day<20 and last_month in rows:
        rows[last_month]["csi300_period_status"]="partial_source_cutoff"
        rows[last_month]["csi300_price_return_pct"]=""
        rows[last_month]["csi300_total_return_pct"]=""
    # Calculate monthly returns from the raw source map, including Dec-2005 as a
    # calculation-only predecessor for Jan-2006. Do not require that predecessor
    # to appear as a matrix row.
    for month,item in rows.items():
        prev=monthly.get(prev_month(month));cur=monthly.get(month)
        if not cur or not prev or item.get("csi300_period_status")=="partial_source_cutoff":
            item["csi300_price_return_pct"]=""
            item["csi300_total_return_pct"]=""
            continue
        item["csi300_price_return_pct"]=f'{(cur["price"]/prev["price"]-1)*100:.8f}'
        item["csi300_total_return_pct"]=f'{(cur["total_return"]/prev["total_return"]-1)*100:.8f}'
    return {"monthly_observations":len(monthly),"latest_observation":last["date"],
            "last_source_month":last_month,"price_return_months":sum(bool(x.get("csi300_price_return_pct")) for x in rows.values()),
            "total_return_months":sum(bool(x.get("csi300_total_return_pct")) for x in rows.values())}

def load_sp500_total_return(rows):
    """Load ^SP500TR adjusted monthly total-return index and derive monthly USD returns."""
    payload=json.loads(fetch(URLS["sp500tr"]))
    months=payload.get("months",[]);levels=payload.get("close",[])
    source={m:num(v) for m,v in zip(months,levels) if num(v) is not None and num(v)>0}
    if not source:raise RuntimeError("S&P 500 total-return source is empty")
    for month,item in rows.items():
        level=source.get(month);prior=source.get(prev_month(month))
        if level is not None:item["sp500_total_return_index_usd"]=f"{level:.8f}"
        if level is not None and prior is not None and prior>0:
            item["sp500_total_return_pct"]=f"{(level/prior-1)*100:.8f}"
    return {"monthly_index_observations":len(source),"coverage_start":min(source),"coverage_end":max(source)}

def load_gold_monthly(rows):
    """Load World Bank Pink Sheet monthly average gold price in USD/troy oz."""
    source={}
    for r in csv.DictReader(io.StringIO(fetch(URLS["gold"]))):
        month=(r.get("Date") or "")[:7];price=num(r.get("Price"))
        if len(month)==7 and price is not None and price>0:source[month]=price
    if not source:raise RuntimeError("World Bank gold monthly source is empty")
    for month,item in rows.items():
        v=source.get(month)
        if v is not None:item["gold_usd_oz"]=f"{v:.8f}"
    return {"monthly_observations":len(source),"coverage_start":min(source),"coverage_end":max(source)}

def load_yahoo_etf_monthly_returns(rows):
    """Load auto-adjusted ETF total returns (fraction) from the Yahoo data panel."""
    counts={ticker:0 for ticker in ETF_RETURN_FIELDS}
    text=fetch(URLS["yahoo_etf_monthly_returns"],timeout=90)
    for r in csv.DictReader(io.StringIO(text)):
        ticker=(r.get("ticker") or "").upper()
        month=(r.get("date") or "")[:7]
        value=num(r.get("monthly_return"))
        if ticker not in ETF_RETURN_FIELDS or month not in rows or value is None:
            continue
        usd_field,_=ETF_RETURN_FIELDS[ticker]
        rows[month][usd_field]=f"{value*100:.8f}"
        counts[ticker]+=1
    return {"ticker_months":counts,"source":"Yahoo Finance monthly auto-adjusted ETF total returns via HerdingAI dataset"}

def load_shiller_validation(rows):
    """Keep Shiller/Firenum total returns as an independent validation column."""
    count=0
    for r in csv.DictReader(io.StringIO(fetch(URLS["shiller"]))):
        try:month=f'{int(r["year"]):04d}-{int(r["month"]):02d}'
        except (KeyError,ValueError):continue
        ret,cpi=num(r.get("nominalReturn")),num(r.get("cpi"))
        if month not in rows:continue
        if ret is not None:rows[month]["sp500_shiller_total_return_pct"]=f"{ret*100:.8f}"
        if cpi is not None:rows[month]["sp500_shiller_cpi_index"]=f"{cpi:.8f}"
        if ret is not None:count+=1
    return {"observations":count,"role":"independent_cross_check_not_primary_series"}

def load_monthly_fx(rows):
    """Load monthly-average CNY per USD, including Dec-2005 predecessor, from the archived Fed G.5 panel."""
    source={}
    for r in csv.DictReader(io.StringIO(fetch(URLS["exchange_rates_monthly"],timeout=90))):
        if (r.get("Country") or "").strip()!="China":continue
        dt=r.get("Date") or ""
        value=num(r.get("Exchange rate"))
        if len(dt)>=7 and value is not None and value>0:source[dt[:7]]=value
    if not source:raise RuntimeError("monthly USD/CNY archive contains no China observations")
    for month in rows:
        if month in source:rows[month]["usd_cny"]=f"{source[month]:.8f}"
    return {"months":len(source),"coverage_start":min(source),"coverage_end":max(source),
            "source":"datasets/exchange-rates monthly.csv; China, CNY per USD; Fed G.5 monthly average"}
    
def load_cash_h11025(rows):
    """Official CSI money-market fund total-return index; historical values are backfilled to its base date."""
    source={}
    headers={"User-Agent":USER_AGENT,"Referer":"https://www.csindex.com.cn/","X-Requested-With":"XMLHttpRequest","Accept":"application/json, text/javascript, */*; q=0.01"}
    windows=[("20051230","20151231"),("20160101",TODAY.strftime("%Y%m%d"))]
    # The broad query has historically omitted a six-month patch in late-2016/early-2017.
    # Retry each month separately; retain only actual official daily observations.
    windows += [(f"{y}{m:02d}01",f"{y}{m:02d}{monthrange(y,m)[1]:02d}") for y,m in
                [(2016,10),(2016,11),(2016,12),(2017,1),(2017,2),(2017,3)]]
    for start,end in windows:
        url=f"https://www.csindex.com.cn/csindex-home/perf/index-perf?indexCode=H11025&startDate={start}&endDate={end}"
        req=Request(url,headers=headers)
        payload=json.loads(urlopen(req,timeout=90).read().decode("utf-8-sig"))
        items=payload.get("data",[])
        if isinstance(items,dict):items=items.get("data",[])
        for item in items:
            if isinstance(item,dict):
                dt=item.get("tradeDate") or item.get("date") or item.get("日期") or ""
                level=num(item.get("close") or item.get("收盘"))
            elif isinstance(item,(list,tuple)) and len(item)>9:
                dt=item[0];level=num(item[9])
            else:continue
            digits=str(dt).replace("-","").replace("/","")[:8]
            if len(digits)!=8 or level is None or level<=0:continue
            month=digits[:4]+"-"+digits[4:6]
            if month not in source or digits>source[month][0]:source[month]=(digits,level)
    if not source:raise RuntimeError("CSIndex H11025 API returned no valid daily levels")
    for month,item in rows.items():
        if month in source:item["cny_cash_index_h11025"]=f"{source[month][1]:.8f}"
    # H11025 official factsheet: base date 2005-12-30, base value 1000; predecessor only.
    first=prev_month(target_months()[0])
    if first in rows and first not in source:rows[first]["cny_cash_index_h11025"]="1000.00000000"
    for month,item in rows.items():
        prior=rows.get(prev_month(month),{})
        cur=num(item.get("cny_cash_index_h11025"));prev=num(prior.get("cny_cash_index_h11025"))
        # 2016-09 monthly level change is retained as an audit candidate, but
        # excluded from usable cash returns until official daily coverage is obtained.
        item["cny_cash_return_pct"]=(f"{(cur/prev-1)*100:.8f}"
            if month!="2016-09" and cur is not None and prev is not None and prev>0 else "")
    return {"months":len(source),"coverage_start":min(source),"coverage_end":max(source),
            "source":"CSIndex H11025 official daily total-return index; base 2005-12-30; published 2016-08-31"}


def load_yahoo_511990_cash_etf(rows):
    """Independent investable money-market ETF proxy; validation only, never spliced into H11025."""
    period2=int(datetime(TODAY.year,TODAY.month,TODAY.day).timestamp())+86400
    url=("https://query1.finance.yahoo.com/v8/finance/chart/511990.SS"
         f"?period1=1356998400&period2={period2}&interval=1d&events=div%2Csplits")
    payload=json.loads(fetch(url,timeout=90))
    result=(payload.get("chart") or {}).get("result") or []
    if not result:raise RuntimeError("Yahoo Finance returned no 511990.SS chart data")
    item=result[0];timestamps=item.get("timestamp") or []
    adj=((item.get("indicators") or {}).get("adjclose") or [{}])[0].get("adjclose") or []
    monthly={}
    for ts,value in zip(timestamps,adj):
        level=num(value)
        if level is None or level<=0:continue
        dt=datetime.utcfromtimestamp(ts).strftime("%Y-%m-%d");month=dt[:7]
        if month not in monthly or dt>monthly[month][0]:monthly[month]=(dt,level)
    if not monthly:raise RuntimeError("Yahoo 511990.SS adjusted-close series is empty")
    for month,row in rows.items():
        if month in monthly:row["cash_etf_511990_adj_total_return_index_cny"]=f"{monthly[month][1]:.8f}"
    for month,row in rows.items():
        prev=rows.get(prev_month(month),{})
        cur=num(row.get("cash_etf_511990_adj_total_return_index_cny"))
        old=num(prev.get("cash_etf_511990_adj_total_return_index_cny"))
        row["cash_etf_511990_total_return_cny_pct"]=f"{(cur/old-1)*100:.8f}" if cur is not None and old is not None and old>0 else ""
    return {"ticker":"511990.SS","months":len(monthly),"coverage_start":min(monthly),"coverage_end":max(monthly),
            "source":"Yahoo Finance adjusted close; Huabao Tianyi money-market ETF; independent investable ETF proxy for cross-check only, not H11025"}

def load_yahoo_511010(rows):
    """CNY government-bond ETF proxy using Yahoo auto-adjusted daily close (dividends/splits adjusted)."""
    period2=int(datetime(TODAY.year,TODAY.month,TODAY.day).timestamp())+86400
    url=("https://query1.finance.yahoo.com/v8/finance/chart/511010.SS"
         f"?period1=1362441600&period2={period2}&interval=1d&events=div%2Csplits")
    payload=json.loads(fetch(url,timeout=90))
    result=(payload.get("chart") or {}).get("result") or []
    if not result:raise RuntimeError("Yahoo Finance returned no 511010.SS chart data")
    item=result[0];timestamps=item.get("timestamp") or []
    adj=((item.get("indicators") or {}).get("adjclose") or [{}])[0].get("adjclose") or []
    monthly={}
    for ts,value in zip(timestamps,adj):
        level=num(value)
        if level is None or level<=0:continue
        dt=datetime.utcfromtimestamp(ts).strftime("%Y-%m-%d");month=dt[:7]
        if month not in monthly or dt>monthly[month][0]:monthly[month]=(dt,level)
    if not monthly:raise RuntimeError("Yahoo 511010.SS adjusted-close series is empty")
    for month,row in rows.items():
        if month in monthly:row["china_treasury_etf_511010_adj_total_return_index_cny"]=f"{monthly[month][1]:.8f}"
    for month,row in rows.items():
        prev=rows.get(prev_month(month),{})
        cur=num(row.get("china_treasury_etf_511010_adj_total_return_index_cny"))
        old=num(prev.get("china_treasury_etf_511010_adj_total_return_index_cny"))
        row["china_treasury_etf_511010_total_return_cny_pct"]=f"{(cur/old-1)*100:.8f}" if cur is not None and old is not None and old>0 else ""
    return {"ticker":"511010.SS","months":len(monthly),"coverage_start":min(monthly),"coverage_end":max(monthly),
            "source":"Yahoo Finance adjusted close; CNY-listed 5-year China government bond ETF; ETF proxy, not ChinaBond wealth index"}

def load_yahoo_510880_dividend_etf(rows):
    """SSE Dividend ETF 510880.SS adjusted-close total-return proxy, CNY."""
    period2=int(datetime(TODAY.year,TODAY.month,TODAY.day).timestamp())+86400
    url=("https://query1.finance.yahoo.com/v8/finance/chart/510880.SS"
         f"?period1=915148800&period2={period2}&interval=1d&events=div%2Csplits")
    payload=json.loads(fetch(url,timeout=90))
    result=(payload.get("chart") or {}).get("result") or []
    if not result:raise RuntimeError("Yahoo Finance returned no 510880.SS chart data")
    item=result[0];timestamps=item.get("timestamp") or []
    adj=((item.get("indicators") or {}).get("adjclose") or [{}])[0].get("adjclose") or []
    monthly={}
    for ts,value in zip(timestamps,adj):
        level=num(value)
        if level is None or level<=0:continue
        dt=datetime.utcfromtimestamp(ts).strftime("%Y-%m-%d");month=dt[:7]
        if month not in monthly or dt>monthly[month][0]:monthly[month]=(dt,level)
    if not monthly:raise RuntimeError("Yahoo 510880.SS adjusted-close series is empty")
    for month,row in rows.items():
        if month in monthly:row["cn_dividend_etf_510880_adj_total_return_index_cny"]=f"{monthly[month][1]:.8f}"
    for month,row in rows.items():
        prev=rows.get(prev_month(month),{})
        cur=num(row.get("cn_dividend_etf_510880_adj_total_return_index_cny"))
        old=num(prev.get("cn_dividend_etf_510880_adj_total_return_index_cny"))
        row["cn_dividend_etf_510880_total_return_cny_pct"]=f"{(cur/old-1)*100:.8f}" if cur is not None and old is not None and old>0 else ""
    return {"ticker":"510880.SS","months":len(monthly),"coverage_start":min(monthly),"coverage_end":max(monthly),
            "source":"Yahoo Finance adjusted close; SSE Dividend ETF 510880; CNY ETF proxy, not official dividend index TRI"}

def load_hsi_2800_proxy(rows):
    """Tracker Fund of Hong Kong (2800.HK) adjusted-close proxy for HSI dividends reinvested."""
    period2=int(datetime(TODAY.year,TODAY.month,TODAY.day).timestamp())+86400
    url=("https://query1.finance.yahoo.com/v8/finance/chart/2800.HK"
         f"?period1=915148800&period2={period2}&interval=1d&events=div%2Csplits")
    payload=json.loads(fetch(url,timeout=90))
    result=(payload.get("chart") or {}).get("result") or []
    if not result:raise RuntimeError("Yahoo Finance returned no 2800.HK chart data")
    item=result[0];timestamps=item.get("timestamp") or []
    adj=((item.get("indicators") or {}).get("adjclose") or [{}])[0].get("adjclose") or []
    monthly={}
    for ts,value in zip(timestamps,adj):
        level=num(value)
        if level is None or level<=0:continue
        dt=datetime.utcfromtimestamp(ts).strftime("%Y-%m-%d");month=dt[:7]
        if month not in monthly or dt>monthly[month][0]:monthly[month]=(dt,level)
    if not monthly:raise RuntimeError("Yahoo 2800.HK adjusted-close series is empty")
    for month,row in rows.items():
        if month in monthly:row["hang_seng_etf_2800_total_return_index_hkd"]=f"{monthly[month][1]:.8f}"
    for month,row in rows.items():
        prev=rows.get(prev_month(month),{})
        cur=num(row.get("hang_seng_etf_2800_total_return_index_hkd"))
        old=num(prev.get("hang_seng_etf_2800_total_return_index_hkd"))
        row["hang_seng_etf_2800_total_return_hkd_pct"]=f"{(cur/old-1)*100:.8f}" if cur is not None and old is not None and old>0 else ""
        hret=num(row.get("hang_seng_etf_2800_total_return_hkd_pct"))
        hkfx=num(row.get("hkd_per_usd"));phkfx=num(prev.get("hkd_per_usd"))
        usd=num(row.get("usd_cny"));pusd=num(prev.get("usd_cny"))
        if hret is not None and hkfx is not None and phkfx is not None and phkfx>0 and usd is not None and pusd is not None and pusd>0:
            row["hang_seng_etf_2800_total_return_cny_pct"]=f"{((1+hret/100)*(usd/pusd)*(phkfx/hkfx)-1)*100:.8f}"
        else:row["hang_seng_etf_2800_total_return_cny_pct"]=""
    return {"ticker":"2800.HK","months":len(monthly),"coverage_start":min(monthly),"coverage_end":max(monthly),
            "source":"Yahoo Finance adjusted close; Tracker Fund of Hong Kong; HKD total-return ETF proxy, not official Hang Seng TRI"}

def load_chinabond_wealth(rows):
    """Official ChinaBond Aggregate Wealth (Total Value) index CBA00201 via ChinaBond public index endpoint."""
    params={"indexid":"2c90818811afed8d0111c0c672b31578","qxlxt":"00","ltcslx":"","zslxt":"CFZS","zslxt1":"CFZS","lx":"1","locale":"zh_CN"}
    url="https://yield.chinabond.com.cn/cbweb-mn/indices/singleIndexQueryResult"
    headers={"User-Agent":USER_AGENT,"Referer":"https://yield.chinabond.com.cn/cbweb-mn/indices/single_index_query?locale=zh_CN","Accept":"application/json, text/plain, */*","Content-Type":"application/x-www-form-urlencoded; charset=UTF-8"}
    req=Request(url,data=urlencode(params).encode("utf-8"),headers=headers,method="POST")
    payload=json.loads(urlopen(req,timeout=120).read().decode("utf-8-sig"))
    key="CFZS_00";series=payload.get(key)
    if not isinstance(series,dict) or not series:raise RuntimeError(f"ChinaBond CBA00201 endpoint missing {key}; keys={list(payload)[:10]}")
    monthly={}
    for stamp,value in series.items():
        level=num(value)
        if level is None or level<=0:continue
        try:dt=datetime.fromtimestamp(float(stamp)/1000,timezone.utc).astimezone(timezone(timedelta(hours=8))).strftime("%Y-%m-%d")
        except Exception:continue
        month=dt[:7]
        if month not in monthly or dt>monthly[month][0]:monthly[month]=(dt,level)
    if not monthly:raise RuntimeError("ChinaBond CBA00201 response contained no valid daily index levels")
    for month,row in rows.items():
        if month in monthly:row["china_bond_wealth_index_cny"]=f"{monthly[month][1]:.8f}"
    for month,row in rows.items():
        prev=rows.get(prev_month(month),{});cur=num(row.get("china_bond_wealth_index_cny"));old=num(prev.get("china_bond_wealth_index_cny"))
        row["china_bond_wealth_return_cny_pct"]=f"{(cur/old-1)*100:.8f}" if cur is not None and old is not None and old>0 else ""
    return {"index_code":"CBA00201","index_name":"中债-综合财富（总值）指数","months":len(monthly),"coverage_start":min(monthly),"coverage_end":max(monthly),
            "source":"ChinaBond official CFZS_00 daily total-wealth index, sampled at final trading day each month"}

def load_un_mbs_cpi(rows):
    """Fetch China all-items monthly CPI from UN Statistics Division MBS web service."""
    endpoint = "https://unstats.un.org/UNSD/mbs/api/wsMbsServices.asmx"
    body = f'''<?xml version="1.0" encoding="utf-8"?>
<soap:Envelope xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xmlns:xsd="http://www.w3.org/2001/XMLSchema" xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/">
  <soap:Body><GetDataSeriesXML xmlns="http://unstats.un.org/unsd/mbs">
    <sid>5001</sid><cid>156</cid><yearfrom>2006</yearfrom><yearto>{TODAY.year}</yearto><p>M</p>
  </GetDataSeriesXML></soap:Body>
</soap:Envelope>'''.encode("utf-8")
    req = Request(endpoint, data=body, headers={
        "User-Agent": USER_AGENT,
        "Content-Type": "text/xml; charset=utf-8",
        "SOAPAction": '"http://unstats.un.org/unsd/mbs/GetDataSeriesXML"'
    }, method="POST")
    raw = urlopen(req, timeout=120).read()
    raw_dir = ROOT / "data/index-pit/cn"
    raw_dir.mkdir(parents=True, exist_ok=True)
    raw_path = raw_dir / "china-cpi-un-mbs-response.xml"
    raw_path.write_bytes(raw)
    outer = ET.fromstring(raw)
    result = next((e for e in outer.iter() if e.tag.split("}")[-1] == "GetDataSeriesXMLResult"), None)
    if result is None:
        raise RuntimeError("UN MBS response missing GetDataSeriesXMLResult")
    inner_text = (result.text or "").strip()
    if inner_text.startswith("<"):
        inner = ET.fromstring(inner_text)
    elif list(result):
        inner = result
    else:
        raise RuntimeError(f"UN MBS returned no inner XML: {inner_text[:250]}")
    month_names = {"JAN":1,"FEB":2,"MAR":3,"APR":4,"MAY":5,"JUN":6,"JUL":7,"AUG":8,"SEP":9,"OCT":10,"NOV":11,"DEC":12}
    monthly, sample_fields = {}, []
    date_codes = {"1":1,"2":2,"3":3,"4":4,"5":5,"6":6,"7":7,"8":8,"9":9,"A":10,"B":11,"C":12}
    footnote_breaks = []
    for node in inner.iter():
        if node.tag.split("}")[-1].lower() != "mbsdataseries":
            continue
        children = [c for c in list(node)]
        fields = {c.tag.split("}")[-1].strip().lower(): (c.text or "").strip() for c in children}
        if not sample_fields:
            sample_fields = sorted(fields)
        if fields.get("countrycode") and fields.get("countrycode") != "156":
            continue
        year = fields.get("periodyr", "")
        date_code = fields.get("datecode", "").upper()
        if not year.isdigit() or not date_code.startswith("M"):
            continue
        month_num = date_codes.get(date_code[1:])
        if month_num is None:
            continue
        month = f"{int(year):04d}-{month_num:02d}"
        value = num(fields.get("data"))
        if value is not None and value > 0:
            monthly[month] = value
        if "708" in (fields.get("footnoteref") or ""):
            footnote_breaks.append(month)
    if not monthly:
        structure=[]
        for node in inner.iter():
            children=list(node)
            if children:
                structure.append({"tag":node.tag.split("}")[-1],"children":[c.tag.split("}")[-1] for c in children[:12]],"text":(node.text or "").strip()[:160]})
            if len(structure)>=12:break
        preview=raw.decode("utf-8","replace")[:3000]
        raise RuntimeError(f"UN MBS parser found no monthly rows; sample_fields={sample_fields}; structure={structure}; raw_preview={preview}")
    for month, value in monthly.items():
        if month in rows:
            rows[month]["china_cpi_un_mbs_index_raw"] = f"{value:.8f}"
    return {
        "series_code":"5001", "country_m49":"156", "months":len(monthly),
        "coverage_start":min(monthly), "coverage_end":max(monthly),
        "raw_response_file":"data/index-pit/cn/china-cpi-un-mbs-response.xml",
        "raw_response_sha256":hashlib.sha256(raw).hexdigest(),
        "sample_fields":sample_fields, "series_break_footnote_months":footnote_breaks,
        "source":"UN Statistics Division Monthly Bulletin of Statistics; China all-items CPI monthly index"
    }

def derive_china_cpi(rows):
    """Use OECD/FRED CPI through its last month and validate UN MBS as an extension."""
    oecd = {m:num(r.get("china_cpi_oecd_index_2015_100")) for m,r in rows.items() if num(r.get("china_cpi_oecd_index_2015_100")) is not None}
    un = {m:num(r.get("china_cpi_un_mbs_index_raw")) for m,r in rows.items() if num(r.get("china_cpi_un_mbs_index_raw")) is not None}
    if not oecd:
        raise RuntimeError("No OECD/FRED monthly China CPI observations")
    composite = dict(oecd)
    overlap = sorted(set(oecd) & set(un))
    scale = None
    spread = None
    extension_status = "OECD_ONLY_NO_VALIDATED_UN_EXTENSION"
    if len(overlap) >= 12:
        ratios = [oecd[m]/un[m] for m in overlap if un[m] and oecd[m]]
        recent = ratios[-12:]
        scale = statistics.median(recent)
        spread = (max(recent)-min(recent))/scale if scale else 1
        if spread <= 0.015:
            cutoff = max(oecd)
            for month,value in un.items():
                if month > cutoff:
                    composite[month] = value * scale
            extension_status = "PASS_CROSSCHECK_AND_SPLICE"
        else:
            cutoff = max(oecd)
            extension_status = "UN_EXTENSION_REJECTED_SCALE_UNSTABLE"
    else:
        cutoff = max(oecd)
    for month,row in rows.items():
        current = composite.get(month)
        previous = composite.get(prev_month(month))
        prior_year = composite.get(f"{int(month[:4])-1:04d}-{month[5:7]}")
        row["china_cpi_index_2015_100"] = f"{current:.8f}" if current is not None else ""
        row["china_cpi_mom_pct"] = f"{(current/previous-1)*100:.8f}" if current is not None and previous else ""
        row["china_cpi_yoy_pct"] = f"{(current/prior_year-1)*100:.8f}" if current is not None and prior_year else ""
    return {
        "status":extension_status, "composite_months":len(composite),
        "coverage_start":min(composite), "coverage_end":max(composite),
        "oecd_months":len(oecd), "un_mbs_months":len(un), "overlap_months":len(overlap),
        "splice_scale_oecd_over_un_mbs":scale, "recent_12m_relative_scale_range":spread,
        "oecd_cutoff":cutoff,
        "policy":"OECD/FRED monthly CPI is used through its final observation. UN MBS extends the series only if the latest 12 overlapping months have a stable level ratio with relative range <=1.5%. No interpolation or forward-fill."
    }

def load_fred(rows):
    """Fetch FRED macro series in one wide CSV request, with bounded individual fallbacks."""
    import urllib.error
    from urllib.parse import quote

    results = {}
    series_ids = list(FRED_MAP)
    start_date = "2005-12-01"
    end_date = TODAY.strftime("%Y-%m-%d")
    batch_url = (
        "https://fred.stlouisfed.org/graph/fredgraph.csv"
        f"?id={quote(','.join(series_ids))}&cosd={start_date}&coed={end_date}"
    )
    parsed_by_id = {sid: {} for sid in series_ids}
    batch_error = None
    try:
        payload = fetch(batch_url, timeout=120)
        reader = csv.DictReader(io.StringIO(payload))
        for record in reader:
            dt = record.get("observation_date") or record.get("DATE") or record.get("date") or ""
            if len(dt) < 7:
                continue
            for sid in series_ids:
                value = num(record.get(sid))
                if value is not None:
                    parsed_by_id[sid][dt[:7]] = value
        if not any(parsed_by_id.values()):
            raise RuntimeError("FRED multi-series CSV returned no parseable observations")
    except Exception as exc:
        batch_error = f"{type(exc).__name__}: {exc}"

    # If the combined endpoint is unavailable or omits a series, retry that
    # series individually. Never forward-fill and never replace missing values.
    for sid in series_ids:
        if not parsed_by_id[sid]:
            url = (
                "https://fred.stlouisfed.org/graph/fredgraph.csv"
                f"?id={sid}&cosd={start_date}&coed={end_date}"
            )
            last_error = None
            # Macro indicators are supplementary, not portfolio-return inputs.
            # Keep fallback bounded so a slow FRED endpoint cannot consume the
            # entire workflow budget; missing series remain missing and audited.
            for attempt in range(2):
                try:
                    payload = fetch(url, timeout=30)
                    for record in csv.DictReader(io.StringIO(payload)):
                        dt = record.get("observation_date") or record.get("DATE") or record.get("date") or ""
                        value = num(record.get(sid))
                        if len(dt) >= 7 and value is not None:
                            parsed_by_id[sid][dt[:7]] = value
                    if parsed_by_id[sid]:
                        last_error = None
                        break
                    last_error = "No parseable observations"
                except Exception as exc:
                    last_error = f"{type(exc).__name__}: {exc}"
                time.sleep(2 ** attempt)
            if last_error:
                results[sid] = {
                    "months": 0, "start": None, "end": None,
                    "status": "FAIL", "error": last_error,
                    "batch_error": batch_error,
                }
                continue

        parsed = parsed_by_id[sid]
        field = FRED_MAP[sid]
        for month, value in parsed.items():
            if month in rows:
                rows[month][field] = f"{value:.8f}"
        results[sid] = {
            "months": len(parsed),
            "start": min(parsed) if parsed else None,
            "end": max(parsed) if parsed else None,
            "status": "PASS" if parsed else "FAIL",
            "method": "multi_series_csv" if not batch_error else "individual_fallback",
            "batch_error": batch_error,
        }
    return {
        "series": results,
        "batch_request_url": batch_url,
        "batch_error": batch_error,
        "successful_series": sum(1 for x in results.values() if x.get("status") == "PASS"),
        "expected_series": len(series_ids),
    }

def derive_rmb_returns(rows):
    for month,item in rows.items():
        prior=rows.get(prev_month(month),{})
        fx=num(item.get("usd_cny"));pfx=num(prior.get("usd_cny"))
        sp=num(item.get("sp500_total_return_pct"))
        gold=num(item.get("gold_usd_oz"));pgold=num(prior.get("gold_usd_oz"))
        if fx is not None and pfx is not None and pfx>0:
            item["usd_cny_change_pct"]=f"{(fx/pfx-1)*100:.8f}"
        if sp is not None and fx is not None and pfx is not None and pfx>0:
            item["sp500_total_return_cny_pct"]=f"{((1+sp/100)*(fx/pfx)-1)*100:.8f}"
        else:
            item["sp500_total_return_cny_pct"]=""
        if gold is not None and pgold is not None and pgold>0 and fx is not None and pfx is not None and pfx>0:
            curr=gold*fx;prev=pgold*pfx
            item["gold_cny_per_oz_monthly_avg"]=f"{curr:.8f}"
            item["gold_cny_return_pct"]=f"{(curr/prev-1)*100:.8f}"
        else:
            item["gold_cny_per_oz_monthly_avg"]=f"{gold*fx:.8f}" if gold is not None and fx is not None else ""
            item["gold_cny_return_pct"]=""
        for usd_field,cny_field in ETF_RETURN_FIELDS.values():
            r_usd=num(item.get(usd_field))
            if r_usd is not None and fx is not None and pfx is not None and pfx>0:
                item[cny_field]=f"{((1+r_usd/100)*(fx/pfx)-1)*100:.8f}"
            else:
                item[cny_field]=""
        # Portfolio return is never manufactured from component proxies.
        item.setdefault("portfolio_return_cny_pct","")

def audit_h11025_daily_2016():
    """Preserve official H11025 daily observations using separate month-sized API windows."""
    import hashlib
    outdir=ROOT/"data"/"index-pit"/"cn"
    outdir.mkdir(parents=True,exist_ok=True)
    raw_path=outdir/"h11025-2016-08_10-daily.csv"
    audit_path=outdir/"h11025-2016-08_10-audit.json"
    headers={"User-Agent":USER_AGENT,"Referer":"https://www.csindex.com.cn/",
             "X-Requested-With":"XMLHttpRequest","Accept":"application/json, text/javascript, */*; q=0.01"}
    windows=[("20160801","20160831"),("20160901","20160930"),("20161001","20161031")]
    parsed=[]
    query_urls=[]
    for start,end in windows:
        url=f"https://www.csindex.com.cn/csindex-home/perf/index-perf?indexCode=H11025&startDate={start}&endDate={end}"
        query_urls.append(url)
        payload=json.loads(urlopen(Request(url,headers=headers),timeout=90).read().decode("utf-8-sig"))
        items=payload.get("data",[])
        if isinstance(items,dict): items=items.get("data",[])
        for item in items:
            if isinstance(item,dict):
                dt=item.get("tradeDate") or item.get("date") or item.get("日期") or ""
                level=num(item.get("close") or item.get("收盘"))
                pub=item.get("publishDate") or item.get("publish_date") or item.get("发布日期") or ""
                ret=num(item.get("changePct") or item.get("change_pct") or item.get("涨跌幅"))
            elif isinstance(item,(list,tuple)) and len(item)>9:
                dt=item[0]; level=num(item[9]); pub=""; ret=None
            else: continue
            digits=str(dt).replace("-","").replace("/","")[:8]
            if len(digits)==8 and level is not None and level>0:
                parsed.append({"trade_date":digits,"publication_date":str(pub),"index_level":level,
                               "source_daily_return_pct":ret,"query_start":start,"query_end":end})
    parsed.sort(key=lambda x:x["trade_date"])
    if not parsed: raise RuntimeError("H11025 month-window audit returned no parseable official observations")
    with raw_path.open("w",encoding="utf-8",newline="") as fh:
        fields=["trade_date","publication_date","index_level","source_daily_return_pct","query_start","query_end"]
        w=csv.DictWriter(fh,fieldnames=fields); w.writeheader(); w.writerows(parsed)
    bydate={}
    for x in parsed: bydate.setdefault(x["trade_date"],[]).append(x)
    unique=[{"date":d,"level":arr[-1]["index_level"]} for d,arr in sorted(bydate.items())]
    daily=[{"date":b["date"],"return_pct":(b["level"]/a["level"]-1)*100}
           for a,b in zip(unique,unique[1:])]
    month_levels={}
    for x in unique: month_levels[x["date"][:6]]=x["level"]
    month_ret={}; months=sorted(month_levels)
    for a,b in zip(months,months[1:]):
        if int(b[:4])*12+int(b[4:6])==int(a[:4])*12+int(a[4:6])+1:
            month_ret[b]=(month_levels[b]/month_levels[a]-1)*100
    matrix_return=None
    if DATA.exists():
        with DATA.open("r",encoding="utf-8-sig",newline="") as fh:
            for row in csv.DictReader(fh):
                if row.get("date")=="2016-09":
                    matrix_return=num(row.get("cny_cash_return_pct")); break
    derived_sep=month_ret.get("201609")
    comparison={"derived_official_daily_month_return_pct":derived_sep,
                "existing_monthly_matrix_return_pct":matrix_return,
                "difference_percentage_points":(derived_sep-matrix_return) if derived_sep is not None and matrix_return is not None else None}
    duplicates={d:len(v) for d,v in bydate.items() if len(v)>1}
    audit={"index_code":"H11025","query_urls":query_urls,"query_windows":windows,
      "retrieved_at":datetime.utcnow().replace(microsecond=0).isoformat()+"Z",
      "raw_file":str(raw_path.relative_to(ROOT)),
      "raw_sha256":hashlib.sha256(raw_path.read_bytes()).hexdigest(),
      "raw_rows_including_duplicates":len(parsed),"unique_trade_dates":len(unique),
      "coverage_start":unique[0]["date"],"coverage_end":unique[-1]["date"],
      "month_row_counts":{m:sum(1 for x in unique if x["date"].startswith(m)) for m in ("201608","201609","201610")},
      "duplicate_dates":duplicates,"daily_return_observations":len(daily),
      "max_daily_return_pct":max((x["return_pct"] for x in daily),default=None),
      "min_daily_return_pct":min((x["return_pct"] for x in daily),default=None),
      "largest_absolute_daily_moves":sorted(daily,key=lambda x:abs(x["return_pct"]),reverse=True)[:10],
      "month_end_levels":month_levels,"derived_monthly_returns_pct":month_ret,
      "derived_2016_09_return_pct":derived_sep,"2016_09_comparison":comparison,
      "publication_date_field_available":any(x["publication_date"] for x in parsed),
      "publication_date_note":"Only populated when returned by official endpoint; blank is not inferred.",
      "interpretation":"Three month-sized official API queries are retained separately in the raw rows. Duplicate rows are preserved; derived levels use the last returned row per date. No interpolation, zero-fill, winsorization or ETF splicing."}
    audit_path.write_text(json.dumps(audit,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    return {"raw_file":str(raw_path.relative_to(ROOT)),"audit_file":str(audit_path.relative_to(ROOT)),
      "raw_sha256":audit["raw_sha256"],"rows":len(parsed),"unique_dates":len(unique),
      "month_row_counts":audit["month_row_counts"],
      "derived_2016_09_return_pct":derived_sep,"matrix_2016_09_return_pct":matrix_return,
      "duplicate_dates":len(duplicates)}

def build_manifest(rows,source_stats,errors):
    manifest={}
    if MANIFEST.exists():
        try:manifest=json.loads(MANIFEST.read_text(encoding="utf-8"))
        except json.JSONDecodeError:manifest={}
    coverage={}
    for field in HEADERS[1:]:
        valid=[m for m in sorted(rows) if num(rows[m].get(field)) is not None]
        coverage[field]={"count":len(valid),"start":valid[0] if valid else None,
                         "end":valid[-1] if valid else None}
    manifest.update({
        "dataset_version":"2.5.0",
        "generated_at":datetime.utcnow().replace(microsecond=0).isoformat()+"Z",
        "dataset_file":"data/investment-monthly.csv","frequency":"monthly",
        "row_count":len(rows),"date_start":min(rows),"date_end":max(rows),
        "coverage":coverage,
        "coverage_audit":{k:v for k,v in coverage.items() if k in ["csi300_price_return_pct","csi300_total_return_pct","sp500_total_return_cny_pct","gold_cny_return_pct","usd_cny","hang_seng_total_return_pct","hang_seng_etf_2800_total_return_cny_pct","china_bond_wealth_return_cny_pct","cny_cash_return_pct","portfolio_return_cny_pct","efa_developed_markets_etf_total_return_cny_pct","eem_emerging_markets_etf_total_return_cny_pct","china_treasury_etf_511010_total_return_cny_pct","hkd_per_usd","us_ief_7_10y_etf_total_return_cny_pct","china_cpi_index_2015_100","china_cpi_mom_pct","china_cpi_yoy_pct"]},
        "refresh_sources":source_stats,"refresh_errors":errors,
        "portfolio_return_ready":False,
        "matrix_policy":[
            "No forward-fill and no missing-as-zero.",
            "Price returns and total returns remain separate.",
            "EFA is a developed-markets ex-US/Canada ETF proxy; EEM is an emerging-markets ETF proxy. Both are Yahoo auto-adjusted ETF total-return proxies, not official MSCI net/gross index returns.",
            "EEM country holdings include China and Taiwan; do not add EEM to A-share/HK exposures without country/issuer overlap review.",
            "USD/CNY uses the Federal Reserve G.5 monthly average EXCHUS series via the archived datasets/exchange-rates monthly panel.",
            "HKD/CNY conversion uses Federal Reserve G.5 monthly-average EXHKUS (HKD per USD) and USD/CNY: (1+rHKD)*(USD/CNY_t/USD/CNY_prev)*(HKDUSD_prev/HKDUSD_t)-1.",
            "CNY cash proxy uses official CSIndex H11025 money-market fund total-return index; base date 2005-12-30, publication date 2016-08-31; pre-publication history is backfilled.",
            "US intermediate Treasury exposure has a 7-10y IEF ETF total-return proxy from Yahoo auto-adjusted data; it is investable and includes fund fee/tracking effects, but is not an official 7-10y Treasury index. Keep the official-index field blank until licensed/free auditable monthly levels are obtained.",
            "China government-bond investable proxy uses Yahoo auto-adjusted 511010.SS ETF close; CNY denominated, starts 2013; separate from official ChinaBond wealth index.",
            "China CPI real-return deflator uses monthly OECD/FRED CPI (2015=100) and a UN MBS extension only after a 12-month overlap scale-stability check; CPI month-on-month and year-on-year changes are derived from the joined index levels.",
            "USD asset CNY return=(1+rUSD)*(FX_t/FX_t-1)-1.",
            "Gold CNY monthly-average valuation=Gold USD monthly average*USD/CNY monthly average; it is an approximation.",
            "Official HSI gross TRI (HSIDV) remains separate from 2800.HK adjusted ETF proxy; 2800.HK includes fund fees and tracking difference.",
            "ChinaBond CBA00201 is the official aggregate total-wealth index; confirm vendor terms before redistributing source observations.",
            "Do not calculate a full 52/28/10/10 portfolio return while official HSI TRI or approved regional weights are missing."
        ]
    })
    manifest["series"]=[{"field":f,**coverage[f]} for f in HEADERS[1:]]
    manifest["gaps"]=[g for g in manifest.get("gaps",[]) if coverage.get(g.get("field"),{}).get("count",0)==0]
    for gap in manifest["gaps"]:
        if gap.get("field")=="us_treasury_7_10y_total_return_pct":
            proxy=coverage.get("us_ief_7_10y_etf_total_return_cny_pct",{})
            gap["proxy_field"]="us_ief_7_10y_etf_total_return_cny_pct"
            gap["proxy_count"]=proxy.get("count",0)
            gap["proxy_start"]=proxy.get("start")
            gap["proxy_end"]=proxy.get("end")
            gap["reason"]="Official 7-10y Treasury index monthly history is not yet available in this matrix; an IEF 7-10y investable ETF total-return proxy is separately available and must not be relabeled as the official index."
    sources=manifest.get("sources",[])
    if not any("HerdingAI" in str(x.get("source","")) for x in sources):
        sources.append({
            "series":[v[0] for v in ETF_RETURN_FIELDS.values()]+[v[1] for v in ETF_RETURN_FIELDS.values()],
            "name":"Auto-adjusted total-return ETF monthly proxy panel",
            "source":"Yahoo Finance via HerdingAI stock-price-returns dataset",
            "url":"https://github.com/HerdingAI/stock-price-returns",
            "data_url":"https://github.com/HerdingAI/stock-price-returns/blob/main/output/monthly_returns_by_ticker.csv",
            "source_sha":"ee6594efc62cff087fb23cad748c5f114029cbe8",
            "coverage_start":"2006-01","coverage_end":"2026-07",
            "method":"Monthly auto-adjusted ETF returns from Yahoo Finance; CNY conversion=(1+rUSD)*(EXCHUS_t/EXCHUS_t-1)-1.",
            "caveat":"AGG/IEF/SHY/FXI are investable ETF proxies, not official ChinaBond or Hang Seng total-return indices. The repository code is MIT but market data remains subject to Yahoo Finance terms."
        })
    if not any("CHNCPIALLMINMEI" in str(x.get("series",[])) for x in sources):
        sources.append({"series":["china_cpi_oecd_index_2015_100"],"name":"China monthly CPI (OECD via FRED)","source":"OECD Main Economic Indicators via FRED","url":"https://fred.stlouisfed.org/series/CHNCPIALLMINMEI","data_url":"https://fred.stlouisfed.org/data/CHNCPIALLMINMEI","method":"Monthly not-seasonally-adjusted CPI index, 2015=100; used through the latest published observation and cross-checked against UN MBS.","caveat":"OECD source series currently ends 2025-04; the later extension is sourced separately from UN MBS and is scaled only after overlap QA."})
    if not any("UN MBS" in str(x.get("source","")) for x in sources):
        sources.append({"series":["china_cpi_un_mbs_index_raw"],"name":"China monthly all-items CPI index","source":"UN Statistics Division Monthly Bulletin of Statistics","url":"https://unstats.un.org/unsd/mbs/app/DataView.aspx?cid=156&p=M&tid=6&yearfrom=2006&yearto=2026","data_url":"https://unstats.un.org/UNSD/mbs/api/wsMbsServices.asmx","method":"MBS web service series 5001, country M49 156; monthly observations; used only after scale validation against OECD/FRED overlap.","caveat":"UN MBS compiles official national-source statistics and notes revisions/breaks; raw XML and SHA256 are preserved under data/index-pit/cn."})
    if not any("H11025" in str(x.get("name","")) for x in sources):
        sources.append({"series":["cny_cash_index_h11025","cny_cash_return_pct"],"name":"中证货币基金指数 H11025","source":"中证指数有限公司","url":"https://www.csindex.com.cn/","data_url":"https://www.csindex.com.cn/csindex-home/perf/index-perf?indexCode=H11025","factsheet":"https://oss-ch.csindex.com.cn/static/html/csindex/public/uploads/indices/detail/files/zh_CN/H11025factsheet.pdf","method":"每日官方全收益指数水平取月末值；月收益=本月末指数/上月末指数-1","caveat":"指数发布日期2016-08-31，基日2005-12-30；发布日期前属于回溯历史，不等于当时可投资的实时指数产品。"})
    if not any("CBA00201" in str(x.get("name","")) for x in sources):
        sources.append({"series":["china_bond_wealth_index_cny","china_bond_wealth_return_cny_pct"],"name":"中债-综合财富（总值）指数 CBA00201","source":"中债金融估值中心 / 中国债券信息网","url":"https://yield.chinabond.com.cn/cbweb-mn/indices/single_index_query?locale=zh_CN","data_url":"https://yield.chinabond.com.cn/cbweb-mn/indices/singleIndexQueryResult","method":"官方CFZS_00日度财富指数水平取每月最后交易日；月收益=本月末/上月末-1","caveat":"指数数据再分发和作为业绩基准使用受中债授权条款约束；须核实许可。"});
    if not any("2800.HK" in str(x.get("name","")) for x in sources):
        sources.append({"series":["hang_seng_etf_2800_total_return_index_hkd","hang_seng_etf_2800_total_return_hkd_pct","hang_seng_etf_2800_total_return_cny_pct"],"name":"Tracker Fund of Hong Kong 2800.HK","source":"Yahoo Finance adjusted close","url":"https://finance.yahoo.com/quote/2800.HK/history/","method":"月末adjusted close构造含分红再投资ETF回报，再按HKD/CNY换算","caveat":"可投资ETF代理，不是恒生官方HSIDV总股息累计指数；包含基金费用、跟踪误差及Yahoo数据源风险。"});
    if not any("510880.SS" in str(x.get("name","")) for x in sources):
        sources.append({"series":["cn_dividend_etf_510880_adj_total_return_index_cny","cn_dividend_etf_510880_total_return_cny_pct"],"name":"上证红利ETF 510880","source":"Yahoo Finance adjusted close","url":"https://finance.yahoo.com/quote/510880.SS/history/","method":"月末auto-adjusted close构造含分红再投资ETF回报","caveat":"可投资ETF代理，不是中证红利/上证红利官方全收益指数；含管理费、跟踪误差及Yahoo数据源风险。"})
    if not any("511010.SS" in str(x.get("name","")) for x in sources):
        sources.append({"series":["china_treasury_etf_511010_adj_total_return_index_cny","china_treasury_etf_511010_total_return_cny_pct"],"name":"国泰上证5年期国债ETF 511010","source":"Yahoo Finance adjusted close","url":"https://finance.yahoo.com/quote/511010.SS/history/","method":"Yahoo auto-adjusted daily close (dividends/splits adjusted), resampled to last trading day each month","caveat":"2013年成立，单只5年期国债ETF代理；不等于中债综合财富指数，数据源可能修订。"})
    sep_level = num(rows.get("2016-09", {}).get("cny_cash_index_h11025"))
    aug_level = num(rows.get("2016-08", {}).get("cny_cash_index_h11025"))
    candidate_201609 = (sep_level/aug_level-1)*100 if sep_level is not None and aug_level else None
    cash_return_201609 = num(rows.get("2016-09", {}).get("cny_cash_return_pct"))
    cash_gaps = [m for m in sorted(rows) if num(rows[m].get("cny_cash_return_pct")) is None]
    cash_alt = num(rows.get("2016-09", {}).get("cash_etf_511990_total_return_cny_pct"))
    daily_audit_path=ROOT/"data/index-pit/cn/h11025-2016-08_10-audit.json"
    daily_audit={}
    if daily_audit_path.exists():
        try: daily_audit=json.loads(daily_audit_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError: daily_audit={}
    manifest["cash_quality_audit"] = {
        "h11025_base_date": "2005-12-30",
        "h11025_base_value": 1000,
        "2016_09_h11025_return_pct": cash_return_201609,
        "2016_09_unverified_level_change_candidate_pct": candidate_201609,
        "2016_09_flag": "QUARANTINED_NO_DAILY_COVERAGE",
        "2016_09_official_daily_observations": daily_audit.get("month_row_counts",{}).get("201609",0),
        "2016_09_511990_etf_proxy_return_pct": cash_alt,
        "missing_h11025_return_months": cash_gaps,
        "independent_source_status": "511990.SS Yahoo adjusted-close ETF proxy is a separate investable product cross-check, not an independent vendor copy of H11025 and not a replacement series.",
        "policy": "2016-09 is retained only as an unverified level-change candidate and excluded from usable H11025 cash returns and all portfolio backtests until official daily coverage is independently verified. Do not interpolate, zero-fill, winsorize, or splice H11025 and 511990."
    }
    return manifest

def main():
    import time
    started=time.monotonic()
    rows=ensure_rows(read_existing())
    source_stats,errors={},{}
    print(f"[START] monthly refresh; existing_months={len(rows)}; target_end={TODAY:%Y-%m}",flush=True)
    try:
        t=time.monotonic()
        print("[START] h11025_daily_2016_audit",flush=True)
        source_stats["h11025_daily_2016_audit"] = audit_h11025_daily_2016()
        print(f"[DONE] h11025_daily_2016_audit elapsed={time.monotonic()-t:.1f}s",flush=True)
    except Exception as exc:
        errors["h11025_daily_2016_audit"] = f"{type(exc).__name__}: {exc}"
        print(f"[WARN] H11025 daily audit failed: {errors['h11025_daily_2016_audit']}",flush=True)
    loaders=[
        ("csi300_h00300",lambda:load_csi_index_levels(rows)),
        ("sp500_total_return",lambda:load_sp500_total_return(rows)),
        ("world_bank_gold",lambda:load_gold_monthly(rows)),
        ("monthly_usd_cny",lambda:load_monthly_fx(rows)),
        ("csindex_h11025_cash",lambda:load_cash_h11025(rows)),
        ("yahoo_511990_cash_etf_crosscheck",lambda:load_yahoo_511990_cash_etf(rows)),
        ("yahoo_511010_china_treasury_etf",lambda:load_yahoo_511010(rows)),
        ("chinabond_aggregate_wealth",lambda:load_chinabond_wealth(rows)),
        ("fred_macro_only",lambda:load_fred(rows)),
        ("china_cpi_un_mbs",lambda:load_un_mbs_cpi(rows)),
        ("yahoo_2800_hk_total_return_proxy",lambda:load_hsi_2800_proxy(rows)),
        ("yahoo_510880_cn_dividend_etf_proxy",lambda:load_yahoo_510880_dividend_etf(rows)),
        ("yahoo_etf_total_returns",lambda:load_yahoo_etf_monthly_returns(rows)),
        ("shiller_cross_check",lambda:load_shiller_validation(rows))
    ]
    for name,fn in loaders:
        t=time.monotonic()
        print(f"[START] {name}",flush=True)
        try:
            source_stats[name]=fn()
            print(f"[DONE] {name} elapsed={time.monotonic()-t:.1f}s",flush=True)
        except Exception as exc:
            errors[name]=f"{type(exc).__name__}: {exc}"
            print(f"[WARN] {name} elapsed={time.monotonic()-t:.1f}s; retained existing observations: {errors[name]}",flush=True)
    derive_rmb_returns(rows)
    try:
        source_stats["china_cpi_composite"] = derive_china_cpi(rows)
    except Exception as exc:
        errors["china_cpi_composite"] = f"{type(exc).__name__}: {exc}"
        print(f"[WARN] China CPI composite not built: {errors['china_cpi_composite']}",flush=True)
    if not rows:raise RuntimeError("No monthly rows; refusing to write empty dataset.")
    months=target_months()
    output_rows={m:rows[m] for m in months}
    with DATA.open("w",encoding="utf-8",newline="") as fh:
        writer=csv.DictWriter(fh,fieldnames=HEADERS,extrasaction="ignore")
        writer.writeheader()
        for m in months:writer.writerow({k:output_rows[m].get(k,"") for k in HEADERS})
    manifest=build_manifest(output_rows,source_stats,errors)
    MANIFEST.write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    counts={f:manifest["coverage"][f]["count"] for f in [
        "csi300_price_return_pct","csi300_total_return_pct","sp500_total_return_pct",
        "sp500_total_return_cny_pct","gold_cny_return_pct","usd_cny",
        "hang_seng_total_return_pct","china_bond_wealth_return_cny_pct","cny_cash_return_pct",
        "portfolio_return_cny_pct"
    ]}
    print(json.dumps({"rows":len(rows),"coverage":counts,"sources":source_stats,"errors":errors,
                      "total_elapsed_seconds":round(time.monotonic()-started,1)},ensure_ascii=False,indent=2),flush=True)
    if not source_stats:raise RuntimeError("All external refresh sources failed; no source observations retrieved.")

if __name__=="__main__":
    main()
