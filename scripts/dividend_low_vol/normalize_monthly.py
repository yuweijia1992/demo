#!/usr/bin/env python3
"""Audit daily CSI total-return series and create month-end RMB comparison panel.

The US equity leg is explicitly a Shiller-derived monthly total-return proxy,
not the licensed official S&P 500 Total Return Index (SPTR).
"""
from pathlib import Path
from datetime import date
import hashlib, json, math
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data/research/dividend-low-vol/raw"
MONTHLY = ROOT / "data/research/dividend-low-vol/monthly"
REPORTS = ROOT / "data/research/dividend-low-vol/reports"
MONTHLY.mkdir(parents=True, exist_ok=True)
REPORTS.mkdir(parents=True, exist_ok=True)

INDEXES = {
    "csi_dividend_total_return": {"code":"H00922","name":"中证红利全收益","publish":"2008-05-26"},
    "csi_dividend_lowvol_total_return": {"code":"H20269","name":"中证红利低波全收益","publish":"2013-12-19"},
    "csi_dividend_lowvol100_total_return": {"code":"H20955","name":"中证红利低波100全收益","publish":"2017-05-26"},
    "csi300_total_return": {"code":"H00300","name":"沪深300全收益","publish":"2005-04-08"},
}
TODAY = pd.Timestamp.now().normalize()
CURRENT_MONTH = TODAY.to_period("M").strftime("%Y-%m")
def sha(path):
    h=hashlib.sha256()
    with open(path,"rb") as f:
        for b in iter(lambda:f.read(1<<20),b""): h.update(b)
    return h.hexdigest()

def month_end(df, date_col="date", value_col="level"):
    x=df.copy()
    x[date_col]=pd.to_datetime(x[date_col],errors="coerce")
    x=x.dropna(subset=[date_col]).sort_values(date_col)
    x["month"]=x[date_col].dt.to_period("M").astype(str)
    x=x.groupby("month",as_index=False).tail(1).sort_values("month")
    x["is_complete_month"]=x["month"] < CURRENT_MONTH
    return x

qa={"run_date":date.today().isoformat(),"current_partial_month":CURRENT_MONTH,"indexes":{},"fx":{},"panel":{},"limitations":[]}
ACQ_DIAG_PATH=REPORTS/"first_csi_fx_acquisition_diagnostics.json"
try:
    ACQ_DIAG=json.loads(ACQ_DIAG_PATH.read_text(encoding="utf-8"))
except Exception:
    ACQ_DIAG={}
daily={}
monthly_series={}

