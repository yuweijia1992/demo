#!/usr/bin/env python3
"""Annual-rebalanced portfolio stress tests and 50-year FIRE simulations on a modelled panel.

The upstream estimated matrix has documented alternative-source substitutions and
explicit modelled values. This simulation engine performs no further gap filling; it
samples contiguous blocks from the complete estimated common-month panel.
"""
from __future__ import annotations
import csv, json, math, random, statistics, hashlib
from pathlib import Path
from datetime import datetime

ROOT=Path(__file__).resolve().parents[1]
MATRIX=ROOT/"data/investment-monthly-estimated.csv"
OUT=ROOT/"data/investment-portfolio-stress-fire-estimated.json"
FIELDS={
 "a_broad":"csi300_total_return_pct",
 "a_dividend":"cn_dividend_total_return_cny_pct",
 "hk":"hang_seng_estimated_proxy_total_return_cny_pct",
 "us":"sp500_total_return_cny_pct",
 "bond":"china_bond_wealth_return_cny_pct",
 "gold":"gold_cny_return_pct",
 "cash":"cny_cash_total_return_estimated_pct",
 "cpi":"china_cpi_mom_pct"
}
EQUITY_BASE={"a_broad":20/52,"a_dividend":14/52,"hk":8/52,"us":10/52}
def f(x):
 try:
  v=float(x); return v if math.isfinite(v) else None
 except (TypeError,ValueError): return None
def monthno(s):
 y,m=map(int,s.split("-")); return y*12+m-1
def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def pct(x,p):
 if not x:return None
 a=sorted(x); z=(len(a)-1)*p; lo=int(z); hi=math.ceil(z)
 return a[lo] if lo==hi else a[lo]*(hi-z)+a[hi]*(z-lo)
def make_weights(eq):
 w={k:v*eq for k,v in EQUITY_BASE.items()}
 w.update(bond=.80-eq,gold=.10,cash=.10)
 return w
def contiguous(rows):
 out=[]; cur=[]; prev=None
 for r in rows:
  n=monthno(r["date"])
  if prev is not None and n!=prev+1:
   if cur:out.append(cur)
   cur=[]
  cur.append(r);prev=n
 if cur:out.append(cur)
 return out
def portfolio_path(rows,w,annual=True,cost_bps=0):
 """Return real monthly returns; target weights are reset each calendar year."""
 vals=[]; current=dict(w); last_year=None
 for r in rows:
  year=int(r["date"][:4])
  if annual and last_year is not None and year!=last_year:
   turnover=sum(abs(w[k]-current[k]) for k in w)/2
   # cost paid at rebalance from portfolio NAV; cost is one-way turnover x bps.
   reb_cost=turnover*cost_bps/10000
   current=dict(w)
  else: reb_cost=0
  nom=sum(current[k]*r[k] for k in w)
  nom-=reb_cost
  real=(1+nom)/(1+r["cpi"])-1
  vals.append(real)
  growth=1+nom
  if growth<=0: growth=1e-9
  drift={k:current[k]*(1+r[k])/growth for k in w}
  current=drift
  last_year=year
 return vals
def summary_real(rows,w,cost):
 allp=[]; worst=0
 for seg in contiguous(rows):
  rr=portfolio_path(seg,w,True,cost); allp.append(rr); 
  wealth=peak=1; dd=0
  for x in rr:
   wealth*=1+x;peak=max(peak,wealth);dd=min(dd,wealth/peak-1)
  worst=min(worst,dd)
 wins={}
 for h in (36,60,120):
  a=[]
  for seg in allp:
   for j in range(h,len(seg)+1):
    q=seg[j-h:j];g=math.prod(1+x for x in q)
    a.append(g**(12/h)-1 if g>0 else -1)
  wins[str(h)]={"windows":len(a),"annualized_median":statistics.median(a) if a else None,
   "annualized_p05":pct(a,.05),"negative_window_share":sum(x<0 for x in a)/len(a) if a else None}
 return {"segments":len(allp),"observations":sum(map(len,allp)),"worst_segment_max_drawdown":worst,
  "horizons":wins}
