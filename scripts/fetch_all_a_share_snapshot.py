#!/usr/bin/env python3
"""Fetch a broad current A-share valuation cross-section from Eastmoney via AKShare.

This is a dated market snapshot, NOT historical PIT valuation data. It is kept
separate from historical monthly valuation series and includes the exact
retrieval timestamp, source fields, row counts and SHA256.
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
URL="https://quote.eastmoney.com/center/gridlist.html#hs_a_board"

def sha(p):
    h=hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda:f.read(1024*1024),b""):h.update(b)
    return h.hexdigest()

def main():
    now=datetime.now(timezone.utc)
    frame=ak.stock_zh_a_spot_em()
    frame=frame.copy()
    frame.columns=[str(c).strip() for c in frame.columns]
    aliases={
      "code":["代码","证券代码"],"name":["名称","证券简称"],
      "price":["最新价","最新"],"change_pct":["涨跌幅"],
      "pe_dynamic":["市盈率-动态","动态市盈率","市盈率(动态)"],
      "pb":["市净率","市净率(MRQ)"],"ps_dynamic":["市销率-动态","市销率"],
      "turnover":["换手率"],"total_mv":["总市值"],"float_mv":["流通市值"],
      "volume":["成交量"],"amount":["成交额"]
    }
    selected={}
    for key,candidates in aliases.items():
        selected[key]=next((c for c in candidates if c in frame.columns),None)
    if not selected["code"] or not selected["name"]:
        raise RuntimeError(f"stock_zh_a_spot_em schema changed: {list(frame.columns)}")
    out=[]
    for _,r in frame.iterrows():
        code=str(r.get(selected["code"],"")).strip()
        name=str(r.get(selected["name"],"")).strip()
        if not code or code.lower()=="nan": continue
        row={"code":code,"name":name,"as_of_date":now.astimezone().date().isoformat(),
             "retrieved_at_utc":now.isoformat(),"market":"A-share","source":"Eastmoney stock_zh_a_spot_em via AKShare",
             "source_url":URL}
        for key,col in selected.items():
            if key in ("code","name") or not col: continue
            val=r.get(col)
            if pd.isna(val): val=""
            row[key]=val
        row["pe_field"]=selected["pe_dynamic"] or ""
        row["pb_field"]=selected["pb"] or ""
        out.append(row)
    if not out: raise RuntimeError("A-share spot snapshot returned zero rows")
    raw=RAW/"all-a-share-spot-source.csv"
    frame.to_csv(raw,index=False,encoding="utf-8-sig")
    target=OUT/"all-a-share-current-snapshot.csv"
    fields=["code","name","as_of_date","retrieved_at_utc","price","change_pct","pe_dynamic","pb","ps_dynamic",
            "turnover","total_mv","float_mv","volume","amount","pe_field","pb_field","market","source","source_url"]
    with target.open("w",encoding="utf-8-sig",newline="") as f:
        w=csv.DictWriter(f,fieldnames=fields,extrasaction="ignore");w.writeheader();w.writerows(out)
    audit={"status":"OK","source":"Eastmoney stock_zh_a_spot_em via AKShare","source_url":URL,
           "retrieved_at_utc":now.isoformat(),"as_of_date":now.astimezone().date().isoformat(),
           "rows":len(out),"unique_codes":len({x["code"] for x in out}),
           "duplicate_codes":len(out)-len({x["code"] for x in out}),
           "fields":selected,"raw_file":str(raw.relative_to(ROOT)),"raw_sha256":sha(raw),
           "output_file":str(target.relative_to(ROOT)),"output_sha256":sha(target),
           "limitations":["当前截面快照，不是历史估值序列或点时数据库。",
             "PE为数据源动态市盈率字段，非本系统重新计算的滚动TTM；PB口径沿用来源字段。",
             "ST、停牌、亏损公司及缺失估值字段均保留或为空，不自动填补。",
             "行情接口存在延迟与字段变更风险；使用时检查retrieved_at_utc和审计。"]}
    (OUT/"all-a-share-snapshot-audit.json").write_text(json.dumps(audit,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(audit,ensure_ascii=False,indent=2),flush=True)

if __name__=="__main__":main()
