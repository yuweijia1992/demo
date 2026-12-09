#!/usr/bin/env python3
"""Build a transparent fixed-allocation portfolio backtest from the audited monthly matrix.

The full investable baseline is a proxy portfolio because official HSI TRI history
and an official US Treasury 7-10y total-return history are not present. No silent
substitution or gap-filling is allowed.
"""
from __future__ import annotations
import csv, json, math, hashlib, random, statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MATRIX = ROOT / "data/investment-monthly.csv"
MANIFEST = ROOT / "data/investment-monthly-manifest.json"
OUT = ROOT / "data/investment-portfolio-backtest.json"
CSV_OUT = ROOT / "data/investment-portfolio-monthly.csv"
HORIZONS = (36, 60, 120)
BLOCKS = (12, 24, 36)
PATHS = 3000

# LEGACY DRAFT ONLY. These internal weights are NOT approved: they sum to 110.4%.
# The script fails closed until a consistent 100% breakdown is approved.
WEIGHTS = {
    "csi300_total_return_pct": 0.208,             # A shares 20.8% of total
    "sp500_total_return_cny_pct": 0.208,          # US shares 20.8%
    "efa_developed_markets_etf_total_return_cny_pct": 0.104,
    "eem_emerging_markets_etf_total_return_cny_pct": 0.104,
    "china_bond_wealth_return_cny_pct": 0.196,    # China bonds 19.6%
    "us_ief_7_10y_etf_total_return_cny_pct": 0.084,
    "gold_cny_return_pct": 0.10,
    "cny_cash_return_pct": 0.10,
}
NAMES = {
    "csi300_total_return_pct": "A股：沪深300全收益",
    "sp500_total_return_cny_pct": "美股：标普500全收益人民币",
    "efa_developed_markets_etf_total_return_cny_pct": "其他市场：EFA代理",
    "eem_emerging_markets_etf_total_return_cny_pct": "其他市场：EEM代理",
    "china_bond_wealth_return_cny_pct": "中国债券：中债综合财富",
    "us_ief_7_10y_etf_total_return_cny_pct": "美国债券：IEF 7-10年ETF代理",
    "gold_cny_return_pct": "黄金：人民币金价",
    "cny_cash_return_pct": "现金：中证货币基金指数",
}
def num(x):
    try:
        v=float(x)
        return v if math.isfinite(v) else None
    except (TypeError,ValueError):
        return None
def month_no(s):
    y,m=map(int,s.split("-")); return y*12+m-1
def compound(rs):
    v=1.0
    for r in rs: v*=1+r
    return v
def ann(rs):
    if not rs:return None
    g=compound(rs)
    return g**(12/len(rs))-1 if g>0 else -1.0
def mdd(rs):
    wealth=peak=1.0; worst=0.0
    for r in rs:
        wealth*=1+r; peak=max(peak,wealth)
        if peak>0: worst=min(worst,wealth/peak-1)
    return worst
def pct(vals,p):
    if not vals:return None
    a=sorted(vals); x=(len(a)-1)*p; lo=int(x); hi=math.ceil(x)
    return a[lo] if lo==hi else a[lo]*(hi-x)+a[hi]*(x-lo)
def segments(rows):
    out=[]; cur=[]; prior=None
    for r in rows:
        k=month_no(r["month"])
        if prior is not None and k!=prior+1:
            if cur:out.append(cur)
            cur=[]
        cur.append(r); prior=k
    if cur:out.append(cur)
    return out
def bootstrap(segs,horizon,block,seed):
    eligible=[s for s in segs if len(s)>=horizon and len(s)>=block]
    if not eligible:return None
    weights=[len(s)-block+1 for s in eligible]; total=sum(weights)
    rng=random.Random(seed); vals=[]; neg=0
    for _ in range(PATHS):
        pick=rng.randrange(total); chosen=eligible[-1]
        for s,w in zip(eligible,weights):
            if pick<w:chosen=s;break
            pick-=w
        starts=len(chosen)-block+1; path=[]
        while len(path)<horizon:
            i=rng.randrange(starts); path.extend(chosen[i:i+min(block,horizon-len(path))])
        g=compound(path); vals.append(g**(12/horizon)-1 if g>0 else -1)
        if g<1:neg+=1
    return {"paths":PATHS,"block_months":block,"eligible_segments":len(eligible),
            "annualized_p05":pct(vals,.05),"annualized_median":statistics.median(vals),
            "annualized_p95":pct(vals,.95),"probability_negative":neg/PATHS}
def sha(path):
    h=hashlib.sha256()
    with path.open("rb") as f:
        for b in iter(lambda:f.read(1024*1024),b""):h.update(b)
    return h.hexdigest()

