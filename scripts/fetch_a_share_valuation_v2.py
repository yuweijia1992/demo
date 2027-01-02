#!/usr/bin/env python3
"""Build current SW L1/L2/L3 valuation cross-sections.

Inputs:
- Legulegu current SW L1 snapshot (direct vendor cross-check).
- SWS Research official SW2021 classification dictionary + dated stock assignment XLS.
- Eastmoney Data Center all-A current valuation snapshot collected earlier in the day.

L2/L3 valuations are our own market-cap-weighted aggregate estimates from
constituents, not official SW index published values. Last-good files survive
upstream failures.
"""
from __future__ import annotations
import csv, hashlib, json, math, shutil, ssl, time, urllib.request, urllib.error
from datetime import datetime, timezone
from pathlib import Path
import pandas as pd
import akshare as ak
import xlrd

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/"data/a-share-valuation-v2"
RAW=OUT/"raw"
RAW.mkdir(parents=True,exist_ok=True)
SW_BASE="https://www.swsresearch.com/swindex/pdf/SwClass2021"
CODE_URL=f"{SW_BASE}/SwClassCode_2021.xls"
STOCK_URL=f"{SW_BASE}/StockClassifyUse_stock.xls"
SPOT=OUT/"all-a-share-current-snapshot.csv"

def sha(path):
    h=hashlib.sha256()
    with path.open("rb") as f:
        for b in iter(lambda:f.read(1024*1024),b""):h.update(b)
    return h.hexdigest()

def write_csv(path,rows,fields):
    with path.open("w",encoding="utf-8-sig",newline="") as f:
        w=csv.DictWriter(f,fieldnames=fields,extrasaction="ignore")
        w.writeheader();w.writerows(rows)

def clean(v):
    if v is None:return ""
    if isinstance(v,float) and v.is_integer():return str(int(v))
    return str(v).strip()

def norm_code(v):
    s=clean(v).upper()
    if not s:return ""
    s=s.split(".")[0]
    if s.endswith(".0"):s=s[:-2]
    if s.isdigit():return s.zfill(6)
    return s

def num(v):
    try:
        x=float(str(v).replace(",","").strip())
        return x if math.isfinite(x) else None
    except Exception:return None

def download(url,path):
    # Download to a temporary path and atomically replace only after a complete response.
    temp=path.with_suffix(path.suffix+".download.tmp")
    req=urllib.request.Request(url,headers={"User-Agent":"Mozilla/5.0","Accept":"*/*"})
    errors=[]
    for attempt in range(3):
        try:
            try:
                with urllib.request.urlopen(req,timeout=90,context=ssl.create_default_context()) as resp, temp.open("wb") as f:
                    shutil.copyfileobj(resp,f)
                mode="verified_tls"
            except urllib.error.URLError as exc:
                if not isinstance(getattr(exc,"reason",None),ssl.SSLCertVerificationError):
                    raise
                with urllib.request.urlopen(req,timeout=90,context=ssl._create_unverified_context()) as resp, temp.open("wb") as f:
                    shutil.copyfileobj(resp,f)
                mode="unverified_tls_fallback"
            if temp.stat().st_size<1000:raise RuntimeError("downloaded XLS unexpectedly small")
            temp.replace(path)
            return mode
        except Exception as exc:
            errors.append(repr(exc)[:300])
            temp.unlink(missing_ok=True)
            if attempt<2:time.sleep(3*(attempt+1))
    # SWS occasionally returns 504. Use the committed, hashed last-good file rather than
    # destroying a valid classification snapshot.
    if path.exists() and path.stat().st_size>1000:
        return "cached_last_good_after_download_error: "+" | ".join(errors)
    raise RuntimeError("SWS XLS download failed and no last-good copy exists: "+" | ".join(errors))

def workbook_rows(path):
    book=xlrd.open_workbook(path)
    if book.nsheets<1:raise RuntimeError(f"no worksheet: {path}")
    sheet=book.sheet_by_index(0)
    rows=[tuple(sheet.row_values(i)) for i in range(sheet.nrows)]
    headers=[clean(x) for x in rows[0]]
    return headers,rows[1:]

