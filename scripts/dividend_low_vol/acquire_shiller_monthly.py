#!/usr/bin/env python3
"""Acquire the openly published Shiller-derived monthly S&P total-return series.
This is a third-party monthly series, NOT official S&P DJI SPTR daily data.
"""
from pathlib import Path
from urllib.request import Request, urlopen
from datetime import date
import csv, hashlib, json

ROOT=Path(__file__).resolve().parents[2]
RAW=ROOT/"data/research/dividend-low-vol/raw"
RAW.mkdir(parents=True,exist_ok=True)
URL="https://firenum.com/data/shiller-monthly.csv"
src=RAW/"shiller_monthly_source.csv"
req=Request(URL,headers={"User-Agent":"Mozilla/5.0 dividend-low-vol-research/1.0"})
with urlopen(req,timeout=45) as r:
    payload=r.read()
src.write_bytes(payload)
digest=hashlib.sha256(payload).hexdigest()
rows=[]
with src.open(encoding="utf-8-sig",newline="") as f:
    reader=csv.DictReader(f)
    required={"year","month","nominalReturn","cpi"}
    if not required.issubset(set(reader.fieldnames or [])):
        raise SystemExit("Unexpected Shiller CSV schema: "+str(reader.fieldnames))
    for row in reader:
        d=date(int(row["year"]),int(row["month"]),1)
        ret=float(row["nominalReturn"])
        rows.append((d,ret))
rows.sort()
if len(rows)<240 or rows[-1][0]<date(2025,1,1):
    raise SystemExit("Shiller source coverage unexpectedly short; refusing to publish")
# The source reports monthly total returns, computed from monthly-average prices.
# Build a rebased total-return level, retaining the monthly frequency.
level=100.0
out=RAW/"sp500_total_return.csv"
with out.open("w",encoding="utf-8",newline="") as f:
    w=csv.writer(f); w.writerow(["date","level"])
    for d,ret in rows:
        level*=1+ret
        w.writerow([d.isoformat(),f"{level:.10f}"])
manifest={
 "source_url":URL,
 "source_name":"Firenum Shiller-derived monthly nominal total returns",
 "original_research_source":"Robert J. Shiller, Yale Online Data",
 "frequency":"monthly",
 "method":"Cumulative index level from nominalReturn; total return includes reinvested dividends",
 "limitation":"Not official SPTR. Monthly-average price construction is smoother than close-to-close index returns; not suitable for daily max drawdown.",
 "source_sha256":digest,
 "source_rows":len(rows),
 "coverage_start":str(rows[0][0]),
 "coverage_end":str(rows[-1][0]),
 "generated_file":"sp500_total_return.csv"
}
(RAW/"sp500_monthly_source_manifest.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding="utf-8")
print(json.dumps(manifest,ensure_ascii=False))
