#!/usr/bin/env python3
"""Acquire audited phase-2 macro/defensive asset data for dividend-low-vol research.

Sources are kept separated:
- ChinaBond official wealth index endpoints (daily)
- SGE Au99.99 official history (daily; coverage is source-limited)
- World Bank Pink Sheet gold (monthly long-history USD/troy ounce proxy)
- NBS new National Data monthly CPI release library (monthly)
- Bank of China posted RMB demand-deposit rates (effective-dated cash proxy)

A source response that cannot be parsed or identity-checked is retained but not
promoted to a normalized PASS series.
"""
from pathlib import Path
from datetime import datetime, date
from urllib.request import Request, urlopen
from urllib.parse import urlencode, urljoin
from urllib.error import HTTPError, URLError
import csv, hashlib, json, re, time, statistics, io, sys
import pandas as pd

ROOT=Path(__file__).resolve().parents[2]
BASE=ROOT/"data/research/dividend-low-vol"
RAW=BASE/"raw"
REPORTS=BASE/"reports"
MONTHLY=BASE/"monthly"
for p in (RAW,REPORTS,MONTHLY): p.mkdir(parents=True,exist_ok=True)

UA="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36"
TODAY=pd.Timestamp.now().normalize()
START_MONTH="2006-01"
LAST_MONTH=(TODAY.to_period("M")-1).strftime("%Y-%m")
FX_DAILY=RAW/"usd_cny_midpoint_daily_2006_current.csv"

def sha(b):
    if isinstance(b,Path): b=b.read_bytes()
    return hashlib.sha256(b).hexdigest()

def request_bytes(url, method="GET", data=None, headers=None, timeout=60, retries=3):
    last=None
    for i in range(retries):
        try:
            req=Request(url,data=data,headers={"User-Agent":UA,**(headers or {})},method=method)
            with urlopen(req,timeout=timeout) as r:
                return r.read(),dict(r.headers)
        except Exception as e:
            last=e
            if i+1<retries: time.sleep(2**(i+1))
    raise last

def save_raw(name,payload):
    p=RAW/name
    p.write_bytes(payload)
    return {"file":name,"bytes":len(payload),"sha256":sha(payload)}

def write_csv(path, header, rows):
    with path.open("w",encoding="utf-8",newline="") as f:
        w=csv.writer(f); w.writerow(header); w.writerows(rows)

def parse_date(x):
    try:
        return pd.to_datetime(str(x)[:10],errors="coerce")
    except Exception:
        return pd.NaT

def to_rows(obj):
    if isinstance(obj,pd.DataFrame):
        return obj.fillna("").astype(str).values.tolist()
    if isinstance(obj,dict):
        for k in ("data","rows","records","result","values"):
            if k in obj:
                return to_rows(obj[k])
        return [[k,v] for k,v in obj.items()]
    if isinstance(obj,(list,tuple)):
        out=[]
        for x in obj:
            if isinstance(x,(list,tuple)): out.append(list(x))
            elif isinstance(x,dict): out.append(list(x.values()))
            else: out.append([x])
        return out
    return [[obj]]

report={
  "generated_at":datetime.now().astimezone().isoformat(),
  "sources":{},
  "limitations":[
    "World Bank gold is a monthly global commodity benchmark proxy in USD/troy ounce, not domestic SGE Au99.99.",
    "Bank of China demand-deposit posted rate is a transparent nominal cash proxy, not a money-market fund yield or an individual customer's realized rate.",
    "CBA06501 long-duration treasury index code mapping must be confirmed against the official index metadata; raw data will not be named as a confirmed CBA06501 series unless response identity supports it.",
    "Official SPTR history beyond the S&P DJI public five-year daily export window requires subscription/licensed access; this script does not scrape or substitute SPX price-return data."
  ]
}

