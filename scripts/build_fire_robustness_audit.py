#!/usr/bin/env python3
"""Historical regime, correlation, block-length and deterministic FIRE stress audit."""
from __future__ import annotations
import csv,json,math,statistics,hashlib
from pathlib import Path
from datetime import datetime,timezone
ROOT=Path(__file__).resolve().parents[1]
MATRIX=ROOT/"data/investment-monthly-estimated.csv"
FIRE=ROOT/"data/investment-portfolio-stress-fire-estimated.json"
OUT=ROOT/"data/fire-robustness-audit.json"
FIELDS={"a_broad":"csi300_total_return_pct","a_dividend":"cn_dividend_total_return_cny_pct","hk":"hang_seng_estimated_proxy_total_return_cny_pct","us":"sp500_total_return_cny_pct","bond":"china_bond_wealth_return_cny_pct","gold":"gold_cny_return_pct","cash":"cny_cash_total_return_estimated_pct","cpi":"china_cpi_mom_pct"}
EQUITY={"a_broad":20/52,"a_dividend":14/52,"hk":8/52,"us":10/52}
REGIMES={"2006_2012":("2006-02","2012-12"),"2013_2019":("2013-01","2019-12"),"2020_2026":("2020-01","2026-10")}
def num(x): 
 try: 
  v=float(x); return v if math.isfinite(v) else None
 except (TypeError,ValueError): return None
def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def weights(eq):
 w={k:v*eq for k,v in EQUITY.items()};w.update(bond=.80-eq,gold=.10,cash=.10);return w
def pct(x,p):
 a=sorted(x)
 if not a:return None
 z=(len(a)-1)*p;lo=int(z);hi=math.ceil(z)
 return a[lo] if lo==hi else a[lo]*(hi-z)+a[hi]*(z-lo)
def corr(xs,ys):
 if len(xs)<3:return None
 mx=sum(xs)/len(xs);my=sum(ys)/len(ys)
 vx=sum((x-mx)**2 for x in xs);vy=sum((y-my)**2 for y in ys)
 if vx<=0 or vy<=0:return None
 return sum((x-mx)*(y-my) for x,y in zip(xs,ys))/math.sqrt(vx*vy)
def hist_metrics(rows,w):
 current=dict(w);returns=[];nav=peak=1.;dd=0.
 prev_year=None
 for r in rows:
  year=int(r["date"][:4])
  turnover_factor=1.0
  if prev_year is not None and year!=prev_year:
   turnover=sum(abs(w[k]-current[k]) for k in w)/2
   turnover_factor=max(0,1-turnover*.001)
   nav*=turnover_factor
   current=dict(w)
  nominal=sum(current[k]*r[k] for k in w)
  real=(1+nominal)/(1+r["cpi"])-1
  net_real=(1+real)*turnover_factor-1
  returns.append(net_real);nav*=1+real;peak=max(peak,nav);dd=min(dd,nav/peak-1)
  total=1+nominal
  if total>0: current={k:current[k]*(1+r[k])/total for k in w}
  prev_year=year
 gross=math.prod(1+x for x in returns) if returns else 0
 ann=gross**(12/len(returns))-1 if gross>0 and returns else -1
 vol=statistics.stdev(returns)*math.sqrt(12) if len(returns)>1 else 0
 return {"months":len(returns),"annualized_real_return":ann,"annualized_real_volatility":vol,"max_drawdown":dd,"terminal_real_wealth_multiple":nav,"worst_month_real_return":min(returns) if returns else None}
def scenario_value(name,year):
 base={"a_broad":.055,"a_dividend":.06,"hk":.055,"us":.07,"bond":.035,"gold":.035,"cash":.02,"cpi":.025}
 if name=="low_real_return_50y": return {"a_broad":.035,"a_dividend":.04,"hk":.03,"us":.045,"bond":.025,"gold":.03,"cash":.015,"cpi":.025}
 if name=="long_stagnation_10y" and year<=10: return {"a_broad":.01,"a_dividend":.015,"hk":0.0,"us":.02,"bond":.015,"gold":.02,"cash":.01,"cpi":.03}
 if name=="high_inflation_5y" and year<=5: return {"a_broad":.04,"a_dividend":.045,"hk":.035,"us":.045,"bond":.01,"gold":.06,"cash":.02,"cpi":.06}
 if name=="equity_bond_correlation_shock_2y" and year<=2: return {"a_broad":-.25,"a_dividend":-.2,"hk":-.3,"us":-.25,"bond":-.12,"gold":-.1,"cash":.01,"cpi":.045}
 if name=="deep_recession_then_recovery":
  if year==1:return {"a_broad":-.4,"a_dividend":-.3,"hk":-.35,"us":-.3,"bond":.02,"gold":.08,"cash":.01,"cpi":-.01}
  if year==2:return {"a_broad":.05,"a_dividend":.06,"hk":.04,"us":.07,"bond":.04,"gold":0.0,"cash":.01,"cpi":0.0}
 return base