def colidx(headers,name):
    try:return headers.index(name)
    except ValueError as exc:raise RuntimeError(f"missing XLS column {name}; got {headers}") from exc

def date_key(v):
    x=num(v)
    if x is not None:return x
    try:return pd.Timestamp(str(v)).timestamp()
    except Exception:return -1.0

def collect_legulegu_l1(snapshot_date):
    df=ak.index_first_info_sw().copy()
    df.columns=[str(c).strip() for c in df.columns]
    if len(df)<25:raise RuntimeError(f"Legulegu L1 returned only {len(df)} rows")
    raw=RAW/"sw-industry-current-level1.csv"
    df.to_csv(raw,index=False,encoding="utf-8-sig")
    rows=[]
    for _,r in df.iterrows():
        rows.append({"snapshot_date":snapshot_date,"level":1,"industry_code":clean(r.get("行业代码")),
          "industry_name":clean(r.get("行业名称")),"parent_industry":"",
          "member_count":r.get("成份个数",""),"pe_static":r.get("静态市盈率",""),
          "pe_ttm":r.get("TTM(滚动)市盈率",""),"pb":r.get("市净率",""),
          "dividend_yield":r.get("静态股息率",""),"source":"Legulegu via AKShare index_first_info_sw",
          "source_url":"https://legulegu.com/stockdata/sw-industry-overview",
          "raw_file":str(raw.relative_to(ROOT)),"raw_sha256":sha(raw)})
    return rows,{"rows":len(rows),"unique_codes":len({x["industry_code"] for x in rows}),
      "raw_file":str(raw.relative_to(ROOT)),"raw_sha256":sha(raw)}