def bootstrap_fire(segments,w,cost_bps,initial,spend,block,paths=4000,seed=20261209):
 """50-year real-RMB withdrawal simulation; first withdrawal at year-end month 12."""
 eligible=[s for s in segments if len(s)>=block]
 if not eligible:return None
 pool=[]
 for s in eligible:
  pool.extend([[f(r[FIELDS[k]])/100 for k in w]+[f(r[FIELDS["cpi"]])/100] for r in s])
 # For bootstrap preserve common-month dependence and avoid crossing data gaps.
 rng=random.Random(seed+int(sum(w.values())*1000)+block+int(spend))
 ruined=0; endings=[]; ruin_years=[]; min_balances=[]
 for _ in range(paths):
  nav=initial; annual_withdraw=spend; months=[]; chosen=rng.choice(eligible)
  while len(months)<600:
   s=chosen
   start=rng.randrange(len(s)-block+1)
   months.extend(s[start:start+block])
   if len(months)>=600:break
  months=months[:600]
  wcur=dict(w); last_year=0; min_nav=nav; ruin=None
  for t,obs in enumerate(months,1):
   rs={k:f(obs[FIELDS[k]])/100 for k in w}
   cpi=f(obs[FIELDS["cpi"]])/100
   if any(v is None for v in rs.values()) or cpi is None:continue
   year=(t-1)//12
   if year!=last_year and t>1:
    turnover=sum(abs(w[k]-wcur[k]) for k in w)/2
    nav*=max(0,1-turnover*cost_bps/10000)
    wcur=dict(w);last_year=year
   nominal=sum(wcur[k]*rs[k] for k in w)
   nav*=max(0,1+nominal)
   # drift weights to reflect market movements until annual rebalance
   total=1+nominal
   if total>0:wcur={k:wcur[k]*(1+rs[k])/total for k in w}
   if t%12==0:
    nav-=annual_withdraw
    annual_withdraw*=1+cpi if False else 1
   # CPI adjustment is handled in real terms: spend stays constant in today's RMB.
   if nav<=0:
    ruin=math.ceil(t/12);nav=0;break
   min_nav=min(min_nav,nav)
  if ruin is not None:ruined+=1;ruin_years.append(ruin)
  endings.append(nav);min_balances.append(min_nav)
 return {"paths":paths,"block_months":block,"initial_capital_rmb":initial,
  "initial_annual_spending_rmb":spend,"real_spending_constant":True,"transaction_cost_bps":cost_bps,
  "depletion_share":ruined/paths,"median_ending_real_capital_rmb":statistics.median(endings),
  "ending_capital_p05_rmb":pct(endings,.05),"ending_capital_p95_rmb":pct(endings,.95),
  "median_depletion_year":statistics.median(ruin_years) if ruin_years else None,
  "median_minimum_real_balance_rmb":statistics.median(min_balances)}
def fire_paths(segments,w,cost_bps,initial,spend,block,paths=1000,seed=20261209,inflation_floor_annual=None):
 eligible=[s for s in segments if len(s)>=block]
 if not eligible:return None
 rng=random.Random(seed+int(sum(w.values())*1000)+block+int(spend))
 ruin=0; ends=[]; years=[]
 for p in range(paths):
  nav=initial; wcur=dict(w); seq=[]
  while len(seq)<600:
   s=rng.choice(eligible);i=rng.randrange(len(s)-block+1);seq.extend(s[i:i+block])
  seq=seq[:600]; dead=None
  for t,r in enumerate(seq,1):
   rs={k:f(r[k]) for k in w}; cpi=f(r["cpi"])
   if any(v is None for v in rs.values()) or cpi is None:continue
   if t>1 and (t-1)%12==0:
    turn=sum(abs(w[k]-wcur[k]) for k in w)/2
    nav*=max(0,1-turn*cost_bps/10000);wcur=dict(w)
   pr=sum(wcur[k]*rs[k] for k in w)
   # Convert nominal portfolio return to real return. In the inflation stress,
   # impose a 5% annual CPI floor for the first 60 months.
   cpi_used=max(cpi,(1+inflation_floor_annual)**(1/12)-1) if inflation_floor_annual is not None and t<=60 else cpi
   real_pr=(1+pr)/(1+cpi_used)-1
   nav*=max(0,1+real_pr)
   if 1+pr>0:wcur={k:wcur[k]*(1+rs[k])/(1+pr) for k in w}
   if t%12==0:
    nav-=spend
   if nav<=0:
    dead=math.ceil(t/12);nav=0;break
  if dead:ruin+=1;years.append(dead)
  ends.append(nav)
 return {"paths":paths,"block_months":block,"initial_capital_rmb":initial,
  "initial_annual_spending_rmb":spend,"withdrawal_method":"fixed real spending in today's RMB; withdrawn annually at year-end",
  "inflation_stress_annual_floor":inflation_floor_annual,
  "annual_rebalancing":True,"transaction_cost_bps_one_way":cost_bps,
  "depletion_share":ruin/paths,"median_ending_real_capital_rmb":statistics.median(ends),
  "ending_capital_p05_rmb":pct(ends,.05),"ending_capital_p95_rmb":pct(ends,.95),
  "median_depletion_year":statistics.median(years) if years else None}

