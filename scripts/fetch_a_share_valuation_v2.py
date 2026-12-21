#!/usr/bin/env python3
"""Collect extended A-share index and SW-industry valuation histories.

Sources are deliberately kept separate:
- FundDB/AKShare: additional broad-index PE/PB/dividend-yield history.
- SW Research/AKShare: monthly industry PE/PB snapshots by exact index code.

No index histories are stitched across providers, no interpolation/forward-fill,
and no historical constituent membership is inferred from today's taxonomy.
"""
from __future__ import annotations
import csv, hashlib, json, time
from datetime import datetime, timezone
from pathlib import Path
import pandas as pd
import akshare as ak

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/a-share-valuation-v2"
RAW = OUT / "raw"
RAW.mkdir(parents=True, exist_ok=True)
CUTOFF = (pd.Timestamp.today().to_period("M") - 1).strftime("%Y-%m")
TARGET_INDEXES = {
    "创业板指": {"code":"399006","asset":"创业板指"},
    "科创50": {"code":"000688","asset":"科创50"},
    "中证A500": {"code":"000510","asset":"中证A500"},
    "中证红利": {"code":"000922","asset":"中证红利"},
    "红利低波": {"code":"H30269","asset":"红利低波"},
}
ALIASES = {
    "PE_TTM": ["市盈率TTM","滚动市盈率","PE-TTM","市盈率"],
    "PB": ["市净率","PB"],
    "DIVIDEND_YIELD": ["股息率","股息率(%)","股息率%"],
}

def sha(path):
    h=hashlib.sha256()
    with path.open("rb") as f:
        for b in iter(lambda:f.read(1024*1024),b""): h.update(b)
    return h.hexdigest()

def norm_cols(df):
    x=df.copy()
    x.columns=[str(c).strip() for c in x.columns]
    return x

def pick_col(df, candidates, exclude=()):
    for c in candidates:
        if c in df.columns and c not in exclude: return c
    return None

def write_csv(path, rows, fields):
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open("w",encoding="utf-8-sig",newline="") as f:
        w=csv.DictWriter(f,fieldnames=fields,extrasaction="ignore")
        w.writeheader(); w.writerows(rows)

