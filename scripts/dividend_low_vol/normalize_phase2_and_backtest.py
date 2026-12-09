#!/usr/bin/env python3
"""Normalize phase-2 assets, build the investable-scope monthly panel and run
52/28/10/10 portfolio tests, annual rebalancing, transaction costs, CPI and
50-year block-bootstrap withdrawal sequence simulations.

All results are fail-closed: the portfolio model runs only when all mandatory
monthly series exist and common-month coverage has no missing rows. Gold is a
World Bank monthly average proxy converted to CNY/g; SGE Au99.99 is kept as a
separate official local-price overlap check.
"""
from pathlib import Path
from datetime import date
import hashlib, json, math
import numpy as np
import pandas as pd

ROOT=Path(__file__).resolve().parents[2]
BASE=ROOT/"data/research/dividend-low-vol"
RAW=BASE/"raw"; MONTHLY=BASE/"monthly"; REPORTS=BASE/"reports"; AUDIT=BASE/"audit"
for p in (RAW,MONTHLY,REPORTS,AUDIT): p.mkdir(parents=True,exist_ok=True)
TODAY=pd.Timestamp.now().normalize()
CURRENT_MONTH=TODAY.to_period("M").strftime("%Y-%m")
TOZ_TO_GRAM=31.1034768
COSTS_BPS=[0,10,20,50]
PORTFOLIO_CAPITAL=4_000_000.0
ANNUAL_SPEND=[80_000.0,90_000.0,100_000.0]
SIMULATIONS=20000
BLOCK_YEARS=3
SEED=20261209

def sha(p):
    h=hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda:f.read(1<<20),b""): h.update(b)
    return h.hexdigest()

def read_level(path, col="level", date_col=None):
    df=pd.read_csv(path)
    if date_col is None:
        date_col="month" if "month" in df.columns else "date"
    if date_col=="month":
        df["month"]=df["month"].astype(str).str[:7]
    else:
        df["date"]=pd.to_datetime(df["date"],errors="coerce")
        df["month"]=df["date"].dt.to_period("M").astype(str)
    df[col]=pd.to_numeric(df[col],errors="coerce")
    df=df.dropna(subset=["month",col]).sort_values("month")
    df=df.drop_duplicates("month",keep="last")
    return df[["month",col]].reset_index(drop=True)

def monthly_from_daily(path,col,name):
    df=pd.read_csv(path)
    df["date"]=pd.to_datetime(df["date"],errors="coerce")
    df[col]=pd.to_numeric(df[col],errors="coerce")
    df=df.dropna(subset=["date",col]).sort_values("date")
    df["month"]=df["date"].dt.to_period("M").astype(str)
    return df.groupby("month",as_index=False).tail(1)[["month",col]].rename(columns={col:name}).sort_values("month")

def write_json(path,obj):
    path.write_text(json.dumps(obj,ensure_ascii=False,indent=2,default=str),encoding="utf-8")

qa={"generated_on":date.today().isoformat(),"sources":{},"portfolio":{"status":"NOT_RUN"},"limitations":[]}
source_report_path=REPORTS/"phase2_multi_asset_acquisition.json"
phase2={}
if source_report_path.exists():
    phase2=json.loads(source_report_path.read_text(encoding="utf-8"))

# First normalize the broad ChinaBond aggregate wealth index and 7-10Y candidate.
bond_key="chinabond_cba00201_composite_wealth"
bond_file=RAW/(bond_key+".csv")
bond_monthly=None
if bond_file.exists():
    b=read_level(bond_file)
    b=b.rename(columns={"level":"bond_composite_wealth"})
    b.to_csv(MONTHLY/"chinabond_cba00201_wealth_month_end.csv",index=False)
    bond_monthly=b
    qa["sources"][bond_key]={"status":"AVAILABLE_NEEDS_IDENTITY_REVIEW","rows":len(b),
        "first_month":b.month.min(),"last_month":b.month.max(),"sha256":sha(bond_file),
        "file":"chinabond_cba00201_wealth_month_end.csv"}