def worst_60m_window(rows,w):
    """Select the contiguous 60-month real-return window with the lowest compounded portfolio result."""
    candidates=[]
    for seg in contiguous(rows):
        if len(seg)<60: continue
        rr=portfolio_path(seg,w,True,10)
        for i in range(len(rr)-59):
            g=math.prod(1+x for x in rr[i:i+60])
            candidates.append((g,seg[i:i+60]))
    if not candidates: raise RuntimeError("No contiguous 60-month window for sequence-risk stress.")
    g,win=min(candidates,key=lambda z:z[0])
    return win,{"months":60,"start":win[0]["date"],"end":win[-1]["date"],
                "real_growth_factor":g,"real_return_pct":(g-1)*100}

def build_fire_path_plans(segments,block,paths,seed,horizon_months=600):
    """Pre-generate bootstrap block selections independently of portfolio weights."""
    eligible=[seg for seg in segments if len(seg)>=block]
    if not eligible:
        raise RuntimeError(f"No eligible historical segment for {block}-month blocks.")
    rng=random.Random(seed)
    plans=[]
    for _ in range(paths):
        chunks=[]; remaining=horizon_months
        while remaining>0:
            seg_idx=rng.randrange(len(eligible))
            seg=eligible[seg_idx]
            start=rng.randrange(len(seg)-block+1)
            take=min(block,remaining)
            chunks.append((seg_idx,start,take))
            remaining-=take
        plans.append(chunks)
    return plans


