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

# 4) NBS monthly CPI (new National Data release library)
# The public cn-stats client accepts comma-separated monthly dates in one
# request. Pull one calendar year per request, preserving the exact returned
# rows by year to avoid hundreds of single-month HTTP calls.
cpi={"publisher":"国家统计局国家数据发布库","dbcode":"hgyd",
     "indicator":"居民消费价格指数（上月=100）",
     "indicator_id":"b4fad2cf9e0e4af7815b7e9e2e95c5c7:f3904a1f5a384d54a3944ec6e2df3d1c",
     "status":"NOT_RUN"}
try:
    from cnstats.stats import stats as nbs_stats
    start_year=int(START_MONTH[:4])
    end_year=int(LAST_MONTH[:4])
    cpi_records=[]
    month_diag=[]
    raw_dir=RAW/"nbs_cpi_source_responses"
    raw_dir.mkdir(exist_ok=True)
    for year in range(start_year,end_year+1):
        months=[f"{year}{m:02d}" for m in range(1,13)
                if f"{year}-{m:02d}"<=LAST_MONTH and f"{year}-{m:02d}">=START_MONTH]
        if not months: continue
        date_arg=",".join(months)
        try:
            result=nbs_stats(cpi["indicator_id"],date_arg,dbcode="hgyd")
            if isinstance(result,pd.DataFrame):
                rows=result.fillna("").values.tolist()
                obj=result.fillna("").to_dict(orient="records")
            else:
                obj=result
                rows=to_rows(result)
            (raw_dir/f"{year}.json").write_text(
                json.dumps(obj,ensure_ascii=False,default=str),encoding="utf-8")
            parsed_for_year={}
            ambiguous=[]
            for row in rows:
                if len(row)<4: continue
                row_name=str(row[0]).strip()
                row_month=str(row[-2]).strip()
                if row_month not in months: continue
                try: value=float(str(row[-1]).replace(",",""))
                except Exception: continue
                if not 50<=value<=150: continue
                parsed_for_year.setdefault(row_month,[]).append({
                    "name":row_name,"value":value,"row":[str(x) for x in row]
                })
            for ym in months:
                items=parsed_for_year.get(ym,[])
                if len(items)==1:
                    cpi_records.append((ym,items[0]["value"]))
                    month_diag.append({"month":ym,"status":"PASS_SINGLE_VALUE",
                                       "name":items[0]["name"],"value":items[0]["value"]})
                elif len(items)>1:
                    # Only accept one unambiguous national aggregate. Never pick
                    # the first row when category/region records conflict.
                    national=[x for x in items if "全国" in x["name"]]
                    if len(national)==1:
                        cpi_records.append((ym,national[0]["value"]))
                        month_diag.append({"month":ym,"status":"PASS_NATIONAL",
                                           "name":national[0]["name"],"value":national[0]["value"],
                                           "candidate_count":len(items)})
                    else:
                        ambiguous.append({"month":ym,"candidates":items})
                        month_diag.append({"month":ym,"status":"AMBIGUOUS_CANDIDATES",
                                           "candidate_count":len(items)})
                else:
                    month_diag.append({"month":ym,"status":"MISSING"})
        except Exception as exc:
            for ym in months:
                month_diag.append({"month":ym,"status":"ERROR","error":repr(exc)})
    cpi_records.sort()
    dup=len(cpi_records)-len({m for m,v in cpi_records})
    cpi_path=RAW/"nbs_cpi_monthly_mom_2006_current.csv"
    write_csv(cpi_path,["month","cpi_mom_index_previous_month_100"],
              [(m,f"{v:.4f}") for m,v in cpi_records])
    if cpi_records:
        chain=100.0
        chained=[]
        for m,v in cpi_records:
            chain*=v/100.0
            chained.append((m,v,chain))
        cpi_level=MONTHLY/"nbs_cpi_chained_level_2005_12_100.csv"
        write_csv(cpi_level,["month","cpi_mom_index_previous_month_100","cpi_level_2005_12_100"],
                  [(m,f"{v:.4f}",f"{lv:.8f}") for m,v,lv in chained])
    requested=[f"{y}-{m:02d}" for y in range(start_year,end_year+1) for m in range(1,13)
               if f"{y}-{m:02d}">=START_MONTH and f"{y}-{m:02d}"<=LAST_MONTH]
    got={m for m,v in cpi_records}
    cpi.update({"status":"ACQUIRED_NEEDS_QA" if cpi_records else "NO_PARSEABLE_RECORDS",
                "rows":len(cpi_records),"first_month":cpi_records[0][0] if cpi_records else None,
                "last_month":cpi_records[-1][0] if cpi_records else None,
                "duplicate_months":dup,"missing_months":len(set(requested)-got),
                "ambiguous_months":[x["month"] for x in month_diag if x["status"]=="AMBIGUOUS_CANDIDATES"],
                "monthly_file":cpi_path.name,
                "chained_index_file":"nbs_cpi_chained_level_2005_12_100.csv" if cpi_records else None,
                "request_mode":"One request per calendar year; comma-separated YYYYMM values.",
                "month_diagnostics":month_diag})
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