# 1) ChinaBond wealth indexes
# The endpoint and indicator/period code mappings follow the publicly inspectable
# AKShare connector implementation; the raw ChinaBond JSON response is retained.
bond_specs=[
  {
    "key":"chinabond_cba00201_composite_wealth",
    "label":"中债-综合财富（总值）指数",
    "expected_code":"CBA00201",
    "url":"https://yield.chinabond.com.cn/cbweb-mn/indices/singleIndexQuery",
    "params":{"indexid":"2c90818811afed8d0111c0c672b31578","qxlxt":"00","zslxt":"CFZS","lx":"1","locale":""},
    "value_keys":["CFZS_00"],
    "kind":"broad_rmb_bond_market"
  },
  {
    "key":"chinabond_treasury_7_10y_wealth_candidate",
    "label":"中债国债7-10年期限财富指数候选",
    "expected_code":"CBA06501",
    "url":"https://yield.chinabond.com.cn/cbweb-mn/indices/singleIndexQueryResult",
    "params":{"indexid":"8a8b2c8f5a492a01015a4ac986480043","qxlxt":"00","ltcslx":"","zslxt":"CFZS","zslxt1":"CFZS","lx":"1","locale":"zh_CN"},
    "value_keys":["CFZS_00"],
    "kind":"long_duration_treasury_candidate"
  }
]
for spec in bond_specs:
    out={}
    try:
        payload,headers=request_bytes(spec["url"]+"?"+urlencode(spec["params"]),method="POST",data=b"",headers={
            "Referer":"https://indices.chinabond.com.cn/cbweb-mn/indices/single_index_query",
            "Origin":"https://indices.chinabond.com.cn",
            "Content-Type":"application/x-www-form-urlencoded; charset=UTF-8",
            "Accept":"application/json, text/plain, */*"
        })
        raw=save_raw(spec["key"]+"_source_response.json",payload)
        body=json.loads(payload.decode("utf-8-sig"))
        dqc=body.get("dqcName",{}) if isinstance(body,dict) else {}
        data_key=next((k for k in spec["value_keys"] if isinstance(body,dict) and isinstance(body.get(k),dict)),None)
        if data_key is None and isinstance(body,dict):
            candidates=[k for k,v in body.items() if k.startswith("CFZS_") and isinstance(v,dict)]
            data_key=candidates[0] if len(candidates)==1 else None
        records=[]
        if data_key:
            for ts,val in body[data_key].items():
                dt=pd.to_datetime(float(ts),unit="ms",utc=True).tz_convert("Asia/Shanghai").date().isoformat()
                try: v=float(val)
                except Exception: continue
                if v>0: records.append((dt,v))
        records.sort()
        raw_n=len(records)
        dedup=sorted({d:v for d,v in records}.items())
        dup=raw_n-len(dedup)
        if dedup:
            filename=spec["key"]+".csv"
            write_csv(RAW/filename,["date","level"],[(d,f"{v:.10f}") for d,v in dedup])
        else: filename=None
        status="ACQUIRED_NEEDS_IDENTITY_REVIEW" if dedup else "NO_PARSEABLE_SERIES"
        # Do not call the 7-10Y candidate CBA06501 until the official page response
        # identifies it. CBA00201 is cross-referenced by the official code in its title.
        identity_note="API mapping from published connector; check official name/code against index catalogue."
        if spec["expected_code"]=="CBA00201":
            identity_note="The selected official ChinaBond composite wealth total-value endpoint; index-code linkage should be rechecked against official catalogue before final certification."
        out={
            **spec,"status":status,"raw_response":raw,
            "response_keys":list(body.keys()) if isinstance(body,dict) else [],
            "dqcName":dqc,"selected_data_key":data_key,
            "rows_raw":raw_n,"rows_after_dedup":len(dedup),"duplicate_dates":dup,
            "first_date":dedup[0][0] if dedup else None,"last_date":dedup[-1][0] if dedup else None,
            "normalized_file":filename,"identity_note":identity_note,
            "sample_first":dedup[:3],"sample_last":dedup[-3:]
        }
    except Exception as e:
        out={**spec,"status":"ERROR","error":repr(e)}
    report["sources"][spec["key"]]=out