# Daily CSI index audit and month-end normalization.
for key,meta in INDEXES.items():
    path=RAW/f"{key}.csv"
    if not path.exists():
        qa["indexes"][key]={"status":"MISSING","file":str(path)}
        continue
    df=pd.read_csv(path)
    df["date"]=pd.to_datetime(df["date"],errors="coerce")
    df["level"]=pd.to_numeric(df["level"],errors="coerce")
    df=df.dropna(subset=["date","level"]).sort_values("date").reset_index(drop=True)
    dup=int(df["date"].duplicated().sum())
    nonpositive=int((df["level"]<=0).sum())
    weekends=int((df["date"].dt.day_of_week>=5).sum())
    ret=df["level"].pct_change()
    out20=df.loc[ret.abs()>0.20,["date"]].copy()
    out20["daily_return"]=ret[ret.abs()>0.20].values
    out10=df.loc[ret.abs()>0.10,["date"]].copy()
    out10["daily_return"]=ret[ret.abs()>0.10].values
    dates=set(df["date"].dt.strftime("%Y-%m-%d"))
    daily[key]=df
    m=month_end(df)
    m["month_end_date"]=m["date"].dt.strftime("%Y-%m-%d")
    m["level"]=m["level"].astype(float)
    m["index_code"]=meta["code"]
    m["index_name"]=meta["name"]
    m["published_on"]=meta["publish"]
    m["backfilled_before_publication"]=m["month_end_date"] < meta["publish"]
    out=m[["month","month_end_date","level","index_code","index_name","published_on","backfilled_before_publication","is_complete_month"]]
    out.to_csv(MONTHLY/f"{key}_month_end.csv",index=False)
    monthly_series[key]=out.rename(columns={"level":key+"_level"})[["month",key+"_level"]]
    qa["indexes"][key]={
        "status":"PASS" if dup==0 and nonpositive==0 and weekends==0 else "FAIL",
        "file":path.name,"sha256":sha(path),"rows":int(len(df)),
        "first_date":df["date"].min().strftime("%Y-%m-%d"),
        "last_date":df["date"].max().strftime("%Y-%m-%d"),
        "duplicate_dates":dup,"nonpositive_levels":nonpositive,"weekend_rows":weekends,
        "daily_return_abs_gt_20pct":out20.assign(date=out20.date.dt.strftime("%Y-%m-%d")).to_dict("records"),
        "daily_return_abs_gt_10pct_count":int(len(out10)),
        "max_abs_daily_return":float(ret.abs().max()) if ret.notna().any() else None,
        "trading_days_vs_h00300_missing":None,"trading_days_vs_h00300_extra":None,
        "month_end_rows":int(len(out)),
        "latest_month_is_partial":bool(len(out) and not bool(out.iloc[-1]["is_complete_month"])),
        "current_acquisition_status":ACQ_DIAG.get("indexes",{}).get(key,{}).get("status","UNKNOWN"),
        "month_end_file":f"{key}_month_end.csv"
    }

# Exact date alignment against the CSI 300 total-return trading calendar.
benchmark=daily.get("csi300_total_return")
if benchmark is not None:
    bdates=set(benchmark["date"].dt.strftime("%Y-%m-%d"))
    for key,df in daily.items():
        dates=set(df["date"].dt.strftime("%Y-%m-%d"))
        qa["indexes"][key]["trading_days_vs_h00300_missing"]=len(bdates-dates)
        qa["indexes"][key]["trading_days_vs_h00300_extra"]=len(dates-bdates)
        if bdates != dates:
            qa["indexes"][key]["status"]="FAIL"

# FX primary historical source: SAFE 1994-2025; append ChinaMoney official
# current-year rows only after 2025-12-31. No spot-rate substitution.
safe_path=RAW/"usd_cny_midpoint_from_safe_1994_2025.csv"
fx_parts=[]
if safe_path.exists():
    safe=pd.read_csv(safe_path)
    safe["date"]=pd.to_datetime(safe["date"],errors="coerce")
    safe["usd_cny"]=pd.to_numeric(safe["usd_cny"],errors="coerce")
    safe=safe.dropna(subset=["date","usd_cny"]).sort_values("date")
    safe=safe[(safe["date"]>="2006-01-04") & (safe["date"]<="2025-12-31")].copy()
    safe["source"]="SAFE historical central parity"
    fx_parts.append(safe)
    qa["fx"]["safe_2006_2025"]={
        "sha256":sha(safe_path),"rows":int(len(safe)),
        "first_date":safe.date.min().strftime("%Y-%m-%d") if len(safe) else None,
        "last_date":safe.date.max().strftime("%Y-%m-%d") if len(safe) else None,
        "duplicate_dates":int(safe.date.duplicated().sum()),
        "weekend_rows":int((safe.date.dt.day_of_week>=5).sum())
    }
year=TODAY.year
current_fx_path=RAW/f"usd_cny_midpoint_safe_{year}.csv"
current_fx_source="SAFE official current-year query page"
if not current_fx_path.exists():
    current_fx_path=RAW/f"usd_cny_midpoint_cfets_{year}.csv"
    current_fx_source="ChinaMoney/CFETS current-year central parity"
