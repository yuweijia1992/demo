#!/usr/bin/env python3
"""Build V1.2 PIT panel and audit artifacts. CAPE is a lagged proxy, not strict PIT."""
import csv,gzip,json,hashlib,datetime as dt,calendar
from pathlib import Path
from statistics import mean
P=Path("data/index-valuation")
def sha(p):
 h=hashlib.sha256()
 with open(p,"rb") as f:
  for b in iter(lambda:f.read(1<<20),b""):h.update(b)
 return h.hexdigest()
def rows(p,gz=False):
 op=gzip.open if gz else open
 with op(p,"rt",encoding="utf-8-sig",newline="") as f:return list(csv.DictReader(f))
def vintage(s):
 p=P/f"alfred-{s.lower()}-vintages.csv.gz"
 if not p.exists():return None,{"status":"MISSING","file":p.name}
 rr=rows(p,True); cols=[c for c in rr[0] if c.startswith(s+"_")]
 labels=[c[len(s)+1:] for c in cols]
 ok=bool(cols) and len(labels)==len(set(labels)) and all(len(x)==8 and x.isdigit() for x in labels)
 return ((rr,cols) if ok else None),{"status":"PASS" if ok else "FAIL","file":p.name,"rows":len(rr),"vintages":len(cols),"first":labels[0] if labels else None,"last":labels[-1] if labels else None,"sha256":sha(p) if ok else None}
def asof(rr,col,cut,avg=False):
 a=[]
 for r in rr:
  d=r.get("observation_date","");v=r.get(col,"")
  if d and d<=cut and v not in ("",".","nan","NaN"):
   try:a.append((d,float(v)))
   except:pass
 if not a:return None
 if avg:
  z=[v for d,v in a if d[:7]==cut[:7]]
  return mean(z) if z else None
 return max(a,key=lambda x:x[0])[1]
def pct(x,h):
 if x is None or len(h)<120:return None
 z=sorted(h);return 100*(sum(v<x for v in z)+.5*sum(v==x for v in z))/len(z)
def pct36(x,h):
 if x is None or len(h)<35:return None
 z=sorted(h);return 100*(sum(v<x for v in z)+.5*sum(v==x for v in z))/len(z)
def corr(x,y):
 if len(x)<3:return None
 mx=sum(x)/len(x);my=sum(y)/len(y)
 den=(sum((a-mx)**2 for a in x)*sum((b-my)**2 for b in y))**.5
 return None if den==0 else sum((a-mx)*(b-my) for a,b in zip(x,y))/den
def ranks(a):
 order=sorted(range(len(a)),key=lambda i:a[i]);out=[0.0]*len(a);i=0
 while i<len(order):
  j=i+1
  while j<len(order) and a[order[j]]==a[order[i]]:j+=1
  rank=(i+j-1)/2+1
  for k in range(i,j):out[order[k]]=rank
  i=j
 return out
def bootstrap_ci(x,y,block,seed=7,reps=500):
 import random
 if len(x)<max(12,block*3):return None
 rng=random.Random(seed);n=len(x);vals=[]
 for _ in range(reps):
  xx=[];yy=[]
  while len(xx)<n:
   st=rng.randrange(0,max(1,n-block+1))
   for k in range(st,min(n,st+block)):
    xx.append(x[k]);yy.append(y[k])
    if len(xx)>=n:break
  z=corr(xx,yy)
  if z is not None:vals.append(z)
 vals.sort()
 return [vals[int(.025*(len(vals)-1))],vals[int(.975*(len(vals)-1))]] if vals else None
def ddstats(rs):
 wealth=1.0;peak=1.0;worst=0.0;trough=False;recovered=True
 for r in rs:
  wealth*=1.0+r
  if wealth>=peak:
   if trough:recovered=True
   peak=wealth
  else:
   dd=wealth/peak-1.0
   if dd<worst:worst=dd;trough=True;recovered=False
 return worst,recovered