# 2) Shanghai Gold Exchange Au99.99 official daily observations
# SGE's public historical graph endpoint expects an application/x-www-form-urlencoded
# POST field (not a JSON body). The response stores observations under "time".
sge_url="https://www.sge.com.cn/graph/Dailyhq"
sge={}
try:
    payload,headers=request_bytes(sge_url,method="POST",
        data=urlencode({"instid":"Au99.99"}).encode("utf-8"),headers={
        "Content-Type":"application/x-www-form-urlencoded; charset=UTF-8",
        "Referer":"https://www.sge.com.cn/sjzx/mrhq",
        "Origin":"https://www.sge.com.cn",
        "Accept":"application/json, text/javascript, */*; q=0.01",
        "X-Requested-With":"XMLHttpRequest"
    })
    raw=save_raw("sge_au9999_source_response.json",payload)
    body=json.loads(payload.decode("utf-8-sig"))
    rows=body.get("time",[]) if isinstance(body,dict) else []
    if not isinstance(rows,list): rows=[]
    parsed=[]
    for row in rows:
        if not isinstance(row,(list,tuple)) or len(row)<5: continue
        dt=parse_date(row[0])
        if pd.isna(dt): continue
        nums=[]
        for x in row[1:5]:
            try: nums.append(float(str(x).replace(",","")))
            except Exception: nums.append(float("nan"))
        # Public response order is date, open, close, low, high.
        if len(nums)==4 and all(pd.notna(x) and x>0 for x in nums):
            parsed.append((dt.date().isoformat(),nums[0],nums[1],nums[2],nums[3]))
    parsed.sort()
    raw_n=len(parsed)
    dedup={r[0]:r[1:] for r in parsed}
    if dedup:
        filename="sge_au9999_daily.csv"
        write_csv(RAW/filename,["date","open_cny_per_g","close_cny_per_g","low_cny_per_g","high_cny_per_g"],
                  [(d,*[f"{x:.6f}" for x in v]) for d,v in sorted(dedup.items())])
    else: filename=None
    sge={"status":"ACQUIRED_NEEDS_QA" if dedup else "NO_PARSEABLE_ROWS","source_url":sge_url,
         "raw_response":raw,"response_keys":list(body.keys()) if isinstance(body,dict) else [],
         "rows_raw":raw_n,"rows_after_dedup":len(dedup),
         "duplicate_dates":raw_n-len(dedup),
         "first_date":min(dedup) if dedup else None,"last_date":max(dedup) if dedup else None,
         "normalized_file":filename,"rows_returned":len(rows),
         "sample_first":sorted(dedup.items())[:3],"sample_last":sorted(dedup.items())[-3:]}
except Exception as e:
    sge={"status":"ERROR","source_url":sge_url,"error":repr(e)}
report["sources"]["sge_au9999_daily"]=sge

