#!/usr/bin/env python3
"""Fail-closed audit and backtest input QA for dividend-low-vol research."""
import csv, hashlib, json, math
from pathlib import Path
from datetime import date, datetime

ROOT=Path(__file__).resolve().parents[2]
RAW=ROOT/"data/research/dividend-low-vol/raw"
OUT=ROOT/"data/research/dividend-low-vol/audit"
ASSETS={"csi_dividend":"H00922","csi_dividend_lowvol":"H20269","csi_dividend_lowvol100":"H20955","csi300":"H00300","sp500_total_return":"SPTR"}

def digest(p):
 h=hashlib.sha256()
 with p.open("rb") as f:
  for b in iter(lambda:f.read(1048576),b""): h.update(b)
 return h.hexdigest()

def load(p,col):
 rows=[]
 with p.open(encoding="utf-8-sig",newline="") as f:
  r=csv.DictReader(f)
  if not {"date",col}.issubset(set(r.fieldnames or [])): raise ValueError("required columns: date,"+col)
  for n,x in enumerate(r,2):
   d=date.fromisoformat(x["date"][:10]); v=float(x[col])
   if not math.isfinite(v) or v<=0: raise ValueError(f"invalid value at row {n}")
   rows.append((d,v))
 rows.sort()
 ds=[x[0] for x in rows]
 if len(ds)!=len(set(ds)): raise ValueError("duplicate dates")
 if len(rows)<2: raise ValueError("fewer than two observations")
 if rows[0][0]>date(2006,12,31): raise ValueError("coverage starts after 2006")
 return rows

def stats(rows):
 rr=[rows[i][1]/rows[i-1][1]-1 for i in range(1,len(rows))]
 yrs=(rows[-1][0]-rows[0][0]).days/365.2425
 cagr=(rows[-1][1]/rows[0][1])**(1/yrs)-1
 # Annualization is provisional until frequency metadata is verified.
 freq=252 if (rows[-1][0]-rows[0][0]).days/len(rows)<2 else 12
 mu=sum(rr)/len(rr); vol=(sum((x-mu)**2 for x in rr)/(len(rr)-1))**.5*freq**.5
 peak=rows[0][1]; dd=0
 for _,v in rows: peak=max(peak,v); dd=min(dd,v/peak-1)
 return {"observations":len(rows),"start":str(rows[0][0]),"end":str(rows[-1][0]),"CAGR":cagr,"annualized_volatility":vol,"max_drawdown":dd,"sharpe_rf0_approx":(mu*freq/vol if vol else None)}

def main():
 OUT.mkdir(parents=True,exist_ok=True)
 report={"generated_utc":datetime.utcnow().isoformat()+"Z","assets":{},"failures":[]}
 for key,code in ASSETS.items():
  p=RAW/(key+".csv")
  if not p.exists(): report["failures"].append("MISSING "+str(p.relative_to(ROOT))); continue
  try:
   rows=load(p,"level")
   report["assets"][key]={"code":code,"currency":"USD" if key=="sp500_total_return" else "CNY","sha256":digest(p),"bytes":p.stat().st_size,"metrics_native":stats(rows)}
  except Exception as e: report["failures"].append(key+": "+str(e))
 fxp=RAW/"usd_cny.csv"
 if not fxp.exists(): report["failures"].append("MISSING usd_cny.csv")
 else:
  try:
   fx=load(fxp,"usdcny"); report["fx"]={"sha256":digest(fxp),"observations":len(fx),"start":str(fx[0][0]),"end":str(fx[-1][0])}
  except Exception as e: report["failures"].append("FX: "+str(e))
 report["status"]="PASS" if len(report["assets"])==5 and "fx" in report and not report["failures"] else "FAIL"
 (OUT/"qa_report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
 lines=["# 数据质量审计","",f"状态：{report['status']}","","## 失败项"]+["- "+x for x in report["failures"]]
 lines+=["","## 已接收文件"]+[f"- {k}: {v['metrics_native']['observations']}行；{v['metrics_native']['start']}—{v['metrics_native']['end']}；SHA256 {v['sha256']}" for k,v in report["assets"].items()]
 (OUT/"qa_report.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
 print(json.dumps({"status":report["status"],"failures":report["failures"]},ensure_ascii=False))
 if report["status"]!="PASS": raise SystemExit(2)
if __name__=="__main__": main()