if current_fx_path.exists():
    cy=pd.read_csv(current_fx_path)
    cy["date"]=pd.to_datetime(cy["date"],errors="coerce")
    cy["usd_cny"]=pd.to_numeric(cy["usd_cny"],errors="coerce")
    cy=cy.dropna(subset=["date","usd_cny"]).sort_values("date")
    cy=cy[cy["date"]>=pd.Timestamp(f"{year}-01-01")].copy()
    cy["source"]=current_fx_source
    fx_parts.append(cy)
    qa["fx"]["current_year"]={
        "source":current_fx_source,"sha256":sha(current_fx_path),"rows":int(len(cy)),
        "first_date":cy.date.min().strftime("%Y-%m-%d") if len(cy) else None,
        "last_date":cy.date.max().strftime("%Y-%m-%d") if len(cy) else None,
        "duplicate_dates":int(cy.date.duplicated().sum()),
        "weekend_rows":int((cy.date.dt.day_of_week>=5).sum())
    }
if fx_parts:
    fx=pd.concat(fx_parts,ignore_index=True).sort_values("date")
    dup=int(fx.date.duplicated().sum())
    fx=fx.drop_duplicates("date",keep="last").sort_values("date").reset_index(drop=True)
    fx["daily_return"]=fx["usd_cny"].pct_change()
    fx["abs_daily_change_gt_2pct"]=fx["daily_return"].abs()>0.02
    fxweek=int((fx.date.dt.day_of_week>=5).sum())
    fx.to_csv(RAW/"usd_cny_midpoint_daily_2006_current.csv",index=False)
    fxm=month_end(fx)
    fxm["month_end_date"]=fxm["date"].dt.strftime("%Y-%m-%d")
    fxm["usd_cny"]=fxm["usd_cny"].astype(float)
    fxm[["month","month_end_date","usd_cny","source","is_complete_month"]].to_csv(MONTHLY/"usd_cny_month_end.csv",index=False)
    fxm=fxm.rename(columns={"usd_cny":"usd_cny"})
    fx_month=fxm[["month","usd_cny","month_end_date"]].rename(columns={"month_end_date":"fx_month_end_date"})
    current_rows=fx[fx["date"]>=pd.Timestamp(f"{year}-01-01")]
    current_year_complete=(len(current_rows)>0 and
                           current_rows.date.min()<=pd.Timestamp(f"{year}-01-05") and
                           current_rows.date.max()>=TODAY-pd.Timedelta(days=3))
    qa["fx"].update({
        "combined_status":"PASS_WITH_CURRENT_YEAR_SOURCE" if current_year_complete else "HISTORICAL_ONLY_OR_PARTIAL_CURRENT_YEAR",
        "combined_rows":int(len(fx)),"first_date":fx.date.min().strftime("%Y-%m-%d"),
        "last_date":fx.date.max().strftime("%Y-%m-%d"),"duplicate_dates_removed":dup,
        "weekend_rows":fxweek,"daily_abs_change_gt_2pct":int(fx["abs_daily_change_gt_2pct"].sum()),
        "maximum_calendar_gap_days":int(fx.date.diff().dt.days.max()) if len(fx)>1 else None,
        "current_year_first_date":current_rows.date.min().strftime("%Y-%m-%d") if len(current_rows) else None,
        "current_year_last_date":current_rows.date.max().strftime("%Y-%m-%d") if len(current_rows) else None,
        "current_year_rows":int(len(current_rows)),
        "current_year_coverage_complete":bool(current_year_complete),
        "monthly_rows":int(len(fxm)),"monthly_file":"usd_cny_month_end.csv",
        "daily_file":"usd_cny_midpoint_daily_2006_current.csv"
    })
else:
    fx_month=None
    qa["fx"]["combined_status"]="MISSING"
    qa["limitations"].append("No verified USD/CNY daily file found.")