def simulate(eq,scenario,dynamic):
 w=weights(eq);current=dict(w);nav=4_000_000;spend=80_000;total_spent=0.;ruin_year=None;minimum=nav
 for year in range(1,51):
  x=scenario_value(scenario,year)
  if year>1:
   turnover=sum(abs(w[k]-current[k]) for k in w)/2
   nav*=max(0,1-turnover*.001);current=dict(w)
  nominal=sum(current[k]*x[k] for k in w)
  real=(1+nominal)/(1+x["cpi"])-1
  nav*=max(0,1+real)
  minimum=min(minimum,nav)
  if 1+nominal>0:
   current={k:current[k]*(1+x[k])/(1+nominal) for k in w}
  paid=min(spend,max(0,nav));total_spent+=paid;nav-=paid
  if paid+1e-8<spend or nav<=1e-8:
   ruin_year=year;nav=0;break
  if dynamic:
   rate=spend/(nav+paid) if nav+paid>0 else 0
   if rate>.035:spend=max(60_000,spend*.90)
   elif rate<.025:spend=min(88_000,spend*1.05)
 return {"equity_weight":eq,"spending_mode":"dynamic" if dynamic else "fixed","initial_capital_rmb":4_000_000,"initial_annual_real_spending_rmb":80_000,"depleted":ruin_year is not None,"depletion_year":ruin_year,"ending_real_wealth_rmb":nav,"cumulative_real_consumption_rmb":total_spent,"minimum_real_wealth_rmb":minimum,"is_probability":False}
def main():
 with MATRIX.open(encoding="utf-8-sig",newline="") as f: raw=list(csv.DictReader(f))
 rows=[]
 for x in raw:
  z={"date":x["date"]}
  for k,field in FIELDS.items(): z[k]=num(x.get(field))/100 if num(x.get(field)) is not None else None
  if all(v is not None for k,v in z.items() if k!="date"): rows.append(z)
 if len(rows)!=249: raise SystemExit(f"Expected 249 complete observations, got {len(rows)}")
 regimes={}
 for rn,(lo,hi) in REGIMES.items():
  sample=[r for r in rows if lo<=r["date"]<=hi]
  correlations={}
  for left,right in (("a_broad","bond"),("a_dividend","bond"),("hk","bond"),("us","bond"),("a_broad","gold"),("us","gold")):
   correlations[left+"__"+right]=corr([r[left] for r in sample],[r[right] for r in sample])
  regimes[rn]={"period":[lo,hi],"observations":len(sample),"portfolio_metrics":{str(eq):hist_metrics(sample,weights(eq)) for eq in (.42,.45,.52)},"asset_correlations":correlations,"note":"Subperiods are descriptive historical regimes, not independently sampled future distributions."}
 fire=json.loads(FIRE.read_text(encoding="utf-8"))
 blocks=fire.get("fire_comparison_42_45_52_common_paths",{}).get("blocks",{})
 block_sensitivity={}
 for eq in ("42_equity","45_equity","52_equity"):
  block_sensitivity[eq]={}
  for mode in ("fixed","dynamic"):
   vals={b:blocks.get(b,{}).get("allocations",{}).get(eq,{}).get(mode,{}).get("depletion_share") for b in ("12","24","36")}
   good=[x for x in vals.values() if isinstance(x,(int,float))]
   block_sensitivity[eq][mode]={"depletion_share_by_block_months":vals,"range":max(good)-min(good) if good else None,"paths_per_block":fire.get("fire_comparison_42_45_52_common_paths",{}).get("paths_per_cell"),"interpretation":"Monte Carlo sampling error only; not the uncertainty from the finite historical source sample."}
 scenarios=["low_real_return_50y","long_stagnation_10y","high_inflation_5y","equity_bond_correlation_shock_2y","deep_recession_then_recovery"]
 deterministic={}
 for name in scenarios:
  deterministic[name]={"assumptions":"Explicit deterministic stress path; not a forecast and not a probability.","results":[simulate(eq,name,dyn) for eq in (.42,.45,.52) for dyn in (False,True)]}
 output={"schema_version":"1.0.0","generated_at":datetime.now(timezone.utc).isoformat(timespec="seconds"),"source_matrix_sha256":sha(MATRIX),"source_fire_sha256":sha(FIRE),"sample":{"months":len(rows),"start":rows[0]["date"],"end":rows[-1]["date"],"regime_count":len(regimes)},"historical_regimes":regimes,"block_length_sensitivity":block_sensitivity,"deterministic_50y_stress_scenarios":deterministic,"methodology":{"historical_rebalance":"Annual calendar-year target-weight reset with 10bp one-way turnover cost; monthly portfolio weights drift between resets.","risk_metrics":"Monthly real returns use (1+nominal portfolio return)/(1+China CPI)-1.","correlation":"Pearson correlation of monthly nominal CNY sleeve returns within each historical subperiod.","deterministic_spending":"Year-end real-RMB withdrawal; dynamic mode uses 10% cuts above 3.5% withdrawal rate and 5% increases below 2.5%, bounded at 75%-110% of initial real spending.","not_a_probability":"Deterministic scenario outcomes are single-path stress calculations and must not be reported as failure probabilities."},"limitations":["249 observations span only one contiguous 20.75-year mixed-source panel.","Subperiods are short and share source-method limitations; they are not three independent histories.","Asset correlations are regime-sensitive and estimated from a small sample.","Block lengths 12/24/36 compare existing 10,000 common paths but cannot remove finite-sample uncertainty.","Deterministic stress assumptions are selected shocks, not forecasts or probability distributions."]}
 OUT.write_text(json.dumps(output,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
 print(json.dumps({"status":"PASS_ROBUSTNESS_AUDIT","months":len(rows),"regimes":list(regimes),"scenarios":scenarios,"block_lengths":["12","24","36"]},ensure_ascii=False))
if __name__=="__main__": main()