def fire_guardrail(segments,w,initial,spend,block,paths=10000,seed=20261209,
                   stress="none",dynamic=False,path_plans=None,first_year_shock_pct=0.0):
    """50y FIRE simulation with explicit pre/post-retirement worst-60m sequence overlays."""
    eligible=[s for s in segments if len(s)>=block]
    if not eligible:return None
    if not 0.0 <= float(first_year_shock_pct) < 1.0:
        raise ValueError("first_year_shock_pct must be in [0, 1).")
    worst,stress_meta=worst_60m_window([r for s in segments for r in s],w)
    pre_factor=stress_meta["real_growth_factor"] if stress in ("pre_retirement","pre_and_post") else 1.0
    rng=random.Random(seed)
    if path_plans is not None and len(path_plans)!=paths:
        raise RuntimeError("Pre-generated FIRE path plan count does not match requested paths.")
    ruined=0; endings=[]; ruin_years=[]; spend_cuts=0; spend_raises=0
    consumptions=[]; cuts_per_path=[]; raises_per_path=[]
    path_digest=hashlib.sha256()
    segment_ids={id(seg):idx for idx,seg in enumerate(eligible)}
    for path_idx in range(paths):
        nav=initial*pre_factor
        seq=[]
        if stress in ("post_retirement","pre_and_post"):
            seq.extend(worst)
        if path_plans is None:
            while len(seq)<600:
                s=rng.choice(eligible); i=rng.randrange(len(s)-block+1)
                path_digest.update(f"{segment_ids[id(s)]}:{i};".encode("ascii"))
                seq.extend(s[i:i+block])
        else:
            for seg_idx,start,take in path_plans[path_idx]:
                if seg_idx<0 or seg_idx>=len(eligible) or take<=0 or take>block:
                    raise RuntimeError("Invalid pre-generated FIRE path chunk.")
                path_digest.update(f"{seg_idx}:{start}:{take};".encode("ascii"))
                seq.extend(eligible[seg_idx][start:start+take])
        seq=seq[:600]
        wcur=dict(w); current_spend=float(spend); dead=None
        total_consumed=0.0; path_cuts=path_raises=0
        for t,r in enumerate(seq,1):
            rs={k:f(r[k]) for k in w}; cpi=f(r["cpi"])
            if any(v is None for v in rs.values()) or cpi is None: continue
            if t>1 and (t-1)%12==0:
                turn=sum(abs(w[k]-wcur[k]) for k in w)/2
                nav*=max(0,1-turn*10/10000); wcur=dict(w)
            pr=sum(wcur[k]*rs[k] for k in w)
            nav*=max(0,(1+pr)/(1+cpi))
            if 1+pr>0: wcur={k:wcur[k]*(1+rs[k])/(1+pr) for k in w}
            if t==12 and first_year_shock_pct>0:
                # Apply the imposed one-off portfolio loss after the first 12 months
                # of sampled returns and immediately before the first year-end withdrawal.
                nav*=1.0-first_year_shock_pct
            if t%12==0:
                prewithdraw=nav
                paid=min(current_spend,max(0.0,nav))
                total_consumed+=paid
                nav-=paid
                if paid+1e-8<current_spend or nav<=1e-8:
                    dead=math.ceil(t/12); nav=0; break
                if dynamic and nav>0 and prewithdraw>0:
                    wr=current_spend/prewithdraw
                    if wr>0.035:
                        nxt=max(spend*.75,current_spend*.90)
                        if nxt<current_spend: path_cuts+=1
                        current_spend=nxt
                    elif wr<0.025:
                        nxt=min(spend*1.10,current_spend*1.05)
                        if nxt>current_spend: path_raises+=1
                        current_spend=nxt
        if dead: ruined+=1; ruin_years.append(dead)
        endings.append(nav); consumptions.append(total_consumed)
        spend_cuts+=path_cuts; spend_raises+=path_raises
        cuts_per_path.append(path_cuts); raises_per_path.append(path_raises)
    return {"paths":paths,"seed":seed,"block_months":block,"stress_sequence":stress,
      "dynamic_spending":dynamic,"first_year_shock_pct":first_year_shock_pct,
      "initial_capital_rmb":initial,"initial_annual_spending_rmb":spend,
      "depletion_share":ruined/paths,"median_ending_real_capital_rmb":statistics.median(endings),
      "ending_capital_p05_rmb":pct(endings,.05),"ending_capital_p95_rmb":pct(endings,.95),
      "median_cumulative_real_consumption_rmb":statistics.median(consumptions),
      "cumulative_real_consumption_p05_rmb":pct(consumptions,.05),
      "cumulative_real_consumption_p95_rmb":pct(consumptions,.95),
      "worst_5pct_lifetime_real_consumption_mean_rmb":statistics.mean(sorted(consumptions)[:max(1,math.ceil(paths*.05))]),
      "median_depletion_year":statistics.median(ruin_years) if ruin_years else None,
      "guardrail_rule":({"reduce_10pct_if_withdrawal_rate_above_3_5pct":"floor 75% of base real spending",
                         "raise_5pct_if_withdrawal_rate_below_2_5pct":"cap 110% of base real spending",
                         "measurement":"current annual real spending divided by portfolio value immediately before year-end withdrawal"}
                        if dynamic else None),
      "guardrail_adjustment_counts":{"cuts":spend_cuts,"raises":spend_raises},
      "guardrail_adjustments_mean_per_path":{"cuts":statistics.mean(cuts_per_path),"raises":statistics.mean(raises_per_path)},
      "bootstrap_path_sha256":path_digest.hexdigest(),
      "pre_retirement_stress_factor":pre_factor,
      "worst_60m_window":stress_meta}