def collect_sws_aggregates(legu_rows,snapshot):
    code_path=RAW/"SwClassCode_2021.xls"; stock_path=RAW/"StockClassifyUse_stock.xls"
    code_tls=download(CODE_URL,code_path);stock_tls=download(STOCK_URL,stock_path)
    ch,cr=workbook_rows(code_path); sh,sr=workbook_rows(stock_path)
    ci=colidx(ch,"行业代码"); c1=colidx(ch,"一级行业名称"); c2=colidx(ch,"二级行业名称"); c3=colidx(ch,"三级行业名称")
    si=colidx(sh,"股票代码"); sd=colidx(sh,"计入日期"); sc=colidx(sh,"行业代码")
    code_map={}
    for r in cr:
        code=clean(r[ci]); 
        if code:code_map[code]=(clean(r[c1]),clean(r[c2]),clean(r[c3]))
    # Current membership = latest effective assignment row for each security.
    latest={}
    for r in sr:
        stock=norm_code(r[si]); ind=clean(r[sc])
        if not stock or ind not in code_map:continue
        key=date_key(r[sd])
        if stock not in latest or key>latest[stock][0]:latest[stock]=(key,ind)
    # Build stable level-specific code lookups from the official dictionary.
    l1_lookup={};l2_lookup={};l3_lookup={}
    for code,(a,b,c) in code_map.items():
        if a and not b and not c:l1_lookup[a]=code
        elif a and b and not c:l2_lookup[(a,b)]=code
        elif a and b and c:l3_lookup[(a,b,c)]=code
    groups={}
    for stock,(_,ind) in latest.items():
        a,b,c=code_map[ind]
        if a and a in l1_lookup:groups.setdefault((1,l1_lookup[a],a,""),set()).add(stock)
        if a and b and (a,b) in l2_lookup:groups.setdefault((2,l2_lookup[(a,b)],b,a),set()).add(stock)
        if a and b and c:groups.setdefault((3,ind,c,b),set()).add(stock)
    spot_by_code={}
    for r in snapshot:
        code=norm_code(r.get("code"))
        if code:spot_by_code[code]=r
    legu_by_code={x["industry_name"]:x for x in legu_rows}
    out=[]
    for (level,industry_code,name,parent),members in sorted(groups.items()):
        matched=[spot_by_code[c] for c in members if c in spot_by_code]
        cap=[];peobs=[];pbobs=[]
        for r in matched:
            mv=num(r.get("total_mv"));pe=num(r.get("pe_ttm"));pb=num(r.get("pb"))
            if mv is None or mv<=0:continue
            cap.append(mv)
            if pe is not None and pe!=0:peobs.append((mv,pe))
            if pb is not None and pb>0:pbobs.append((mv,pb))
        total_mv=sum(cap)
        pe_mv=sum(mv for mv,pe in peobs)
        pb_mv=sum(mv for mv,pb in pbobs)
        net_income=sum(mv/pe for mv,pe in peobs) if peobs else 0
        book_equity=sum(mv/pb for mv,pb in pbobs) if pbobs else 0
        pe_mcw=pe_mv/net_income if net_income and abs(net_income)>1e-12 else None
        pb_mcw=pb_mv/book_equity if book_equity and abs(book_equity)>1e-12 else None
        pe_cov=len(peobs)/len(members) if members else 0
        pb_cov=len(pbobs)/len(members) if members else 0
        pe_flag=("无有效PE" if not peobs else "行业整体亏损/PE不可比" if net_income<=0 else
                 "利润基数薄/PE失真" if pe_mcw is not None and pe_mcw>200 else
                 "PE覆盖率偏低" if pe_cov<0.7 else "可参考")
        pb_flag=("无有效PB" if not pbobs else "PB覆盖率偏低" if pb_cov<0.7 else
                 "PB异常偏高" if pb_mcw is not None and pb_mcw>10 else "可参考")
        pos_pe=[pe for _,pe in peobs if pe>0]
        all_pb=[pb for _,pb in pbobs]
        legu=legu_by_code.get(name,{}) if level==1 else {}
        out.append({
          "snapshot_date":snapshot[0].get("as_of_date") if snapshot else "",
          "level":level,"industry_code":industry_code,"industry_name":name,"parent_industry":parent,
          "member_count":len(members),"matched_count":len(matched),
          "coverage_ratio":len(matched)/len(members) if members else None,
          "pe_coverage_count":len(peobs),"pb_coverage_count":len(pbobs),
          "pe_market_cap_coverage_ratio":pe_mv/total_mv if total_mv else None,
          "pb_market_cap_coverage_ratio":pb_mv/total_mv if total_mv else None,
          "pe_ttm_mcw":pe_mcw,"pb_mrq_mcw":pb_mcw,"pe_quality_flag":pe_flag,"pb_quality_flag":pb_flag,
          "pe_positive_median":float(pd.Series(pos_pe).median()) if pos_pe else None,
          "pb_positive_median":float(pd.Series(all_pb).median()) if all_pb else None,
          "legulegu_pe_ttm":num(legu.get("pe_ttm")),"legulegu_pb":num(legu.get("pb")),
          "legulegu_dividend_yield":num(legu.get("dividend_yield")),
          "total_market_cap_source_unit":total_mv,
          "method":"MCW aggregate = sum(market cap) / sum(market cap / constituent multiple); PE includes negative constituent PE; PB excludes non-positive PB; medians are positive-only.",
          "source":"SWSResearch SW2021 classification + Eastmoney Data Center current snapshot",
          "classification_code_sha256":sha(code_path),"classification_stock_sha256":sha(stock_path),
          "spot_date":snapshot[0].get("as_of_date") if snapshot else ""
        })
    counts={str(level):len({r["industry_code"] for r in out if r["level"]==level}) for level in (1,2,3)}
    matched_universe=sum(1 for c in latest if c in spot_by_code)
    audit={"classification_source":"SWSResearch official SW2021 XLS",
      "spot_snapshot_date":snapshot[0].get("as_of_date") if snapshot else None,
      "classification_code_url":CODE_URL,"classification_stock_url":STOCK_URL,
      "classification_code_file":str(code_path.relative_to(ROOT)),"classification_stock_file":str(stock_path.relative_to(ROOT)),
      "classification_code_sha256":sha(code_path),"classification_stock_sha256":sha(stock_path),
      "download_tls_mode":{"classification_code":code_tls,"stock_assignment":stock_tls},
      "official_current_assignments":len(latest),"matched_to_spot_snapshot":matched_universe,
      "spot_snapshot_securities":len(spot_by_code),"level_unique_codes":counts,
      "rows":len(out),"method":"Current constituent assignments from latest effective date; market-cap-weighted harmonic aggregate using Eastmoney PE_TTM/PB_MRQ; this is a model estimate, not an official SW index valuation."}
    return out,audit