# 3) World Bank Pink Sheet monthly gold, long-history proxy
wb_url="https://thedocs.worldbank.org/en/doc/74e8be41ceb20fa0da750cda2f6b9e4e-0050012026/related/CMO-Historical-Data-Monthly.xlsx"
wb={}
try:
    payload,headers=request_bytes(wb_url,headers={
        "Referer":"https://www.worldbank.org/en/research/commodity-markets",
        "Accept":"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet,*/*"
    })
    raw=save_raw("worldbank_pinksheet_monthly_2026.xlsx",payload)
    book=pd.read_excel(io.BytesIO(payload),sheet_name=None,header=None)
    sheet_audit={}
    candidates=[]
    for sn,df in book.items():
        sheet_audit[sn]={"shape":list(df.shape),"preview":df.head(12).fillna("").astype(str).values.tolist()}
        for hr in range(min(20,len(df))):
            vals=[str(x).strip() for x in df.iloc[hr].tolist()]
            gold_cols=[i for i,v in enumerate(vals) if re.search(r"\bgold\b",v,re.I)]
            if not gold_cols: continue
            for gc in gold_cols:
                parsed=[]
                for _,r in df.iloc[hr+1:].iterrows():
                    period=str(r.iloc[0]).strip()
                    m=re.match(r"^(\d{4})M(\d{1,2})$",period,re.I)
                    if not m: continue
                    try: price=float(r.iloc[gc])
                    except Exception: continue
                    if price>0:
                        y,mo=int(m.group(1)),int(m.group(2))
                        dt=(pd.Period(f"{y}-{mo:02d}",freq="M").end_time).date().isoformat()
                        parsed.append((dt,price))
                if len(parsed)>100: candidates.append((sn,hr,gc,vals[gc],parsed))
    if candidates:
        sn,hr,gc,hdr,parsed=max(candidates,key=lambda x:len(x[4]))
        parsed.sort()
        filename="worldbank_gold_monthly_usd_per_troy_oz.csv"
        write_csv(RAW/filename,["date","price_usd_per_troy_oz"],[(d,f"{v:.8f}") for d,v in parsed])
        wb={"status":"ACQUIRED_NEEDS_QA","source_url":wb_url,"raw_response":raw,
            "sheet":sn,"header_row_zero_based":hr,"gold_column_index":gc,"gold_header":hdr,
            "rows":len(parsed),"first_date":parsed[0][0],"last_date":parsed[-1][0],
            "duplicate_dates":len(parsed)-len({d for d,v in parsed}),
            "normalized_file":filename,"sheets":sheet_audit}
    else:
        wb={"status":"NO_GOLD_COLUMN_PARSED","source_url":wb_url,"raw_response":raw,"sheets":sheet_audit}
except Exception as e:
    wb={"status":"ERROR","source_url":wb_url,"error":repr(e)}
report["sources"]["worldbank_gold_monthly"]=wb