def fire_comparison_common_paths(segments, equity_weights=(.42,.45,.52),
                                 initial=4000000, base_spend=80000,
                                 block_lengths=(12,24,36), paths=10000,
                                 seed=20261220, cost_bps=10):
    """Compare fixed/dynamic real spending using exactly the same sampled month paths
    for every equity allocation within each block length.
    """
    eligible=[s for s in segments if len(s)>=min(block_lengths)]
    if not eligible:
        raise RuntimeError("No segment long enough for the requested bootstrap blocks.")
    result={
      "paths_per_cell":paths,"initial_capital_rmb":initial,
      "base_annual_real_spending_rmb":base_spend,
      "withdrawal_timing":"year-end; first withdrawal after month 12",
      "cost_bps_one_way":cost_bps,
      "dynamic_rule":{
        "reduce_next_year_by":"10% when current withdrawal / pre-withdrawal NAV > 3.5%",
        "raise_next_year_by":"5% when current withdrawal / pre-withdrawal NAV < 2.5%",
        "floor":"75% of base real annual spending",
        "cap":"110% of base real annual spending"
      },
      "common_random_paths":True,
      "path_horizon_months":600,
      "path_plan_count_per_block":paths,
      "sample_plan_method":"The exact same pre-generated 600-month chunk plan list is replayed for all three allocations and both spending modes within each block length.",
      "depletion_definition":"A path is depleted in the year-end withdrawal year if the full real spending amount cannot be paid or post-withdrawal NAV is at or below 1e-8 RMB.",
      "blocks":{}
    }
    for block in block_lengths:
        block_eligible=[s for s in segments if len(s)>=block]
        rng=random.Random(seed+block)
        plans=[]
        digest=hashlib.sha256()
        for _ in range(paths):
            chunks=[]; remaining=600
            while remaining>0:
                seg_idx=rng.randrange(len(block_eligible))
                seg=block_eligible[seg_idx]
                start=rng.randrange(len(seg)-block+1)
                take=min(block,remaining)
                chunks.append((seg_idx,start,take))
                digest.update(f"{seg_idx}:{start}:{take};".encode("ascii"))
                remaining-=take
            plans.append(chunks)
        plan_hash=digest.hexdigest()
        block_out={"sample_plan_sha256":plan_hash,"allocations":{}}
        for eq in equity_weights:
            w=make_weights(eq)
            if abs(sum(w.values())-1)>1e-10:
                raise RuntimeError(f"Allocation does not sum to 100%: {eq}")
            for mode in ("fixed","dynamic"):
                ending=[]; consumption=[]; ruin_years=[]
                cuts=raises=0
                cuts_per_path=[]; raises_per_path=[]
                for chunks in plans:
                    nav=float(initial); wcur=dict(w)
                    annual_spend=float(base_spend)
                    total_consumed=0.0; dead_year=None
                    path_cuts=path_raises=0
                    month_no=0
                    for seg_idx,start,take in chunks:
                        seg=block_eligible[seg_idx]
                        for r in seg[start:start+take]:
                            month_no+=1
                            rs={k:r[k] for k in w}
                            cpi=r["cpi"]
                            if any(v is None for v in rs.values()) or cpi is None:
                                raise RuntimeError("Unexpected missing return inside strict common sample.")
                            if month_no>1 and (month_no-1)%12==0:
                                turnover=sum(abs(w[k]-wcur[k]) for k in w)/2
                                nav*=max(0.0,1-turnover*cost_bps/10000)
                                wcur=dict(w)
                            nominal=sum(wcur[k]*rs[k] for k in w)
                            real=(1+nominal)/(1+cpi)-1
                            nav*=max(0.0,1+real)
                            if 1+nominal>0:
                                wcur={k:wcur[k]*(1+rs[k])/(1+nominal) for k in w}
                            if month_no%12==0:
                                prewithdraw=nav
                                paid=min(annual_spend,max(0.0,nav))
                                total_consumed+=paid
                                nav-=paid
                                if paid+1e-8<annual_spend or nav<=1e-8:
                                    # A fully paid withdrawal that leaves NAV at zero is depletion
                                    # in this year, not one year later.
                                    dead_year=month_no//12
                                    nav=0.0
                                    break
                                if mode=="dynamic" and nav>0 and prewithdraw>0:
                                    wr=annual_spend/prewithdraw
                                    if wr>0.035:
                                        nxt=max(base_spend*.75,annual_spend*.90)
                                        if nxt<annual_spend: path_cuts+=1
                                        annual_spend=nxt
                                    elif wr<0.025:
                                        nxt=min(base_spend*1.10,annual_spend*1.05)
                                        if nxt>annual_spend: path_raises+=1
                                        annual_spend=nxt
                        if dead_year is not None:
                            break
                    ending.append(nav)
                    consumption.append(total_consumed)
                    cuts+=path_cuts; raises+=path_raises
                    cuts_per_path.append(path_cuts); raises_per_path.append(path_raises)
                    if dead_year is not None:
                        ruin_years.append(dead_year)
                key=f"{int(eq*100)}_equity"
                block_out["allocations"].setdefault(key,{})[mode]={
                    "paths":paths,
                    "depletion_share":len(ruin_years)/paths,
                    "survival_share":1-len(ruin_years)/paths,
                    "median_ending_real_wealth_rmb":statistics.median(ending),
                    "ending_real_wealth_p05_rmb":pct(ending,.05),
                    "ending_real_wealth_p95_rmb":pct(ending,.95),
                    "median_cumulative_real_consumption_rmb":statistics.median(consumption),
                    "cumulative_real_consumption_p05_rmb":pct(consumption,.05),
                    "cumulative_real_consumption_p95_rmb":pct(consumption,.95),
                    "worst_5pct_lifetime_real_consumption_mean_rmb":statistics.mean(sorted(consumption)[:max(1,math.ceil(paths*.05))]),
                    "median_depletion_year":statistics.median(ruin_years) if ruin_years else None,
                    "guardrail_adjustment_counts_total_across_paths":{"cuts":cuts,"raises":raises},
                    "guardrail_adjustments_mean_per_path":{"cuts":statistics.mean(cuts_per_path),"raises":statistics.mean(raises_per_path)},
                    "depleted_paths":len(ruin_years),
                    "surviving_paths":paths-len(ruin_years),
                    "sample_plan_sha256":plan_hash
                }
        block_out["same_paths_verified"]=len({
            v["sample_plan_sha256"]
            for alloc in block_out["allocations"].values()
            for v in alloc.values()
        })==1
        if not block_out["same_paths_verified"]:
            raise RuntimeError("Common path fingerprint mismatch across allocations.")
        block_out["same_paths_across_allocations"]=True
        result["blocks"][str(block)]=block_out
    return result