def main():
 audit={"generated_at_utc":dt.datetime.now(dt.timezone.utc).isoformat(),"files":{},"limitations":[]}
 data={}
 for fn in ["sp500-shiller-monthly.csv","sp500-long-run-total-return-monthly.csv"]:
  p=P/fn
  if p.exists():
   rr=rows(p);data[fn]=rr;audit["files"][fn]={"status":"PASS","rows":len(rr),"sha256":sha(p)}
  else:audit["files"][fn]={"status":"MISSING"}
 v={}
 for s in ["DFII10","NFCI","FEDFUNDS"]:
  x,info=vintage(s);v[s]=x;audit["files"][f"alfred-{s.lower()}-vintages.csv.gz"]=info
 cape={}
 for r in data.get("sp500-shiller-monthly.csv",[]):
  try:cape[r["date"][:7]]=float(r["sp500_cape"])
  except:pass
 ret={}
 for r in data.get("sp500-long-run-total-return-monthly.csv",[]):
  try:ret[r["month"][:7]]=float(r["total_return_decimal"])
  except:pass
 panel=[]
 if cape and ret and all(v.get(s) for s in v):
  for m in sorted(set(cape)&set(ret)):
   y,mo=map(int,m.split("-"));me=f"{y:04d}-{mo:02d}-{calendar.monthrange(y,mo)[1]:02d}";tag=me.replace("-","")
   prev=(dt.date(y,mo,1)-dt.timedelta(days=1)).strftime("%Y-%m")
   r={"month":m,"month_end":me,"cape_proxy_lag1m":cape.get(prev,""),"sp500_total_return_usd_nominal":ret[m],"cape_status":"PROXY_PIT_1M_LAG"}
   for s,(rr,cols) in v.items():
    col=f"{s}_{tag}"
    val=asof(rr,col,me,s=="DFII10") if col in cols else None
    r[s.lower()+"_pit"]="" if val is None else val
   panel.append(r)
 hist={k:[] for k in ["cape_proxy_lag1m","dfii10_pit","nfci_pit","fedfunds_pit"]}
 scores=[]
 for i,r in enumerate(panel):
  try:
   a=float(r["fedfunds_pit"]);b=float(panel[i-12]["fedfunds_pit"]) if i>=12 else None
   r["policy_direction_score"]="" if b is None else (0 if a-b<-.25 else 100 if a-b>.25 else 50)
  except:r["policy_direction_score"]=""
  ps={}
  for k,h in hist.items():
   try:x=float(r[k])
   except:x=None
   ps[k]=pct(x,h[-119:]+[x]) if x is not None else None
   if x is not None:h.append(x)
  if all(x is not None for x in ps.values()) and r["policy_direction_score"]!="":
   r["cape_pct"]=ps["cape_proxy_lag1m"];r["dfii10_pct"]=ps["dfii10_pit"];r["nfci_pct"]=ps["nfci_pit"];r["fedfunds_pct"]=ps["fedfunds_pit"]
   r["composite_score"]=.30*ps["cape_proxy_lag1m"]+.25*ps["dfii10_pit"]+.25*ps["nfci_pit"]+.10*ps["fedfunds_pit"]+.10*float(r["policy_direction_score"])
  else:r["composite_score"]=""
  try:s=float(r["composite_score"])
  except:r["risk_percentile"]="";r["risk_band"]="INSUFFICIENT_HISTORY";continue
  q=pct36(s,scores[-35:]+[s]) if len(scores)>=35 else None
  r["risk_percentile"]="" if q is None else q
  r["risk_band"]="INSUFFICIENT_HISTORY" if q is None else ("Q1" if q<20 else "Q2" if q<40 else "Q3" if q<60 else "Q4" if q<80 else "Q5")
  scores.append(s)
 if panel:
  out=P/"v12-monthly-panel.csv";fields=list(dict.fromkeys(k for r in panel for k in r))
  with open(out,"w",newline="",encoding="utf-8") as f:w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows(panel)
  audit["panel"]={"status":"BUILT","file":out.name,"rows":len(panel),"start":panel[0]["month"],"end":panel[-1]["month"],"sha256":sha(out)}
 else:audit["panel"]={"status":"NOT_BUILT","reason":"Required source files or ALFRED vintages missing"}
 # Forward outcomes and chronological holdout checks. These remain proxy research because CAPE is not strict PIT.
 oos={"status":"EXPLORATORY_PROXY_ONLY","split":{"train":0.60,"validation":0.20,"test":0.20},"horizons":{}}
 ret_months=sorted(ret);ret_ix={m:i for i,m in enumerate(ret_months)}
 scored=[]
 for r in panel:
  try:sc=float(r["composite_score"])
  except:continue
  scored.append((r,sc))
 for h in (12,36,60):
  samples=[]
  for j,(r,sc) in enumerate(scored):
   ix=ret_ix.get(r["month"])
   if ix is None or ix+h>=len(ret_months):continue
   fut=ret_months[ix+1:ix+h+1]
   if len(fut)!=h or any(m not in ret for m in fut):continue
   future_rs=[ret[m] for m in fut]
   total=1.0
   for v0 in future_rs:total*=1.0+v0
   maxdd,recovered=ddstats(future_rs)
   samples.append({"score_index":j,"month":r["month"],"score":sc,"risk_band":r.get("risk_band",""),"forward_return":total-1.0,"forward_max_drawdown":maxdd,"recovered_within_horizon":recovered})
  ns=len(samples);tr_end=int(ns*.60);va_end=int(ns*.80)
  for k,z in enumerate(samples):z["split"]="train" if k<tr_end else "validation" if k<va_end else "test"
  test=[z for z in samples if z["split"]=="test"]
  xs=[z["score"] for z in test];ys=[z["forward_return"] for z in test]
  item={"valid_samples_total":len(samples),"train_samples":sum(z["split"]=="train" for z in samples),"validation_samples":sum(z["split"]=="validation" for z in samples),"test_samples":len(test),"test_mean_forward_return":mean(ys) if ys else None,"test_median_forward_return":sorted(ys)[len(ys)//2] if ys else None,"test_negative_return_rate":sum(y<0 for y in ys)/len(ys) if ys else None,"test_mean_max_drawdown":mean([z["forward_max_drawdown"] for z in test]) if test else None,"test_unrecovered_rate":sum(not z["recovered_within_horizon"] for z in test)/len(test) if test else None,"test_pearson_score_return":corr(xs,ys),"test_spearman_score_return":corr(ranks(xs),ranks(ys)) if len(xs)>=3 else None,"block_bootstrap_3m_ci":bootstrap_ci(xs,ys,3),"block_bootstrap_6m_ci":bootstrap_ci(xs,ys,6),"block_bootstrap_12m_ci":bootstrap_ci(xs,ys,12),"test_by_risk_band":{}}
  for band in ("Q1","Q2","Q3","Q4","Q5"):
   yy=[z["forward_return"] for z in test if z["risk_band"]==band]
   item["test_by_risk_band"][band]={"n":len(yy),"mean_return":mean(yy) if yy else None,"negative_rate":sum(y<0 for y in yy)/len(yy) if yy else None}
  if len(test)<20:item["interpretation"]="样本不足20个，不作预测力判断"
  else:item["interpretation"]="探索性样本外结果；需结合区块Bootstrap区间及策略基准比较"
  oos["horizons"][str(h)]=item
 (P/"v12-oos-summary.json").write_text(json.dumps(oos,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
 pit={"CAPE":False,"DFII10":bool(v.get("DFII10")),"NFCI":bool(v.get("NFCI")),"FEDFUNDS":bool(v.get("FEDFUNDS")),"policy_direction":"derived from FEDFUNDS vintage"}
 strict_blockers=[]
 if not pit["CAPE"]:
  strict_blockers.append("CAPE vintage/release history is not available; the Shiller CAPE series is a current reconstructed historical series, and a one-month lag is not proof of historical public availability.")
 for factor in ("DFII10","NFCI","FEDFUNDS"):
  if not pit[factor]:
   strict_blockers.append(f"{factor} ALFRED vintage file is missing or invalid; configure the repository Actions secret FRED_API_KEY and rerun the vintage collector.")
 audit["factor_pit_eligibility"]=pit
 audit["strict_blockers"]=strict_blockers
 audit["checks"]={"macro_vintages_present":all(v.get(s) for s in v),"panel_built":bool(panel),"all_five_factor_inputs_strict_pit":False,"strict_v12_pass":False}
 audit["limitations"]=["CAPE historical values are available but no release/vintage archive was established; one-month lag is only a proxy, not strict PIT.","No score or strategy can pass the strict publication gate while CAPE availability is not historically verified.","No missing values are interpolated or forward-filled.","S&P total returns are USD nominal Shiller monthly-average-price returns; not RMB returns or month-end close returns."]
 (P/"v12-historical-data-audit.json").write_text(json.dumps(audit,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
 manifest={}
 for p in sorted(P.iterdir()):
  if p.is_file() and p.name!="v12-sha256-manifest.json":manifest[p.name]={"sha256":sha(p),"bytes":p.stat().st_size}
 (P/"v12-sha256-manifest.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
 latest=next((r for r in reversed(panel) if r.get("composite_score") not in ("",None)),None)
 payload={"generated_at_utc":audit["generated_at_utc"],"gate":"NOT_PASSED_STRICT_PIT","decision_use_status":"EXPLORATORY_ONLY_NOT_A_STRICT_PIT_SIGNAL","pit":pit,"checks":audit["checks"],"strict_blockers":strict_blockers,"panel":audit["panel"],"latest_proxy_signal":latest,"manifest":manifest}
 (P/"v12-dashboard.json").write_text(json.dumps(payload,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
 lines=["# V1.2 数据审计报告","","严格PIT验收：未通过。CAPE缺少历史发布日期/vintage档案。","","## 文件审计"]
 for k,x in audit["files"].items():lines.append(f"- {k}: {json.dumps(x,ensure_ascii=False)}")
 lines += ["","## PIT状态",json.dumps(pit,ensure_ascii=False,indent=2),"","## 限制"]+["- "+x for x in audit["limitations"]]
 (P/"V12-AUDIT-REPORT.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
 print(json.dumps({"checks":audit["checks"],"pit":pit,"panel":audit["panel"],"latest_proxy":latest},ensure_ascii=False,indent=2))
if __name__=="__main__":main()