# 4) Monthly CPI series, with explicit publisher layers.
# Historical level: OECD Main Economic Indicators as disseminated by FRED,
# monthly CPI index, 2015=100, through the latest published OECD observation.
# Current extension: Eastmoney macro API's NBS-derived monthly national CPI
# month-on-month series from 2025-05 onward. Preserve JSON and compare overlap
# against OECD/FRED history; do not pretend these are the same publisher.
cpi={
    "publisher_history":"OECD Main Economic Indicators via FRED",
    "history_series_id":"CHNCPIALLMINMEI",
    "history_units":"Index 2015=100",
    "current_extension_publisher":"Eastmoney data center (NBS CPI derived series)",
    "current_extension_metric":"NATIONAL_SEQUENTIAL, national CPI month-on-month percent",
    "status":"NOT_RUN"
}
try:
    fred_url="https://fred.stlouisfed.org/graph/fredgraph.csv?id=CHNCPIALLMINMEI"
    fred_bytes,fred_headers=request_bytes(fred_url,headers={"Accept":"text/csv,*/*"})
    fred_raw=save_raw("fred_oecd_china_cpi_monthly_index_2015_100.csv",fred_bytes)
    fred=pd.read_csv(io.BytesIO(fred_bytes))
    date_col=next((x for x in fred.columns if str(x).lower() in ("observation_date","date")),fred.columns[0])
    value_col=next((x for x in fred.columns if x!=date_col),None)
    fred["month"]=pd.to_datetime(fred[date_col],errors="coerce").dt.to_period("M").astype(str)
    fred["cpi_index_2015_100"]=pd.to_numeric(fred[value_col],errors="coerce")
    fred=fred.dropna(subset=["month","cpi_index_2015_100"])
    fred=fred[(fred["month"]>=START_MONTH)&(fred["month"]<="2025-04")].sort_values("month")
    fred=fred.drop_duplicates("month",keep="last")
    fred_months=fred[["month","cpi_index_2015_100"]].copy()
    fred_months.to_csv(RAW/"fred_oecd_china_cpi_monthly_index_2015_100.csv",index=False)

    east_url="https://datacenter-web.eastmoney.com/api/data/v1/get"
    east_params={
        "columns":"REPORT_DATE,TIME,NATIONAL_SAME,NATIONAL_BASE,NATIONAL_SEQUENTIAL,NATIONAL_ACCUMULATE,CITY_SAME,CITY_BASE,CITY_SEQUENTIAL,CITY_ACCUMULATE,RURAL_SAME,RURAL_BASE,RURAL_SEQUENTIAL,RURAL_ACCUMULATE",
        "pageNumber":"1","pageSize":"2000","sortColumns":"REPORT_DATE","sortTypes":"-1",
        "source":"WEB","client":"WEB","reportName":"RPT_ECONOMY_CPI",
        "p":"1","pageNo":"1","pageNum":"1"
    }
    east_bytes,east_headers=request_bytes(east_url+"?"+urlencode(east_params),headers={
        "Referer":"https://data.eastmoney.com/cjsj/cpi.html",
        "Accept":"application/json, text/plain, */*",
        "Origin":"https://data.eastmoney.com"
    })
    east_raw=save_raw("eastmoney_nbs_cpi_source_response.json",east_bytes)
    east_body=json.loads(east_bytes.decode("utf-8-sig"))
    data_rows=(east_body.get("result") or {}).get("data") or []
    ext_rows=[]
    for item in data_rows:
        if not isinstance(item,dict): continue
        raw_time=str(item.get("TIME") or item.get("REPORT_DATE") or "")
        dt=pd.to_datetime(raw_time,errors="coerce")
        if pd.isna(dt):
            mt=re.search(r"(20\d{2})年\s*(\d{1,2})月",raw_time)
            if mt: dt=pd.Timestamp(int(mt.group(1)),int(mt.group(2)),1)
        if pd.isna(dt): continue
        month=dt.to_period("M").strftime("%Y-%m")
        try:
            mom=float(item.get("NATIONAL_SEQUENTIAL"))
        except (TypeError,ValueError):
            continue
        if not (pd.isfinite(mom) and -10<=mom<=10): continue
        ext_rows.append({
            "month":month,"cpi_mom_percent":mom,
            "cpi_yoy_percent":pd.to_numeric(item.get("NATIONAL_SAME"),errors="coerce"),
            "cpi_mom_index_previous_month_100":100.0+mom,
            "cpi_yoy_index_same_month_last_year_100":100.0+pd.to_numeric(item.get("NATIONAL_SAME"),errors="coerce"),
            "report_date":str(item.get("REPORT_DATE") or ""),
            "source":"Eastmoney NBS-derived monthly CPI API"
        })
    ext=pd.DataFrame(ext_rows)
    if len(ext):
        ext=ext.sort_values("month").drop_duplicates("month",keep="last")
        ext.to_csv(RAW/"eastmoney_nbs_cpi_monthly_mom.csv",index=False)
    else:
        ext=pd.DataFrame(columns=["month","cpi_mom_percent","cpi_yoy_percent","cpi_mom_index_previous_month_100","cpi_yoy_index_same_month_last_year_100","report_date","source"])

    # Verify overlap between FRED/OECD index-derived monthly inflation and Eastmoney
    # NBS-derived month-on-month rates. Record deviation; use OECD only before May-2025,
    # and chain Eastmoney from the last OECD CPI level at April-2025 onward.
    fred_with_mom=fred_months.copy()
    fred_with_mom["fred_mom_percent"]=fred_with_mom["cpi_index_2015_100"].pct_change()*100.0
    overlap=fred_with_mom.merge(ext[["month","cpi_mom_percent"]],on="month",how="inner")
    overlap=overlap.dropna(subset=["fred_mom_percent","cpi_mom_percent"])
    if len(overlap):
        overlap["abs_diff_percentage_points"]=(overlap["fred_mom_percent"]-overlap["cpi_mom_percent"]).abs()
        overlap_summary={
            "months":int(len(overlap)),
            "first_month":overlap.month.min(),"last_month":overlap.month.max(),
            "mean_abs_difference_pp":float(overlap.abs_diff_percentage_points.mean()),
            "median_abs_difference_pp":float(overlap.abs_diff_percentage_points.median()),
            "p95_abs_difference_pp":float(overlap.abs_diff_percentage_points.quantile(.95))
        }
        overlap.to_csv(REPORTS/"cpi_oecd_eastmoney_overlap_check.csv",index=False)
    else:
        overlap_summary={"months":0}

    # Construct continuous monthly CPI level:
    # OECD index provides 2006-04/2025. Eastmoney sequential changes extend from May 2025.
    combined=[]
    for _,row in fred_months.iterrows():
        combined.append({
            "month":row["month"],"cpi_level":float(row["cpi_index_2015_100"]),
            "source":"OECD Main Economic Indicators via FRED",
            "monthly_inflation_percent":None
        })
    base_rows=fred_months[fred_months.month<="2025-04"]
    if len(base_rows):
        base_level=float(base_rows.iloc[-1].cpi_index_2015_100)
        extension=ext[ext.month>"2025-04"].sort_values("month")
        for _,row in extension.iterrows():
            base_level*=1.0+float(row.cpi_mom_percent)/100.0
            combined.append({
                "month":row.month,"cpi_level":base_level,
                "source":"Eastmoney NBS-derived month-on-month chained from OECD/FRED Apr-2025",
                "monthly_inflation_percent":float(row.cpi_mom_percent)
            })
    cpi_months=pd.DataFrame(combined).sort_values("month").drop_duplicates("month",keep="last")
    cpi_months=cpi_months[(cpi_months.month>=START_MONTH)&(cpi_months.month<=LAST_MONTH)]
    cpi_months.to_csv(MONTHLY/"cpi_monthly_level_composite_2006_current.csv",index=False)
    cpi_mom=cpi_months.copy()
    cpi_mom["cpi_mom_index_previous_month_100"]=cpi_mom.cpi_level.pct_change().add(1).mul(100)
    cpi_mom.to_csv(RAW/"cpi_monthly_mom_composite_2006_current.csv",index=False)
    requested=pd.period_range(START_MONTH,LAST_MONTH,freq="M").astype(str)
    got=set(cpi_months.month)
    missing_months=sorted(set(requested)-got)
    cpi.update({
        "status":"ACQUIRED_NEEDS_QA" if len(cpi_months)>0 else "NO_PARSEABLE_RECORDS",
        "fred_raw":fred_raw,"fred_rows":len(fred_months),
        "fred_first_month":fred_months.month.min() if len(fred_months) else None,
        "fred_last_month":fred_months.month.max() if len(fred_months) else None,
        "fred_duplicates":int(fred.month.duplicated().sum()),
        "eastmoney_raw":east_raw,"eastmoney_rows":len(ext),
        "eastmoney_first_month":ext.month.min() if len(ext) else None,
        "eastmoney_last_month":ext.month.max() if len(ext) else None,
        "eastmoney_duplicate_months":int(ext.month.duplicated().sum()) if len(ext) else 0,
        "eastmoney_mom_outliers_abs_gt_2pct":int((pd.to_numeric(ext.cpi_mom_percent,errors="coerce").abs()>2).sum()) if len(ext) else 0,
        "overlap_check":overlap_summary,
        "composite_rows":len(cpi_months),
        "composite_first_month":cpi_months.month.min() if len(cpi_months) else None,
        "composite_last_month":cpi_months.month.max() if len(cpi_months) else None,
        "composite_missing_months":missing_months,
        "composite_file":"cpi_monthly_level_composite_2006_current.csv",
        "monthly_inflation_file":"cpi_monthly_mom_composite_2006_current.csv",
        "method":"OECD/FRED CPI index through 2025-04; Eastmoney NBS-derived national month-on-month CPI changes chained from the April-2025 index level from 2025-05 onward.",
        "source_note":"This is an explicitly layered composite, not a single-source official NBS CPI level history. The OECD series is monthly and not seasonally adjusted; Eastmoney data is an NBS-derived aggregator feed."
    })