# Shiller-derived monthly US total-return proxy: convert by same-month month-end
# central parity; keep the label and limitation explicit.
sh_path=RAW/"sp500_total_return.csv"
sp_cny=None
if sh_path.exists() and fx_month is not None:
    sh=pd.read_csv(sh_path)
    sh["date"]=pd.to_datetime(sh["date"],errors="coerce")
    sh["level_usd"]=pd.to_numeric(sh["level"],errors="coerce")
    sh=sh.dropna(subset=["date","level_usd"])
    sh["month"]=sh["date"].dt.to_period("M").astype(str)
    sh=sh[(sh["month"]>="2006-01") & (sh["month"]<=CURRENT_MONTH)]
    sh=sh.sort_values("date").groupby("month",as_index=False).tail(1)
    sp_cny=sh.merge(fx_month,on="month",how="inner")
    sp_cny["level_cny_proxy"]=sp_cny["level_usd"]*sp_cny["usd_cny"]
    sp_cny["sp500_source"]="Shiller-derived monthly total-return proxy; not official SPTR"
    sp_cny["shiller_month_label"]=sp_cny["date"].dt.strftime("%Y-%m-%d")
    sp_cny["date"]=sp_cny["date"].dt.strftime("%Y-%m-%d")
    sp_cny.to_csv(MONTHLY/"sp500_total_return_cny_monthly_proxy.csv",index=False)
    qa["sp500_proxy"]={
        "status":"AVAILABLE_PROXY_ONLY","rows":int(len(sp_cny)),
        "first_month":sp_cny.month.min() if len(sp_cny) else None,
        "last_month":sp_cny.month.max() if len(sp_cny) else None,
        "source_file":sh_path.name,"source_sha256":sha(sh_path),
        "fx_file":"usd_cny_month_end.csv",
        "note":"Shiller monthly index uses monthly-average price construction and is not official daily SPTR. RMB conversion uses same-calendar-month month-end USD/CNY central parity."
    }
else:
    qa["sp500_proxy"]={"status":"MISSING_SHILLER_OR_FX"}

# Create an inner-joined five-equity monthly panel. Exclude the current partial
# month from performance comparison; retain partial-month observations in
# individual month-end files with an explicit flag.
panel=None
for key,ser in monthly_series.items():
    panel=ser.copy() if panel is None else panel.merge(ser,on="month",how="inner")
if panel is not None and sp_cny is not None:
    panel=panel.merge(sp_cny[["month","level_cny_proxy","usd_cny","fx_month_end_date"]],on="month",how="inner")
    panel=panel[panel["month"]<CURRENT_MONTH].sort_values("month").reset_index(drop=True)
    asset_cols=[k+"_level" for k in monthly_series.keys()]+["level_cny_proxy"]
    if len(panel)>1:
        for c in asset_cols:
            panel[c+"_base1000"]=panel[c]/panel[c].iloc[0]*1000.0
        base_cols=[c+"_base1000" for c in asset_cols]
        panel[["month","fx_month_end_date"]+base_cols].to_csv(MONTHLY/"five_equity_common_monthly_panel_base1000.csv",index=False)
        rets=panel[base_cols].pct_change()
        rets.insert(0,"month",panel["month"])
        rets.to_csv(MONTHLY/"five_equity_common_monthly_returns.csv",index=False)
        summary=[]
        roll=[]
        for c in base_cols:
            v=panel[c].astype(float)
            r=v.pct_change().dropna()
            n=len(r)
            cagr=(v.iloc[-1]/v.iloc[0])**(12/n)-1 if n else None
            vol=float(r.std(ddof=1)*(12**0.5)) if n>1 else None
            dd=v/v.cummax()-1
            summary.append({
                "series":c.replace("_base1000",""),"first_month":panel.month.iloc[0],
                "last_month":panel.month.iloc[-1],"months":len(panel),"monthly_cagr":cagr,
                "annualized_monthly_volatility":vol,"max_monthly_drawdown":float(dd.min()),
                "positive_month_ratio":float((r>0).mean()) if n else None,
            })
            for win,label in [(36,"3Y"),(60,"5Y"),(120,"10Y")]:
                rr=v/v.shift(win)-1
                for k,val in zip(panel["month"],rr):
                    roll.append({"series":c.replace("_base1000",""),"window":label,"month":k,"rolling_return":val})
        pd.DataFrame(summary).to_csv(REPORTS/"five_equity_monthly_proxy_summary.csv",index=False)
        rolling_df=pd.DataFrame(roll)
        rolling_df.to_csv(REPORTS/"five_equity_monthly_proxy_rolling_returns.csv",index=False)
        rolling_valid=rolling_df.dropna(subset=["rolling_return"])
        rolling_dist=(rolling_valid.groupby(["series","window"])["rolling_return"]
            .agg(n="count",minimum="min",p10=lambda x:x.quantile(0.10),
                 median="median",p90=lambda x:x.quantile(0.90),maximum="max",
                 positive_ratio=lambda x:(x>0).mean()).reset_index())
        rolling_dist.to_csv(REPORTS/"five_equity_monthly_proxy_rolling_distribution.csv",index=False)
        qa["panel"]={"status":"PASS_FIVE_EQUITY_PROXY_PANEL","rows":int(len(panel)),
                     "first_month":panel.month.iloc[0],"last_month":panel.month.iloc[-1],
                     "assets":asset_cols,"rebased_file":"five_equity_common_monthly_panel_base1000.csv",
                     "returns_file":"five_equity_common_monthly_returns.csv",
                     "summary_file":"five_equity_monthly_proxy_summary.csv",
                     "rolling_file":"five_equity_monthly_proxy_rolling_returns.csv",
                     "rolling_distribution_file":"five_equity_monthly_proxy_rolling_distribution.csv"}
    else:
        qa["panel"]={"status":"INSUFFICIENT_COMMON_MONTHS","rows":int(len(panel))}