def collect_funddb():
    audit={"source":"FundDB via AKShare index_value_hist_funddb","cutoff_month":CUTOFF,"indexes":{},"errors":{}}
    out=[]
    try:
        names=norm_cols(ak.index_value_name_funddb())
        name_col=pick_col(names,["指数名称","名称","symbol","指数"])
        if not name_col: raise RuntimeError(f"cannot identify FundDB index-name column: {list(names.columns)}")
        available=[str(x).strip() for x in names[name_col].dropna().tolist()]
    except Exception as exc:
        audit["status"]="ERROR"; audit["error"]=repr(exc)
        # Preserve the last-good CSV when the upstream index-name request fails.
        (OUT/"extended-index-audit.json").write_text(json.dumps(audit,ensure_ascii=False,indent=2),encoding="utf-8")
        return audit
    for target,meta in TARGET_INDEXES.items():
        matches=[n for n in available if target in n]
        if not matches:
            audit["indexes"][target]={"status":"NOT_FOUND","available_name_count":len(available)}
            continue
        symbol=matches[0]; audit["indexes"][target]={"symbol":symbol,"code":meta["code"],"metrics":{}}
        for metric,indicator in [("PE_TTM","市盈率"),("PB","市净率"),("DIVIDEND_YIELD","股息率")]:
            try:
                df=norm_cols(ak.index_value_hist_funddb(symbol=symbol,indicator=indicator))
                if df.empty: raise RuntimeError("empty history")
                date_col=pick_col(df,["日期","date","Date","时间"])
                if not date_col: raise RuntimeError(f"date column missing: {list(df.columns)}")
                val_col=pick_col(df,[indicator,"平均值","value","数值"],exclude=(date_col,))
                if not val_col:
                    numeric=[c for c in df.columns if c!=date_col and pd.to_numeric(df[c],errors="coerce").notna().mean()>.7]
                    if not numeric: raise RuntimeError(f"value column missing: {list(df.columns)}")
                    val_col=numeric[0]
                raw=RAW/f"funddb_{meta['code']}_{metric.lower()}.csv"
                df.to_csv(raw,index=False,encoding="utf-8-sig")
                x=df[[date_col,val_col]].copy()
                x.columns=["observed_date","value"]
                x["observed_date"]=pd.to_datetime(x["observed_date"],errors="coerce")
                x["value"]=pd.to_numeric(x["value"],errors="coerce")
                x=x.dropna().sort_values("observed_date")
                x=x[x["observed_date"].dt.strftime("%Y-%m")<=CUTOFF]
                x["date"]=x["observed_date"].dt.strftime("%Y-%m")
                x=x.groupby("date",as_index=False).tail(1)
                for _,r in x.iterrows():
                    out.append({"date":r["date"],"asset":meta["asset"],"index_code":meta["code"],"metric":metric,
                        "value":float(r["value"]),"observed_date":r["observed_date"].strftime("%Y-%m-%d"),
                        "source":"FundDB via AKShare index_value_hist_funddb",
                        "source_url":"https://funddb.cn/site/index","source_field":val_col,
                        "raw_file":str(raw.relative_to(ROOT)),"raw_sha256":sha(raw)})
                audit["indexes"][target]["metrics"][metric]={"status":"OK","rows":len(x),
                    "first_month":x["date"].min() if len(x) else None,"last_month":x["date"].max() if len(x) else None,
                    "source_field":val_col,"raw_file":str(raw.relative_to(ROOT)),"raw_sha256":sha(raw)}
            except Exception as exc:
                audit["indexes"][target]["metrics"][metric]={"status":"ERROR","error":repr(exc)}
                audit["errors"][f"{meta['code']}_{metric}"]=repr(exc)
            time.sleep(.35)
    fields=["date","asset","index_code","metric","value","observed_date","source","source_url","source_field","raw_file","raw_sha256"]
    if out:
        write_csv(OUT/"extended-index-valuations.csv",out,fields)
    audit["rows"]=len(out); audit["status"]="OK" if out and not audit["errors"] else ("PARTIAL" if out else "ERROR")
    audit["generated_at_utc"]=datetime.now(timezone.utc).isoformat()
    (OUT/"extended-index-audit.json").write_text(json.dumps(audit,ensure_ascii=False,indent=2),encoding="utf-8")
    return audit