except Exception as e:
    cpi.update({"status":"ERROR","error":repr(e)})
report["sources"]["nbs_cpi_monthly"]=cpi

# 5) Bank of China posted RMB demand deposit rate history
boc={"publisher":"中国银行","proxy_definition":"人民币活期存款挂牌年利率（百分比）",
     "status":"NOT_RUN"}
try:
    listing_urls=[
        "https://www.boc.cn/fimarkets/lilv/fd31/index.html",
        "https://www.boc.cn/fimarkets/lilv/fd31/index_1.html"
    ]
    links={}
    listing_raw=[]
    for li,url in enumerate(listing_urls,1):
        payload,headers=request_bytes(url,headers={"Referer":"https://www.boc.cn/","Accept":"text/html,*/*"})
        listing_raw.append(save_raw(f"boc_rmb_deposit_rates_listing_{li}.html",payload))
        html=payload.decode("utf-8",errors="replace")
        for href,title in re.findall(r'<a[^>]+href=["\']([^"\']+)["\'][^>]*>(.*?)</a>',html,re.I|re.S):
            title=re.sub(r"<[^>]+>","",title).strip()
            m=re.search(r"(\d{4}-\d{2}-\d{2})",title)
            if m and "利率表" in title:
                links[m.group(1)]=urljoin(url,href)
    rate_steps=[]
    detail_meta=[]
    for effective,url in sorted(links.items()):
        try:
            payload,headers=request_bytes(url,headers={"Referer":listing_urls[0],"Accept":"text/html,*/*"})
            rawname="boc_deposit_rate_"+effective+".html"
            raw=save_raw(rawname,payload)
            tables=pd.read_html(io.StringIO(payload.decode("utf-8",errors="replace")))
            hits=[]
            for ti,df in enumerate(tables):
                for ridx,row in df.iterrows():
                    cells=[str(x).strip() for x in row.tolist()]
                    joined=" ".join(cells)
                    if "活期" not in joined: continue
                    vals=[]
                    for cell in cells:
                        try:
                            v=float(cell.replace("%","").replace(",",""))
                            if 0<=v<=10: vals.append(v)
                        except Exception: pass
                    if vals:
                        hits.append({"table":ti,"row":cells,"rate_percent":vals[-1]})
            if hits:
                # Demand deposit is the first "活期" row in the official rate table.
                step={"effective_date":effective,"demand_deposit_rate_percent":hits[0]["rate_percent"],
                      "source_url":url,"raw_file":rawname,"raw_sha256":raw["sha256"],
                      "row":hits[0]["row"]}
                rate_steps.append(step)
            detail_meta.append({"effective_date":effective,"url":url,"status":"PARSED" if hits else "NO_DEMAND_ROW",
                                "hits":hits[:3],"raw":raw})
        except Exception as exc:
            detail_meta.append({"effective_date":effective,"url":url,"status":"ERROR","error":repr(exc)})
    rate_steps.sort(key=lambda x:x["effective_date"])
    rates_path=RAW/"boc_demand_deposit_rate_steps.csv"
    write_csv(rates_path,["effective_date","annual_rate_percent","source_url","raw_file","raw_sha256"],
              [(x["effective_date"],f"{x['demand_deposit_rate_percent']:.6f}",x["source_url"],x["raw_file"],x["raw_sha256"]) for x in rate_steps])
    if rate_steps:
        # The BOC archive starts at 2006-08-19 on the second page. The previous
        # official posted schedule (2004-10-29) is used only as the opening carry.
        if rate_steps[0]["effective_date"]>"2006-01-04":
            prev_url="https://www.boc.cn/fimarkets/lilv/fd31/index_1.html"
            # explicitly record the pre-2006 carry rather than pretending a 2006 update exists
            boc["pre_2006_carry_note"]="No rate change listed between 2004-10-29 and 2006-08-18 in the accessible BOC archive; carry previous posted demand-deposit rate only if source page confirms."
        # Daily compounded cash index from effective-dated rates. Before first
        # captured rate, leave coverage missing until 2006-01-04 carry is verified.
        daily_dates=pd.date_range(rate_steps[0]["effective_date"],TODAY,freq="D")
        effective=pd.DataFrame(rate_steps)
        effective["effective_date"]=pd.to_datetime(effective["effective_date"])
        effective=effective.sort_values("effective_date")
        rate_series=effective.set_index("effective_date")["demand_deposit_rate_percent"].reindex(daily_dates,method="ffill")
        cash_level=1.0
        daily_rows=[]
        for dt,rate in rate_series.items():
            cash_level*=1.0+(float(rate)/100.0)/365.0
            daily_rows.append((dt.date().isoformat(),float(rate),cash_level))
        write_csv(RAW/"boc_demand_deposit_cash_index_daily.csv",["date","annual_rate_percent","cash_index"],[(d,f"{r:.6f}",f"{v:.12f}") for d,r,v in daily_rows])
    boc.update({"status":"ACQUIRED_NEEDS_QA" if rate_steps else "NO_RATE_STEPS",
                "listing_raw":listing_raw,"listing_pages":listing_urls,
                "updates_found":len(links),"steps_parsed":len(rate_steps),
                "first_effective_rate":rate_steps[0] if rate_steps else None,
                "last_effective_rate":rate_steps[-1] if rate_steps else None,
                "detail_audit":detail_meta,
                "rate_steps_file":"boc_demand_deposit_rate_steps.csv" if rate_steps else None,
                "cash_index_file":"boc_demand_deposit_cash_index_daily.csv" if rate_steps else None})
