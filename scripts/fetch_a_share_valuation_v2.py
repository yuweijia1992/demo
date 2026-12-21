#!/usr/bin/env python3
"""Collect current SW-industry valuation snapshots from Legulegu via AKShare.

This collector deliberately does not claim to have historical monthly sector
valuations. It preserves the last successful CSV when an upstream level fails.
"""
from __future__ import annotations
import csv, hashlib, json
from datetime import datetime, timezone
from pathlib import Path
import pandas as pd
import akshare as ak

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/"data/a-share-valuation-v2"
RAW=OUT/"raw"
RAW.mkdir(parents=True,exist_ok=True)

def sha(path):
    h=hashlib.sha256()
    with path.open("rb") as f:
        for b in iter(lambda:f.read(1024*1024),b""):h.update(b)
    return h.hexdigest()

def write_csv(path,rows,fields):
    with path.open("w",encoding="utf-8-sig",newline="") as f:
        w=csv.DictWriter(f,fieldnames=fields,extrasaction="ignore")
        w.writeheader();w.writerows(rows)

def col(df,*names):
    return next((x for x in names if x in df.columns),None)

def collect():
    now=datetime.now(timezone.utc)
    snapshot_date=now.astimezone().date().isoformat()
    audit={"source":"Legulegu SW industry overview via AKShare",
           "snapshot_date":snapshot_date,"levels":{},"errors":{}}
    all_rows=[]
    for level,fn in [(1,"index_first_info_sw"),(2,"index_second_info_sw"),(3,"index_third_info_sw")]:
        try:
            getter=getattr(ak,fn)
            df=getter()
            df=df.copy()
            df.columns=[str(x).strip() for x in df.columns]
            if df.empty: raise RuntimeError("empty response")
            code=col(df,"行业代码","指数代码","代码")
            name=col(df,"行业名称","指数名称","名称")
            parent=col(df,"上级行业","所属一级行业")
            members=col(df,"成份个数","成分个数","成份股数量")
            pe_static=col(df,"静态市盈率")
            pe_ttm=col(df,"TTM(滚动)市盈率","滚动市盈率")
            pb=col(df,"市净率")
            dy=col(df,"静态股息率","股息率")
            if not code or not name: raise RuntimeError("industry code/name columns missing")
            raw=RAW/f"sw-industry-current-level{level}.csv"
            df.to_csv(raw,index=False,encoding="utf-8-sig")
            for _,r in df.iterrows():
                industry_code=str(r.get(code,"")).strip()
                if not industry_code: continue
                all_rows.append({
                  "snapshot_date":snapshot_date,"level":level,"industry_code":industry_code,
                  "industry_name":str(r.get(name,"")).strip(),
                  "parent_industry":str(r.get(parent,"")).strip() if parent else "",
                  "member_count":r.get(members,"") if members else "",
                  "pe_static":r.get(pe_static,"") if pe_static else "",
                  "pe_ttm":r.get(pe_ttm,"") if pe_ttm else "",
                  "pb":r.get(pb,"") if pb else "",
                  "dividend_yield":r.get(dy,"") if dy else "",
                  "source":"Legulegu via AKShare "+fn,
                  "source_url":"https://legulegu.com/stockdata/sw-industry-overview",
                  "raw_file":str(raw.relative_to(ROOT)),"raw_sha256":sha(raw)})
            audit["levels"][str(level)]={"function":fn,"status":"OK",
              "rows":len(df),"unique_codes":int(df[code].nunique()),
              "raw_file":str(raw.relative_to(ROOT)),"raw_sha256":sha(raw),
              "fields":{"PE_STATIC":pe_static,"PE_TTM":pe_ttm,"PB":pb,"DIVIDEND_YIELD":dy}}
        except Exception as exc:
            audit["levels"][str(level)]={"function":fn,"status":"ERROR","error":repr(exc)[:500]}
            audit["errors"][str(level)]=repr(exc)[:500]
    # Level-1 snapshot is the minimum viable release; never replace with an empty file.
    level1=[r for r in all_rows if r["level"]==1]
    if len({r["industry_code"] for r in level1})>=25:
        fields=["snapshot_date","level","industry_code","industry_name","parent_industry","member_count",
          "pe_static","pe_ttm","pb","dividend_yield","source","source_url","raw_file","raw_sha256"]
        write_csv(OUT/"sw-industry-current.csv",all_rows,fields)
    audit["rows"]=len(all_rows)
    audit["level1_unique_codes"]=len({r["industry_code"] for r in level1})
    audit["status"]="OK" if len(audit["levels"])==3 and not audit["errors"] else ("PARTIAL" if level1 else "ERROR")
    audit["note"]="Current cross-sectional snapshot only; not a historical monthly valuation series. Failed levels do not overwrite last-good snapshot."
    audit["generated_at_utc"]=now.isoformat()
    (OUT/"sw-industry-current-audit.json").write_text(json.dumps(audit,ensure_ascii=False,indent=2),encoding="utf-8")
    return audit

def main():
    audit=collect()
    print(json.dumps(audit,ensure_ascii=False,indent=2),flush=True)
    if audit["status"]=="ERROR": raise SystemExit("SW level-1 current snapshot failed quality gate.")

if __name__=="__main__":main()