else:
    qa["sources"][bond_key]={"status":"MISSING"}
long_key="chinabond_treasury_7_10y_wealth_candidate"
long_file=RAW/(long_key+".csv")
if long_file.exists():
    lb=read_level(long_file)
    lb=lb.rename(columns={"level":"bond_treasury_7_10y_candidate"})
    lb.to_csv(MONTHLY/"chinabond_treasury_7_10y_wealth_candidate_month_end.csv",index=False)
    qa["sources"][long_key]={"status":"AVAILABLE_CANDIDATE_ONLY","rows":len(lb),
        "first_month":lb.month.min(),"last_month":lb.month.max(),"sha256":sha(long_file)}
else:
    qa["sources"][long_key]={"status":"MISSING_OR_UNVERIFIED"}

# World Bank monthly average gold USD/troy oz -> CNY/gram, using month-end SAFE FX.
fx_path=MONTHLY/"usd_cny_month_end.csv"
gold_world_path=RAW/"worldbank_gold_monthly_usd_per_troy_oz.csv"
gold_monthly=None
if fx_path.exists() and gold_world_path.exists():
    fx=pd.read_csv(fx_path)
    fx["usd_cny"]=pd.to_numeric(fx["usd_cny"],errors="coerce")
    au=pd.read_csv(gold_world_path)
    au["price_usd_per_troy_oz"]=pd.to_numeric(au["price_usd_per_troy_oz"],errors="coerce")
    au["month"]=pd.to_datetime(au["date"],errors="coerce").dt.to_period("M").astype(str)
    au=au.dropna(subset=["month","price_usd_per_troy_oz"])
    au=au.groupby("month",as_index=False).tail(1)
    g=au.merge(fx[["month","usd_cny"]],on="month",how="inner")
    g["gold_cny_per_gram_proxy"]=g["price_usd_per_troy_oz"]*g["usd_cny"]/TOZ_TO_GRAM
    gold_monthly=g[["month","gold_cny_per_gram_proxy"]].sort_values("month")
    gold_monthly.to_csv(MONTHLY/"worldbank_gold_cny_per_gram_monthly_proxy.csv",index=False)
    qa["sources"]["worldbank_gold_monthly"]={
        "status":"AVAILABLE_PROXY","rows":len(g),"first_month":g.month.min(),"last_month":g.month.max(),
        "source_file":gold_world_path.name,"source_sha256":sha(gold_world_path),
        "fx_file":fx_path.name,"method":"Monthly average USD/troy ounce multiplied by monthly SAFE USD/CNY mid-point and divided by 31.1034768."
    }
else:
    qa["sources"]["worldbank_gold_monthly"]={"status":"MISSING"}
sge_path=RAW/"sge_au9999_daily.csv"
if sge_path.exists():
    sge_m=monthly_from_daily(sge_path,"close_cny_per_g","sge_au9999_close_cny_per_g")
    sge_m.to_csv(MONTHLY/"sge_au9999_month_end.csv",index=False)
    qa["sources"]["sge_au9999_daily"]={"status":"AVAILABLE_LOCAL_OFFICIAL_OVERLAP","rows":len(sge_m),
        "first_month":sge_m.month.min(),"last_month":sge_m.month.max()}
else:
    qa["sources"]["sge_au9999_daily"]={"status":"MISSING"}

# BOC daily compounded cash proxy -> monthly end.
cash_path=RAW/"boc_demand_deposit_cash_index_daily.csv"
cash_monthly=None
if cash_path.exists():
    cash_monthly=monthly_from_daily(cash_path,"cash_index","boc_demand_deposit_cash_index")
    cash_monthly.to_csv(MONTHLY/"boc_demand_deposit_cash_month_end.csv",index=False)
    qa["sources"]["boc_demand_deposit_cash"]={"status":"AVAILABLE_POSTED_RATE_PROXY",
        "rows":len(cash_monthly),"first_month":cash_monthly.month.min(),"last_month":cash_monthly.month.max(),
        "source_file":cash_path.name,"sha256":sha(cash_path)}