except Exception as e:
    boc.update({"status":"ERROR","error":repr(e)})
report["sources"]["boc_demand_deposit_cash"]=boc

# Save audit and basic SHA256 manifest for phase-2 outputs.
out=REPORTS/"phase2_multi_asset_acquisition.json"
out.write_text(json.dumps(report,ensure_ascii=False,indent=2,default=str),encoding="utf-8")
phase_files=[]
for folder in (RAW,MONTHLY,REPORTS):
    for p in sorted(folder.glob("*")):
        if not p.is_file() or p.name in ("phase2_multi_asset_sha256.json","phase2_multi_asset_acquisition.json"): continue
        if any(token in p.name for token in ("chinabond","sge_au9999","worldbank","nbs_cpi","boc_")):
            phase_files.append({"path":str(p.relative_to(ROOT)).replace("\\","/"),
                                "bytes":p.stat().st_size,"sha256":sha(p)})
( REPORTS/"phase2_multi_asset_sha256.json").write_text(json.dumps({
    "generated_at":datetime.now().astimezone().isoformat(),"algorithm":"SHA-256","files":phase_files
},ensure_ascii=False,indent=2),encoding="utf-8")
print(json.dumps({
  "sources":{k:{"status":v.get("status"),"first":v.get("first_date",v.get("first_month")),"last":v.get("last_date",v.get("last_month")),"rows":v.get("rows",v.get("rows_after_dedup"))} for k,v in report["sources"].items()},
  "report":"reports/phase2_multi_asset_acquisition.json",
  "files_hashed":len(phase_files)
},ensure_ascii=False,default=str))