else:
    qa["panel"]={"status":"NOT_READY","reason":"Need four CSI month-end series, Shiller monthly proxy and USD/CNY monthly series."}

qa["limitations"].extend([
    "Only completed calendar months enter the common comparison panel; current partial month is excluded.",
    "The S&P 500 leg is a Shiller-derived monthly total-return proxy, not the official licensed SPTR history; daily SPTR drawdowns are not represented.",
    "This five-series equity comparison is not the full 52/28/10/10 portfolio backtest. Bonds, gold, cash, rebalancing, CPI and spending sequence tests require their own audited series.",
    "For current-year USD/CNY, only the 2026 SAFE query table is appended to the 1994-2025 SAFE workbook. If the 2026 start or latest-date checks fail, the output is treated as partial and not a complete daily history.",
    "Dividend-index observations before their official publication dates are backfilled history. They are separated from the post-publication live observation period in each monthly file."
])
out=REPORTS/"daily_and_monthly_qa.json"
out.write_text(json.dumps(qa,ensure_ascii=False,indent=2),encoding="utf-8")

# SHA256 inventory for all raw, normalized monthly and report artifacts.
hash_inventory=[]
for folder in [RAW,MONTHLY,REPORTS]:
    for path in sorted(folder.glob("*")):
        if not path.is_file() or path.name=="file_sha256_manifest.json":
            continue
        hash_inventory.append({
            "path":str(path.relative_to(ROOT)).replace("\\","/"),
            "bytes":path.stat().st_size,
            "sha256":sha(path)
        })
hash_manifest={
    "project":"红利低波ETF 2006—2026历史回测与估值研究",
    "generated_on":date.today().isoformat(),
    "algorithm":"SHA-256",
    "files":hash_inventory
}
(REPORTS/"file_sha256_manifest.json").write_text(
    json.dumps(hash_manifest,ensure_ascii=False,indent=2),encoding="utf-8")

print(json.dumps({
    "index_status":{k:v.get("status") for k,v in qa["indexes"].items()},
    "fx_status":qa["fx"].get("combined_status"),
    "fx_coverage":[qa["fx"].get("first_date"),qa["fx"].get("last_date")],
    "sp500_proxy":qa["sp500_proxy"].get("status"),
    "panel":qa["panel"],
    "qa_file":str(out.relative_to(ROOT))
},ensure_ascii=False))