else:
    qa["sources"]["boc_demand_deposit_cash"]={"status":"MISSING"}

# CPI composite index: OECD/FRED monthly level through 2025-04, followed by
# Eastmoney's NBS-derived monthly national sequential CPI changes from 2025-05.
cpi_path=MONTHLY/"cpi_monthly_level_composite_2006_current.csv"
cpi_monthly=None
if cpi_path.exists():
    cpi=pd.read_csv(cpi_path)
    if "cpi_level" not in cpi.columns and "cpi_level_2005_12_100" in cpi.columns:
        cpi=cpi.rename(columns={"cpi_level_2005_12_100":"cpi_level"})
    cpi["cpi_level"]=pd.to_numeric(cpi["cpi_level"],errors="coerce")
    cpi_monthly=cpi[["month","cpi_level"]].dropna().sort_values("month")
    cpi_monthly.to_csv(MONTHLY/"nbs_cpi_monthly_level.csv",index=False)
    qa["sources"]["nbs_cpi_monthly"]={
        "status":"AVAILABLE_COMPOSITE_NEEDS_OVERLAP_REVIEW","rows":len(cpi_monthly),
        "first_month":cpi_monthly.month.min(),"last_month":cpi_monthly.month.max(),
        "source_file":cpi_path.name,"sha256":sha(cpi_path),
        "publisher_layers":"OECD/FRED through 2025-04; Eastmoney NBS-derived national CPI sequential changes from 2025-05."
    }
else:
    qa["sources"]["nbs_cpi_monthly"]={"status":"MISSING"}

# SGE vs World Bank local-price overlap diagnostic (returns correlation and basis).
if gold_monthly is not None and sge_path.exists():
    overlap=gold_monthly.merge(sge_m,on="month",how="inner")
    if len(overlap)>2:
        overlap["wb_monthly_return"]=overlap.gold_cny_per_gram_proxy.pct_change()
        overlap["sge_month_end_return"]=overlap.sge_au9999_close_cny_per_g.pct_change()
        qa["gold_overlap"]={
            "months":len(overlap),"first_month":overlap.month.min(),"last_month":overlap.month.max(),
            "monthly_return_correlation":float(overlap[["wb_monthly_return","sge_month_end_return"]].corr().iloc[0,1]),
            "note":"World Bank monthly average and SGE domestic month-end price have different pricing/market conventions; used as cross-check, not spliced into one seamless series."
        }
        overlap.to_csv(REPORTS/"gold_worldbank_sge_overlap.csv",index=False)

# Mandatory inputs for portfolio tests. SP500 remains a Shiller CNY proxy until official SPTR is imported.
mandatory={
    "csi300":MONTHLY/"csi300_total_return_month_end.csv",
    "sp500_cny_proxy":MONTHLY/"sp500_total_return_cny_monthly_proxy.csv",
    "cba00201":MONTHLY/"chinabond_cba00201_wealth_month_end.csv",
    "gold_worldbank":MONTHLY/"worldbank_gold_cny_per_gram_monthly_proxy.csv",
    "cash_boc":MONTHLY/"boc_demand_deposit_cash_month_end.csv",
    "cpi_nbs":MONTHLY/"nbs_cpi_monthly_level.csv",
}
lowvol_file=MONTHLY/"csi_dividend_lowvol_total_return_month_end.csv"
lowvol100_file=MONTHLY/"csi_dividend_lowvol100_total_return_month_end.csv"
missing=[k for k,p in mandatory.items() if not p.exists()]
if not lowvol_file.exists(): missing.append("h20269_lowvol")
if not lowvol100_file.exists(): missing.append("h20955_lowvol100")

if missing:
    qa["portfolio"]={"status":"BLOCKED_MISSING_INPUTS","missing":missing,
                     "required_inputs":{k:str(v.relative_to(ROOT)) for k,v in mandatory.items()}}