def main():
    now=datetime.now(timezone.utc); snapshot_date=now.astimezone().date().isoformat()
    audit={"snapshot_date":snapshot_date,"status":"ERROR","errors":{}}
    try:
        if not SPOT.exists():raise RuntimeError("all-A snapshot is missing; run refresh-a-share-snapshot workflow first")
        spot=pd.read_csv(SPOT,dtype={"code":str}).fillna("")
        snapshot=spot.to_dict("records")
        if len(snapshot)<1000:raise RuntimeError(f"all-A snapshot too small: {len(snapshot)}")
        # Legulegu's page parser is an optional cross-check. Its upstream HTML
        # changes periodically; do not let that prevent the independent SWS XLS
        # classification + current full-market snapshot aggregation from running.
        try:
            legu_rows,legu_audit=collect_legulegu_l1(snapshot_date)
            legu_audit["status"]="OK"
        except Exception as exc:
            legu_rows=[]
            legu_audit={"status":"UNAVAILABLE","error":repr(exc)[:600],
              "last_good_file":"data/a-share-valuation-v2/sw-industry-current.csv" if (OUT/"sw-industry-current.csv").exists() else None,
              "last_good_sha256":sha(OUT/"sw-industry-current.csv") if (OUT/"sw-industry-current.csv").exists() else None,
              "last_good_is_stale_reference":(OUT/"sw-industry-current.csv").exists()}
        aggregate_rows,sw_audit=collect_sws_aggregates(legu_rows,snapshot)
        fields=["snapshot_date","level","industry_code","industry_name","parent_industry","member_count","matched_count",
          "coverage_ratio","pe_coverage_count","pb_coverage_count","pe_market_cap_coverage_ratio","pb_market_cap_coverage_ratio","pe_ttm_mcw","pb_mrq_mcw","pe_quality_flag","pb_quality_flag","pe_positive_median",
          "pb_positive_median","legulegu_pe_ttm","legulegu_pb","legulegu_dividend_yield",
          "total_market_cap_source_unit","method","source","classification_code_sha256","classification_stock_sha256","spot_date"]
        if len(aggregate_rows)<150:raise RuntimeError(f"too few SW hierarchy aggregates: {len(aggregate_rows)}")
        write_csv(OUT/"sw-industry-aggregated-current.csv",aggregate_rows,fields)
        # Keep direct Legulegu L1 observations as an independent cross-check.
        l1_fields=["snapshot_date","level","industry_code","industry_name","parent_industry","member_count",
          "pe_static","pe_ttm","pb","dividend_yield","source","source_url","raw_file","raw_sha256"]
        # Never overwrite the last-good Legulegu snapshot with an empty file.
        if legu_rows:
            write_csv(OUT/"sw-industry-current.csv",legu_rows,l1_fields)
        pipeline_status="OK" if legu_audit.get("status")=="OK" else "PARTIAL"
        audit.update({"status":pipeline_status,"legulegu_l1":legu_audit,"sws_aggregation":sw_audit,
          "sws_aggregation_status":"OK" if len(aggregate_rows)>=150 else "PARTIAL",
          "aggregate_is_current":True,
          "aggregated_output":"data/a-share-valuation-v2/sw-industry-aggregated-current.csv",
          "aggregated_output_sha256":sha(OUT/"sw-industry-aggregated-current.csv"),
          "legulegu_output_sha256":sha(OUT/"sw-industry-current.csv")})
    except Exception as exc:
        audit["errors"]["collection"]=repr(exc)[:1000]
        audit["status"]="PARTIAL" if (OUT/"sw-industry-current.csv").exists() else "ERROR"
    audit["generated_at_utc"]=now.isoformat()
    (OUT/"sw-industry-current-audit.json").write_text(json.dumps(audit,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(audit,ensure_ascii=False,indent=2),flush=True)
    if audit["status"]=="ERROR":raise SystemExit("SW industry current valuation pipeline failed.")

if __name__=="__main__":main()