def collect_sw_industries():
    audit={"source":"申万宏源研究月报表 via AKShare index_analysis_monthly_sw",
           "method":"exact index code + monthly report; PE and PB source fields are retained as reported, not relabelled TTM",
           "cutoff_month":CUTOFF,"levels":{},"errors":{}}
    try:
        dates=norm_cols(ak.index_analysis_week_month_sw(symbol="month"))
        date_col=pick_col(dates,["date","日期"])
        if not date_col: raise RuntimeError(f"date list schema changed: {list(dates.columns)}")
        month_dates=pd.to_datetime(dates[date_col],errors="coerce").dropna().sort_values()
        month_dates=[d for d in month_dates if d.strftime("%Y-%m")<=CUTOFF]
        # Fifteen years cover the 10Y rolling percentile plus a stability buffer.
        month_dates=month_dates[-180:]
    except Exception as exc:
        audit["status"]="ERROR"; audit["error"]=repr(exc)
        (OUT/"sw-industry-audit.json").write_text(json.dumps(audit,ensure_ascii=False,indent=2),encoding="utf-8")
        return audit
    all_rows=[]
    for level,symbol in [(1,"一级行业"),(2,"二级行业")]:
        level_rows=[]; raw_docs=[]; failures=[]
        for i,dt in enumerate(month_dates):
            day=dt.strftime("%Y%m%d")
            try:
                df=norm_cols(ak.index_analysis_monthly_sw(symbol=symbol,date=day))
                if df.empty:
                    failures.append({"date":day,"error":"empty response"}); continue
                raw=RAW/f"sw_{level}_{day}.csv"
                df.to_csv(raw,index=False,encoding="utf-8-sig")
                code_col=pick_col(df,["指数代码","行业代码","代码"])
                name_col=pick_col(df,["指数名称","行业名称","名称"])
                date_field=pick_col(df,["发布日期","日期","date"])
                pe_col=pick_col(df,["市盈率","PE"])
                pb_col=pick_col(df,["市净率","PB"])
                parent_col=pick_col(df,["上级行业","所属一级行业"])
                if not code_col or not name_col: raise RuntimeError(f"required industry columns missing: {list(df.columns)}")
                for _,r in df.iterrows():
                    code=str(r.get(code_col,"")).strip()
                    if not code: continue
                    for metric,col in [("PE_REPORTED",pe_col),("PB",pb_col)]:
                        value=pd.to_numeric(pd.Series([r.get(col) if col else None]),errors="coerce").iloc[0]
                        if pd.isna(value) or value<=0: continue
                        level_rows.append({"date":dt.strftime("%Y-%m"),"observed_date":str(r.get(date_field,day))[:10],
                            "level":level,"industry_code":code,"industry_name":str(r.get(name_col,"")).strip(),
                            "parent_industry":str(r.get(parent_col,"")).strip() if parent_col else "",
                            "metric":metric,"value":float(value),"source":"申万宏源研究月报表 via AKShare",
                            "source_url":"https://www.swsresearch.com/institute_sw/allIndex/analysisIndex",
                            "source_field":str(col),"raw_file":str(raw.relative_to(ROOT)),"raw_sha256":sha(raw)})
                raw_docs.append({"date":day,"rows":len(df),"raw_file":str(raw.relative_to(ROOT)),"raw_sha256":sha(raw)})
            except Exception as exc:
                failures.append({"date":day,"error":repr(exc)[:500]})
            if i%12==0: print(f"SW {symbol}: {i+1}/{len(month_dates)} months",flush=True)
            time.sleep(.25)
        level_rows.sort(key=lambda x:(x["industry_code"],x["metric"],x["date"]))
        filename=f"sw-industry-level{level}-monthly.csv"
        fields=["date","observed_date","level","industry_code","industry_name","parent_industry","metric","value","source","source_url","source_field","raw_file","raw_sha256"]
        if level_rows:
            write_csv(OUT/filename,level_rows,fields)
        groups={}
        for r in level_rows: groups.setdefault((r["industry_code"],r["metric"]),[]).append(r)
        audit["levels"][str(level)]={"label":symbol,"rows":len(level_rows),"series":len(groups),
            "months_requested":len(month_dates),"first_month":min((r["date"] for r in level_rows),default=None),
            "last_month":max((r["date"] for r in level_rows),default=None),
            "industry_codes":len({r["industry_code"] for r in level_rows}),
            "raw_month_files":len(raw_docs),"failed_months":failures,
            "output_file":f"data/a-share-valuation-v2/{filename}",
            "note":"No interpolation. Historical code/name is preserved per month; code changes are not stitched."}
        all_rows.extend(level_rows)
    audit["status"]="OK" if all_rows and not any(v.get("failed_months") for v in audit["levels"].values()) else ("PARTIAL" if all_rows else "ERROR")
    audit["generated_at_utc"]=datetime.now(timezone.utc).isoformat()
    (OUT/"sw-industry-audit.json").write_text(json.dumps(audit,ensure_ascii=False,indent=2),encoding="utf-8")
    return audit