else:
    series={}
    series["csi300"]=read_level(mandatory["csi300"],col="level").rename(columns={"level":"csi300"})
    series["sp500_cny_proxy"]=read_level(mandatory["sp500_cny_proxy"],col="level_cny_proxy").rename(columns={"level_cny_proxy":"sp500_cny_proxy"})
    series["h20269"]=read_level(lowvol_file,col="level").rename(columns={"level":"h20269"})
    series["h20955"]=read_level(lowvol100_file,col="level").rename(columns={"level":"h20955"})
    h00922_file=MONTHLY/"csi_dividend_total_return_month_end.csv"
    if h00922_file.exists():
        series["h00922"]=read_level(h00922_file,col="level").rename(columns={"level":"h00922"})
    else:
        series["h00922"]=pd.DataFrame(columns=["month","h00922"])
    series["bond"]=read_level(mandatory["cba00201"],col="bond_composite_wealth")
    series["gold"]=read_level(mandatory["gold_worldbank"],col="gold_cny_per_gram_proxy")
    series["cash"]=read_level(mandatory["cash_boc"],col="boc_demand_deposit_cash_index")
    cpi=pd.read_csv(mandatory["cpi_nbs"])
    cpi=cpi[["month","cpi_level"]]
    for k,v in list(series.items()):
        if k!="cpi":
            v=v.copy()
            v.columns=["month",k]
            series[k]=v
    panel=series["csi300"].copy()
    for k in ("sp500_cny_proxy","h20269","h20955","h00922","bond","gold","cash"):
        panel=panel.merge(series[k],on="month",how="inner")
    panel=panel.merge(cpi,on="month",how="inner")
    panel=panel[panel.month<CURRENT_MONTH].sort_values("month").reset_index(drop=True)
    asset_cols=["csi300","sp500_cny_proxy","h20269","h20955","h00922","bond","gold","cash"]
    returns=panel[asset_cols].pct_change()
    cpi_ret=panel.cpi_level.pct_change()
    rets=returns.iloc[1:].copy().reset_index(drop=True)
    rets["month"]=panel.month.iloc[1:].reset_index(drop=True)
    rets["cpi_inflation"]=cpi_ret.iloc[1:].reset_index(drop=True)
    panel.to_csv(MONTHLY/"portfolio_multi_asset_monthly_panel.csv",index=False)
    rets.to_csv(MONTHLY/"portfolio_multi_asset_monthly_returns.csv",index=False)

    # Target allocations: total equity fixed at 52%; low-vol allocation is carved
    # from the other equities pro-rata. China and US equities split the residual equally.
    scenarios={}
    for lowvol_weight in (0.0,0.10,0.15,0.20):
        rest=(0.52-lowvol_weight)/2.0
        label="base" if lowvol_weight==0 else f"h20269_{int(lowvol_weight*100)}pct"
        scenarios[label]={"csi300":rest,"sp500_cny_proxy":rest,"h20269":lowvol_weight,
                          "h20955":0.0,"h00922":0.0,"bond":0.28,"gold":0.10,"cash":0.10}
    for lowvol_weight in (0.10,0.15,0.20):
        rest=(0.52-lowvol_weight)/2.0
        scenarios[f"h20955_{int(lowvol_weight*100)}pct"]={
            "csi300":rest,"sp500_cny_proxy":rest,"h20269":0.0,"h20955":lowvol_weight,"h00922":0.0,
            "bond":0.28,"gold":0.10,"cash":0.10
        }
    for dividend_weight in (0.10,0.15,0.20):
        rest=(0.52-dividend_weight)/2.0
        scenarios[f"h00922_{int(dividend_weight*100)}pct"]={
            "csi300":rest,"sp500_cny_proxy":rest,"h20269":0.0,"h20955":0.0,
            "bond":0.28,"gold":0.10,"cash":0.10
        }
        scenarios[f"h00922_{int(dividend_weight*100)}pct"]["h00922"]=dividend_weight
    asset_cols=["csi300","sp500_cny_proxy","h20269","h20955","h00922","bond","gold","cash"]

    def calc_portfolio(monthly_returns, weights, rebalance, cost_bps):
        w=np.array([weights[c] for c in asset_cols],dtype=float)
        target=w.copy()
        values=[]
        turnover_total=0.0
        weights_path=[]
        for i,row in monthly_returns.iterrows():
            r=np.array([float(row[c]) for c in asset_cols],dtype=float)
            rp=float(np.dot(w,r))
            # monthly portfolio return before any scheduled month-end rebalance
            post=w*(1.0+r)
            post_value=post.sum()
            w_after=post/post_value
            cost=0.0
            month=str(row["month"])
            if rebalance and month.endswith("-12"):
                turnover=0.5*float(np.abs(w_after-target).sum())
                cost=turnover*cost_bps/10000.0
                turnover_total+=turnover
                rp=(1.0+rp)*(1.0-cost)-1.0
                w=target.copy()
            else:
                w=w_after
            values.append(rp)
            weights_path.append(w.copy())
        return np.array(values),turnover_total

    summary=[]
    portfolio_returns={}
    for scen,w in scenarios.items():
        for rebalance in (True,False):
            for cost_bps in COSTS_BPS:
                pr,turnover=calc_portfolio(rets,w,rebalance,cost_bps)
                key=f"{scen}|{'annual_rebalance' if rebalance else 'no_rebalance'}|{cost_bps}bp"
                portfolio_returns[key]=pr
                wealth=np.cumprod(1.0+pr)
                peak=np.maximum.accumulate(wealth)
                dd=wealth/peak-1.0
                years=len(pr)/12.0
                cagr=float(wealth[-1]**(1/years)-1) if len(pr) and years>0 and wealth[-1]>0 else None
                vol=float(np.std(pr,ddof=1)*math.sqrt(12)) if len(pr)>1 else None
                rf=rets["cash"].to_numpy() if "cash" in rets else np.zeros(len(pr))
                sharpe=float((np.mean(pr-rf)/np.std(pr-rf,ddof=1))*math.sqrt(12) if np.std(pr-rf,ddof=1)>0 else 0.0)
                real=(1.0+pr)/(1.0+rets.cpi_inflation.to_numpy())-1.0
                real_wealth=np.cumprod(1.0+real)
                real_dd=real_wealth/np.maximum.accumulate(real_wealth)-1.0
                summary.append({
                    "scenario":scen,"rebalance":"annual" if rebalance else "none",
                    "transaction_cost_bps":cost_bps,"months":len(pr),
                    "first_month":rets.month.iloc[0],"last_month":rets.month.iloc[-1],
                    "nominal_cagr":cagr,"annualized_volatility":vol,
                    "max_nominal_drawdown":float(dd.min()),
                    "real_cagr":float(real_wealth[-1]**(1/years)-1) if years>0 else None,
                    "max_real_drawdown":float(real_dd.min()),
                    "sharpe_vs_cash_approx":sharpe,
                    "annual_one_way_turnover_sum":turnover
                })
    summary_df=pd.DataFrame(summary)
    summary_df.to_csv(REPORTS/"portfolio_scenario_performance.csv",index=False)

    # Annual paired nominal/cpi series for 50-year spending simulations.
    base_returns=rets.copy()
    base_returns["year"]=base_returns.month.str[:4]
    annual=[]
    for y,g in base_returns.groupby("year"):
        if len(g)!=12: continue
        nominal=(1.0+g[[*asset_cols]].to_numpy()).prod(axis=0)
        cpi_factor=float((1.0+g.cpi_inflation).prod())
        for scen,w in scenarios.items():
            # Annual portfolio return under annual target weights, annual cost applied to turnover.
            # Recompute using monthly compounding with year-end rebalance cost already included
            # in the corresponding 20bp annual-rebalanced path.
            key=f"{scen}|annual_rebalance|20bp"
            pr=portfolio_returns[key]
            month_mask=rets.month.str.startswith(y).to_numpy()
            idx=np.where(month_mask)[0]
            if len(idx)==12:
                p_factor=float(np.prod(1.0+pr[idx]))
                annual.append({"scenario":scen,"year":int(y),
                               "nominal_return":p_factor-1.0,
                               "cpi_inflation":cpi_factor-1.0,
                               "real_return":p_factor/cpi_factor-1.0})
    annual_df=pd.DataFrame(annual)
    annual_df.to_csv(REPORTS/"portfolio_annual_real_returns.csv",index=False)

    # Circular moving-block bootstrap preserving three-year local sequences.
    rng=np.random.default_rng(SEED)
    mc_rows=[]
    for scen in ("base","h20269_10pct","h20269_15pct","h20269_20pct","h20955_10pct","h20955_15pct","h20955_20pct"):
        a=annual_df[annual_df.scenario==scen].sort_values("year")
        rr=a.real_return.to_numpy(dtype=float)
        yy=a.year.to_numpy(dtype=int)
        if len(rr)<8:
            continue
        def simulate(spend, forced_block=None):
            sims=SIMULATIONS
            horizon=50
            paths=np.zeros((sims,horizon),dtype=float)
            blocks_needed=math.ceil(horizon/BLOCK_YEARS)
            starts=rng.integers(0,len(rr),size=(sims,blocks_needed))
            sampled=np.empty((sims,blocks_needed*BLOCK_YEARS),dtype=float)
            for j in range(blocks_needed):
                for k in range(BLOCK_YEARS):
                    sampled[:,j*BLOCK_YEARS+k]=rr[(starts[:,j]+k)%len(rr)]
            sampled=sampled[:,:horizon]
            if forced_block is not None:
                sample_starts=rng.integers(0,len(rr),size=(sims,blocks_needed))
                forced=np.array([rr[(forced_block+k)%len(rr)] for k in range(BLOCK_YEARS)])
                sampled[:,:BLOCK_YEARS]=forced
            wealth=np.full(sims,PORTFOLIO_CAPITAL,dtype=float)
            ruin_year=np.full(sims,0,dtype=int)
            for t in range(horizon):
                wealth=np.maximum(0.0,wealth-spend)
                wealth=wealth*(1.0+sampled[:,t])
                newly=(wealth<=0)&(ruin_year==0)
                ruin_year[newly]=t+1
                paths[:,t]=wealth
            ruin=wealth<=0
            return {
                "ruin_probability":float(ruin.mean()),
                "median_terminal_real_wealth":float(np.median(wealth)),
                "p10_terminal_real_wealth":float(np.quantile(wealth,0.10)),
                "p90_terminal_real_wealth":float(np.quantile(wealth,0.90)),
                "median_ruin_year":float(np.median(ruin_year[ruin])) if ruin.any() else None,
                "simulations":sims,"horizon_years":horizon,"block_years":BLOCK_YEARS,
                "initial_capital_real":PORTFOLIO_CAPITAL,"first_year_real_spend":spend
            }
        worst_idx=int(np.argmin(pd.Series(rr).rolling(3).sum().to_numpy()[2:]))+2
        worst_start=max(0,worst_idx-2)
        worst_3y_years=yy[worst_start:worst_start+3].tolist()
        for spend in ANNUAL_SPEND:
            normal=simulate(spend)
            stress=simulate(spend,forced_block=worst_start)
            mc_rows.append({"scenario":scen,"sequence":"3y_block_bootstrap",**normal})
            mc_rows.append({"scenario":scen,"sequence":"worst_historical_3y_block_at_retirement_start",**stress,
                            "forced_start_years":worst_3y_years})
    mc_df=pd.DataFrame(mc_rows)
    mc_df.to_csv(REPORTS/"portfolio_50y_withdrawal_bootstrap.csv",index=False)
    qa["portfolio"]={
        "status":"PASS_WITH_LIMITATIONS",
        "common_months":len(panel),"first_month":panel.month.min(),"last_month":panel.month.max(),
        "assets":asset_cols,"scenarios":list(scenarios.keys()),
        "rebalancing":["annual December month-end","none"],
        "transaction_cost_bps":COSTS_BPS,
        "withdrawal_simulations":SIMULATIONS,"withdrawal_horizon_years":50,
        "block_bootstrap_years":BLOCK_YEARS,"initial_capital":PORTFOLIO_CAPITAL,
        "annual_real_withdrawals":ANNUAL_SPEND,
        "performance_file":"portfolio_scenario_performance.csv",
        "annual_real_returns_file":"portfolio_annual_real_returns.csv",
        "withdrawal_file":"portfolio_50y_withdrawal_bootstrap.csv",
        "assumptions":{
            "equity_bucket":0.52,"bond_bucket":0.28,"gold_bucket":0.10,"cash_bucket":0.10,
            "base_equities":"26% CSI300 total return + 26% S&P500 Shiller CNY monthly proxy",
            "lowvol_treatment":"H20269 or H20955 exposure is carved from the 52% equity bucket; remaining CSI300 and S&P500 are split equally.",
            "bond_proxy":"CBA00201 broad composite wealth index; only use after official response identity QA.",
            "gold_proxy":"World Bank monthly average gold USD/troy ounce converted to CNY/gram; SGE Au99.99 daily overlap is a separate local-market check.",
            "cash_proxy":"BOC posted RMB demand-deposit rate compounded daily; not deposit account realized rate or money-market fund return.",
            "cost":"transaction cost charged on one-way turnover at each annual rebalance.",
            "withdrawal":"Beginning-of-year constant-real withdrawal, then annual real portfolio return; 3-year paired real-return moving-block bootstrap."
        }
    }
    qa["limitations"].extend([
        "S&P500 component remains a Shiller-derived monthly total-return proxy, not official SPTR.",
        "CBA00201 needs final identity confirmation against the ChinaBond index catalog; 7-10Y treasury candidate is only a sensitivity series until metadata is confirmed.",
        "World Bank gold is a monthly average global benchmark, not domestic SGE investment execution price; SGE history is only an overlap check.",
        "BOC posted demand deposit rate is not an individual investor's effective cash yield; taxes, actual account terms and any higher-yield cash products are not represented.",
        "Historical index returns before official index launch dates are backfilled and can create look-ahead/survivorship bias."
    ])
    # Save a compact portfolio performance sample, not only the full CSV.
    qa["portfolio"]["headline_20bp_annual"] = summary_df[(summary_df.rebalance=="annual")&(summary_df.transaction_cost_bps==20)].to_dict("records")
    qa["portfolio"]["withdrawal_summary"] = mc_df.to_dict("records") if len(mc_df) else []

qa_path=REPORTS/"phase2_normalization_and_portfolio_qa.json"
write_json(qa_path,qa)

# Combine SHA inventory of phase-2 normalized output and portfolio results.
inventory=[]
for folder in (RAW,MONTHLY,REPORTS):
    for p in sorted(folder.glob("*")):
        if not p.is_file() or p.name in ("phase2_normalization_sha256.json",): continue
        if any(t in p.name for t in ("chinabond","worldbank_gold","sge_au9999","boc_demand","nbs_cpi","portfolio_","phase2_")):
            inventory.append({"path":str(p.relative_to(ROOT)).replace("\\","/"),
                              "bytes":p.stat().st_size,"sha256":sha(p)})
write_json(REPORTS/"phase2_normalization_sha256.json",{
    "generated_on":date.today().isoformat(),"algorithm":"SHA-256","files":inventory
})
print(json.dumps({"sources":qa["sources"],"portfolio":qa["portfolio"],
                  "qa_file":"reports/phase2_normalization_and_portfolio_qa.json",
                  "hash_files":len(inventory)},ensure_ascii=False,default=str))