def main():
    manifest=json.loads(MANIFEST.read_text(encoding="utf-8"))
    with MATRIX.open(encoding="utf-8-sig",newline="") as f: rows=list(csv.DictReader(f))
    if len(rows)!=manifest.get("row_count"): raise RuntimeError("Matrix row count differs from manifest")
    weight_sum=sum(WEIGHTS.values())
    if abs(weight_sum-1)>1e-10:
        # Fail closed: never publish a portfolio return series from an invalid allocation.
        blocked={
          "generated_at":manifest.get("generated_at"),
          "status":"BLOCKED_WEIGHT_CONFIGURATION",
          "matrix_file":"data/investment-monthly.csv",
          "matrix_sha256":sha(MATRIX),
          "manifest_sha256":sha(MANIFEST),
          "target_allocation":{"equities":0.52,"bonds":0.28,"gold":0.10,"cash":0.10},
          "draft_leg_weights":WEIGHTS,
          "draft_weight_sum":weight_sum,
          "excess_weight":weight_sum-1,
          "reason":"The internal sleeve weights in the legacy draft sum to 110.4%, not 100%. The 52/28/10/10 asset-class totals are confirmed, but the regional equity and bond sub-weights require a consistent, explicitly approved breakdown. No portfolio returns are calculated.",
          "data_diagnostics":{
            k:{"observations":sum(num(r.get(k)) is not None for r in rows),
               "start":next((r["date"] for r in rows if num(r.get(k)) is not None),None),
               "end":next((r["date"] for r in reversed(rows) if num(r.get(k)) is not None),None)}
            for k in WEIGHTS
          },
          "official_data_portfolio":{"status":"BLOCKED_INCOMPLETE_OFFICIAL_LEGS",
            "required_fields":["hang_seng_total_return_cny_pct","us_treasury_7_10y_total_return_cny_pct"],
            "reason":"Official HSI TRI and official US Treasury 7-10y total-return monthly histories are not available in the audited matrix."},
          "methodology_guardrails":[
            "Monthly source returns are expressed in percentage points; convert each leg to decimal exactly once before weighting.",
            "Never normalize incomplete asset weights to 100% or silently fill missing observations.",
            "No proxy may be relabeled as an official index."
          ]
        }
        OUT.write_text(json.dumps(blocked,ensure_ascii=False,indent=2)+"\\n",encoding="utf-8")
        with CSV_OUT.open("w",encoding="utf-8",newline="") as f:
            csv.DictWriter(f,fieldnames=["month","nominal_return_cny_pct","china_cpi_mom_pct","real_return_cny_pct"]).writeheader()
        print(json.dumps({"status":blocked["status"],"draft_weight_sum":weight_sum,
                          "reason":blocked["reason"]},ensure_ascii=False,indent=2))
        return
    # Convert percentage-point leg returns to decimal exactly once after applying
    # target weights (which are decimal portfolio fractions).
    # Official-data completeness gate: no HSI TRI and no official US Treasury 7-10y TRI.
    official_fields=["hang_seng_total_return_cny_pct","us_treasury_7_10y_total_return_cny_pct"]
    official_coverage={k:sum(num(r.get(k)) is not None for r in rows) for k in official_fields}
    # Proxy baseline: monthly rebalanced to the user-approved target weights.
    out=[]; portfolio=[]
    for r in rows:
        cpi=num(r.get("china_cpi_mom_pct"))
        legs={k:num(r.get(k)) for k in WEIGHTS}
        if cpi is None or any(v is None for v in legs.values()): continue
        # Fixed monthly target weights are used for a conservative, reproducible
        # strategic-allocation baseline. Trading costs/taxes are not included.
        nominal=sum(WEIGHTS[k]*(legs[k]/100.0) for k in WEIGHTS)
        real=(1+nominal)/(1+cpi/100)-1
        portfolio.append({"month":r["date"],"nominal":nominal,"real":real})
    segs=segments(portfolio)
    for s in segs:
        for x in s:
            out.append({"month":x["month"],"nominal_return_cny_pct":f'{x["nominal"]*100:.8f}',
                        "china_cpi_mom_pct":f'{num(next(r["china_cpi_mom_pct"] for r in rows if r["date"]==x["month"])):.8f}',
                        "real_return_cny_pct":f'{x["real"]*100:.8f}'})
    result={"generated_at":manifest.get("generated_at"),"status":"PASS_PROXY_BASELINE" if segs else "BLOCKED",
      "matrix_file":"data/investment-monthly.csv","matrix_sha256":sha(MATRIX),
      "manifest_sha256":sha(MANIFEST),"weights_sum":sum(WEIGHTS.values()),
      "allocation":{"equities":0.52,"bonds":0.28,"gold":0.10,"cash":0.10,
        "equity_regions":{"A_shares":0.208,"US":0.208,"other_markets":0.208},
        "other_markets_split":{"EFA":0.104,"EEM":0.104},
        "bond_split":{"ChinaBond_aggregate_wealth":0.196,"US_IEF_7_10y_proxy":0.084}},
      "legs":[{"field":k,"name":NAMES[k],"weight":WEIGHTS[k],"status":"OBSERVED_IN_PROXY_BASELINE"} for k in WEIGHTS],
      "official_data_portfolio":{"status":"BLOCKED_INCOMPLETE_OFFICIAL_LEGS","required_fields":official_fields,
        "observations":official_coverage,
        "reason":"Official HSI TRI and official US Treasury 7-10y total-return monthly histories are unavailable in the current audited matrix. The full official-data portfolio is not calculated; no proxy is relabeled as official."},
      "proxy_portfolio":{"status":"PASS" if segs else "INSUFFICIENT_COMMON_SAMPLE",
        "rebalancing":"Monthly reset to target weights; pre-tax/pre-fee; no transaction costs.",
        "coverage_start":segs[0][0]["month"] if segs else None,
        "coverage_end":segs[-1][-1]["month"] if segs else None,
        "observations":sum(map(len,segs)),"segments":len(segs),
        "full_sample_annualized_real_return":ann([x["real"] for x in portfolio]) if len(segs)==1 else None,
        "worst_segment_max_drawdown":min((mdd([x["real"] for x in s]) for s in segs),default=None),
        "horizons":{}},
      "methodology":[
        "Equity total 52%: A shares 20.8%, US 20.8%, other markets 20.8%; other markets split equally between EFA and EEM ETF proxies.",
        "Bonds total 28%: ChinaBond Aggregate Wealth 19.6%, US IEF 7-10y ETF proxy 8.4%.",
        "Gold 10%; CNY cash 10%. Target weights reset monthly; no transaction costs, taxes or withholding are deducted.",
        "Real CNY return=(1+nominal portfolio return)/(1+China CPI MoM)-1.",
        "Only months with every portfolio leg and CPI observed are retained; no interpolation, forward fill, zero fill or cross-gap windows.",
        "Historical rolling-window negative share is descriptive, not a forecast probability. Windows overlap.",
        "Block bootstrap uses 3,000 paths and 12/24/36-month blocks, resampling within one contiguous segment per path.",
        "This is a proxy baseline, not an official-index portfolio. EFA/EEM/IEF are ETF proxies; CSI300 and S&P 500 return histories are third-party index data; gold is price return, not a total-return index."
      ]}
    for h in HORIZONS:
        wins=[]
        for s in segs:
            rr=[x["real"] for x in s]
            for end in range(h,len(rr)+1):
                w=rr[end-h:end]; wins.append({"total":compound(w)-1,"ann":ann(w)})
        if not wins:
            result["proxy_portfolio"]["horizons"][str(h)]={"status":"INSUFFICIENT_SAMPLE","windows":0};continue
        vals=[x["total"] for x in wins]; av=[x["ann"] for x in wins]
        boots={str(b):bootstrap([[x["real"] for x in s] for s in segs],h,b,20261208+h*100+b) for b in BLOCKS}
        result["proxy_portfolio"]["horizons"][str(h)]={"status":"PASS","windows":len(wins),
          "annualized_return_median":statistics.median(av),"annualized_return_p05":pct(av,.05),
          "annualized_return_p95":pct(av,.95),"probability_negative":sum(v<0 for v in vals)/len(vals),
          "max_drawdown_worst_segment":min(mdd([x["real"] for x in s]) for s in segs),
          "block_bootstrap":boots}
    CSV_OUT.parent.mkdir(parents=True,exist_ok=True)
    with CSV_OUT.open("w",encoding="utf-8",newline="") as f:
        wr=csv.DictWriter(f,fieldnames=["month","nominal_return_cny_pct","china_cpi_mom_pct","real_return_cny_pct"])
        wr.writeheader();wr.writerows(out)
    result["portfolio_monthly_file"]="data/investment-portfolio-monthly.csv"
    result["portfolio_monthly_sha256"]=sha(CSV_OUT)
    OUT.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({"status":result["status"],"proxy":result["proxy_portfolio"]["status"],
      "coverage":[result["proxy_portfolio"]["coverage_start"],result["proxy_portfolio"]["coverage_end"]],
      "observations":result["proxy_portfolio"]["observations"],"official":result["official_data_portfolio"]},ensure_ascii=False,indent=2))
if __name__=="__main__":main()