def collect_sw_current():
    """Current 1/2/3-level SW industry valuation snapshot from Legulegu."""
    audit={"source":"Legulegu SW industry overview via AKShare",
           "snapshot_date":datetime.now().date().isoformat(),"levels":{},"errors":{}}
    out=[]
    configs=[(1,"index_first_info_sw"),(2,"index_second_info_sw"),(3,"index_third_info_sw")]
    for level,fn in configs:
        try:
            getter=getattr(ak,fn)
            df=norm_cols(getter())
            if df.empty: raise RuntimeError("empty response")
            raw=RAW/f"sw-industry-current-level{level}.csv"
            df.to_csv(raw,index=False,encoding="utf-8-sig")
            code_col=pick_col(df,["行业代码","指数代码","代码"])
            name_col=pick_col(df,["行业名称","指数名称","名称"])
            parent_col=pick_col(df,["上级行业","所属一级行业"])
            count_col=pick_col(df,["成份个数","成分个数","成份股数量"])
            pe_static=pick_col(df,["静态市盈率"])
            pe_ttm=pick_col(df,["TTM(滚动)市盈率","滚动市盈率"])
            pb_col=pick_col(df,["市净率"])
            dy_col=pick_col(df,["静态股息率","股息率"])
            if not code_col or not name_col: raise RuntimeError(f"missing code/name columns: {list(df.columns)}")
            for _,r in df.iterrows():
                code=str(r.get(code_col,"")).strip()
                if not code: continue
                out.append({"snapshot_date":audit["snapshot_date"],"level":level,
                    "industry_code":code,"industry_name":str(r.get(name_col,"")).strip(),
                    "parent_industry":str(r.get(parent_col,"")).strip() if parent_col else "",
                    "member_count":r.get(count_col,"") if count_col else "",
                    "pe_static":r.get(pe_static,"") if pe_static else "",
                    "pe_ttm":r.get(pe_ttm,"") if pe_ttm else "",
                    "pb":r.get(pb_col,"") if pb_col else "",
                    "dividend_yield":r.get(dy_col,"") if dy_col else "",
                    "source":"Legulegu via AKShare "+fn,
                    "source_url":"https://legulegu.com/stockdata/sw-industry-overview",
                    "raw_file":str(raw.relative_to(ROOT)),"raw_sha256":sha(raw)})
            audit["levels"][str(level)]={"function":fn,"status":"OK","rows":len(df),
                "unique_codes":int(df[code_col].nunique()),"raw_file":str(raw.relative_to(ROOT)),
                "raw_sha256":sha(raw),"fields":{"PE_STATIC":pe_static,"PE_TTM":pe_ttm,"PB":pb_col,"DIVIDEND_YIELD":dy_col}}
        except Exception as exc:
            audit["levels"][str(level)]={"function":fn,"status":"ERROR","error":repr(exc)[:500]}
            audit["errors"][str(level)]=repr(exc)[:500]
    if out:
        fields=["snapshot_date","level","industry_code","industry_name","parent_industry","member_count",
            "pe_static","pe_ttm","pb","dividend_yield","source","source_url","raw_file","raw_sha256"]
        write_csv(OUT/"sw-industry-current.csv",out,fields)
    audit["rows"]=len(out)
    audit["status"]="OK" if len(audit["levels"])==3 and not audit["errors"] else ("PARTIAL" if out else "ERROR")
    audit["note"]="Current cross-sectional snapshot only. It is not a historical monthly valuation series; no historical percentiles are inferred."
    audit["generated_at_utc"]=datetime.now(timezone.utc).isoformat()
    (OUT/"sw-industry-current-audit.json").write_text(json.dumps(audit,ensure_ascii=False,indent=2),encoding="utf-8")
    return audit

def main():
    audit=collect_sw_current()
    print(json.dumps({"sw_industry_current":audit},ensure_ascii=False,indent=2),flush=True)
    if audit.get("status")=="ERROR": raise SystemExit("All SW current industry collectors failed.")

if __name__=="__main__": main()