def main():
 with MATRIX.open(encoding="utf-8-sig",newline="") as fh: raw=list(csv.DictReader(fh))
 rows=[]
 for r in raw:
  vals={k:(f(r[FIELDS[k]])/100 if f(r[FIELDS[k]]) is not None else None) for k in list(make_weights(.4))+["cpi"]}
  # Estimated panel uses a documented 511990 cash ETF proxy in the H11025 gap; no rows are quarantined here.
  if any(v is None for v in vals.values()):continue
  rows.append({"date":r["date"],**vals})
 segs=contiguous(rows)
 if not segs:raise RuntimeError("No complete common monthly observations; refusing stress/FIRE output.")
 scenarios={}
 for eq in (.35,.40,.42,.45,.52):
  w=make_weights(eq); key=f"{int(eq*100)}_equity"
  scenarios[key]={"allocation":{"equities":eq,"china_bonds":.80-eq,"gold":.1,"cash":.1},
   "annual_rebalance_pre_fee":summary_real(rows,w,0),
   "annual_rebalance_10bp":summary_real(rows,w,10),
   "annual_rebalance_25bp":summary_real(rows,w,25)}
  # Explicit deterministic crisis shocks; instantaneous one-month nominal shocks.
  shocks={"global_risk_off":{"a_broad":-.35,"a_dividend":-.25,"hk":-.35,"us":-.30,"bond":.02,"gold":.08,"cash":.001},
   "china_property_banking_stress":{"a_broad":-.40,"a_dividend":-.30,"hk":-.38,"us":-.18,"bond":.03,"gold":.05,"cash":.001},
   "stagflation":{"a_broad":-.25,"a_dividend":-.18,"hk":-.25,"us":-.25,"bond":-.12,"gold":.15,"cash":.015}}
  scenarios[key]["instantaneous_crisis_shocks"]={name:sum(w[k]*v for k,v in shock.items()) for name,shock in shocks.items()}
  scenarios[key]["inflation_shock_5pct_5y"]={"real_return_adjustment_formula":"(1+nominal portfolio return)/(1+5%)-1","years":5,
   "note":"Applied in the 50-year FIRE simulation as a 5% annual CPI floor for the first 60 months."}
 fire={}
 # User's FIRE base: RMB 4m initial capital; 80k/90k/100k initial annual spending.
 for eq in (.35,.40,.42,.45,.52):
  w=make_weights(eq); key=f"{int(eq*100)}_equity";fire[key]={}
  for spend in (80000,90000,100000):
   fire[key][str(spend)]={str(b):{"base":fire_paths(segs,w,10,4000000,spend,b),
    "inflation_5pct_first_5y":fire_paths(segs,w,10,4000000,spend,b,inflation_floor_annual=.05)} for b in (12,24,36)}
 # Higher-precision stability: all five portfolio equity weights, 100k real annual spend,
 # 10k paths per cell, three fixed seeds and three contiguous block lengths. Identical
 # seeds and block lengths deliberately reuse the same bootstrap block-selection paths.
 stability={}
 for b in (12,24,36):
  for sd in (20261209,20261210,20261211):
   plans=build_fire_path_plans(segs,b,1000,sd,600)
   for eq in (.35,.40,.42,.45,.52):
    w=make_weights(eq); key=f"{int(eq*100)}_equity"
    stability.setdefault(key,{}).setdefault(str(b),{})
    stability[key][str(b)][str(sd)]=fire_guardrail(segs,w,4000000,100000,b,1000,sd,"none",False,path_plans=plans)
 # 10k common-path sequence-risk and dynamic-withdrawal tests for the target 42/45/52% equity cases.
 # The same fixed-seed sampled historical blocks are replayed across all three allocations;
 # portfolio-specific worst-60m overlays are intentionally retained for each allocation.
 sequence={}
 for b in (12,24,36):
  for stress in ("none","pre_retirement","post_retirement","pre_and_post"):
   prefix=60 if stress in ("post_retirement","pre_and_post") else 0
   plans=build_fire_path_plans(segs,b,10000,20261209,600-prefix)
   for eq in (.35,.42,.45,.52):
    equity_key=f"{int(eq*100)}_equity"
    sequence.setdefault(equity_key,{}).setdefault(str(b),{})
    w_eq=make_weights(eq)
    for dynamic in (False,True):
     label=stress+("_dynamic" if dynamic else "_fixed")
     sequence[equity_key][str(b)][label]=fire_guardrail(segs,w_eq,4000000,80000,b,10000,20261209,stress,dynamic,path_plans=plans)
 # First-retirement-year loss overlays: month 12, immediately before the first annual withdrawal.
 # Each block length has one shared 10k path-plan set reused across 42/45/52% weights,
 # all three shock sizes, and fixed/dynamic spending modes.
 first_year_crash={}
 for b in (12,24,36):
  plan_seed=20261212+b
  plans=build_fire_path_plans(segs,b,10000,plan_seed,600)
  for eq in (.42,.45,.52):
   equity_key=f"{int(eq*100)}_equity"
   first_year_crash.setdefault(equity_key,{}).setdefault(str(b),{})
   w_eq=make_weights(eq)
   for shock in (.20,.30,.35):
    shock_key=str(int(shock*100))
    first_year_crash[equity_key][str(b)].setdefault(shock_key,{})
    for dynamic in (False,True):
     mode="dynamic" if dynamic else "fixed"
     first_year_crash[equity_key][str(b)][shock_key][mode]=fire_guardrail(
      segs,w_eq,4000000,80000,b,10000,plan_seed,stress="none",
      dynamic=dynamic,path_plans=plans,first_year_shock_pct=shock)
 result={"generated_at":datetime.utcnow().replace(microsecond=0).isoformat()+"Z",
  "status":"PASS_COMMON_SAMPLE_PROXY","matrix_sha256":sha(MATRIX),"builder_sha256":sha(Path(__file__)),
  "sample":{"rows":sum(map(len,segs)),"segments":len(segs),"start":segs[0][0]["date"],"end":segs[-1][-1]["date"],
   "missing_policy":"strict complete-case on explicitly source-labelled estimated inputs; the simulation performs no forward/zero fill or gap crossing; the upstream HSI segment contains price-grid interpolation and dividend-yield carry"},
  "methodology":{"rebalancing":"annual calendar-year reset; monthly drift between rebalances",
   "costs":"10bp and 25bp one-way turnover sensitivities; no tax/withholding",
   "crisis":"transparent instantaneous one-month sleeve shocks; not historical crisis reconstructions",
   "inflation":"FIRE inflation stress applies a 5% annual CPI floor for the first five years; all other months use sampled historical CPI. Real spending remains fixed in today's RMB.",
   "fire":"Baseline 50-year FIRE model retains 1,000 paths per cell. Stability tests: all five equity weights (35%, 40%, 42%, 45%, 52%), 100k real annual spend, 1,000 paths per cell, 12/24/36-month blocks, three fixed seeds. High-precision sequence/dynamic tests: 35%, 42%, 45%, 52% equity, 80k initial real annual spend, 10,000 paths per cell, 12/24/36-month blocks, all four sequences (none, pre-retirement, post-retirement, both) crossed with fixed/dynamic spending. Identical seeded bootstrap block selections are reused across equity allocations; each allocation retains its own worst observed 60-month stress window. A separate 42/45/52 comparison also replays common paths for fixed/dynamic spending. Dynamic spending reduces 10% when withdrawal rate exceeds 3.5% (floor 75% of base) and raises 5% below 2.5% (cap 110%). Sequence results report cumulative real consumption, worst-5% lifetime consumption and per-path guardrail adjustment means. First-year crash scenarios impose an additional one-time portfolio-level loss of 20%, 30% or 35% at month 12 immediately before the first year-end withdrawal; each block length reuses the same 600-month bootstrap plans across 42/45/52% allocations, all shock levels and fixed/dynamic modes (10,000 paths per cell). These are imposed stress overlays, not observed historical monthly returns.",
   "limitations":"The model sample is continuous from 2006-02 to 2026-10 but combines observed indices, ETF proxies, pre-publication index backfills, Shiller-derived returns and a low-confidence pre-ETF HSI price/dividend model. H11025 missing months use the 511990 cash ETF proxy in this separate estimated layer; the original raw H11025 2016-09 value remains blank. Bootstrap depletion shares are model-dependent, not objective future probabilities. The 60-month bear sequence is the worst observed sample window, not a forecast; the pre-retirement overlay assumes no contributions during the five-year period."},
  "fire_comparison_42_45_52_common_paths":fire_comparison_common_paths(segs),
  "risk_scenarios":scenarios,"fire_simulation":fire,"fire_stability_1000":stability,"sequence_risk_and_dynamic_spending":sequence,
  "first_year_crash_and_dynamic_spending":first_year_crash}
 audit_path=ROOT/"data/investment-estimation-audit.json"
 audit=json.loads(audit_path.read_text(encoding="utf-8"))
 result["data_layer"]={"classification":"ESTIMATED_AND_ALTERNATE_SOURCE_NOT_OFFICIAL_COMPLETE_HISTORY","audit_file":"data/investment-estimation-audit.json","audit_sha256":sha(audit_path),"matrix_file":"data/investment-monthly-estimated.csv","field_quality_counts":audit.get("field_quality_counts",{}),"notes":["This is a mixed observed/alternate-source/modelled proxy panel, not official complete TRI history.","HSI early history includes price-grid interpolation and dividend-yield carry estimates.","H00922 pre-publication values are backfilled; S&P includes Shiller-derived returns; cash gap uses 511990 ETF proxy."]}\n OUT.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
 stability_cells=sum(len(seed_cells) for block_cells in stability.values() for seed_cells in block_cells.values())
 stability_paths=sum(cell["paths"] for block_cells in stability.values() for seed_cells in block_cells.values() for cell in seed_cells.values())
 sequence_cells=0
 sequence_paths=0
 for block_cells in sequence.values():
  for scenario_cells in block_cells.values():
   sequence_cells+=len(scenario_cells)
   sequence_paths+=sum(item["paths"] for item in scenario_cells.values())
 common_cells=0
 for block_result in result["fire_comparison_42_45_52_common_paths"]["blocks"].values():
  for allocation_result in block_result["allocations"].values():
   common_cells+=len(allocation_result)
 print(json.dumps({"status":result["status"],"sample":result["sample"],"scenarios":list(scenarios),"fire_scenarios":len(fire),"stability_cells_1000":stability_cells,"stability_paths_total":stability_paths,"sequence_cells_10000":sequence_cells,"sequence_paths_total":sequence_paths,"common_comparison_cells":common_cells},ensure_ascii=False))
if __name__=="__main__":main()
