#!/usr/bin/env python3
"""Fail-closed validation of the current audited dividend-low-vol data pipeline.

This validator consumes daily_and_monthly_qa.json, the authoritative output from
acquire_csi_fx.py + normalize_monthly.py. It does not claim the Shiller proxy is
the official licensed SPTR index.
"""
import hashlib, json
from pathlib import Path
from datetime import datetime, timezone

ROOT=Path(__file__).resolve().parents[2]
BASE=ROOT/"data/research/dividend-low-vol"
RAW=BASE/"raw"
MONTHLY=BASE/"monthly"
REPORTS=BASE/"reports"
OUT=BASE/"audit"
INDEX_FILES={
    "H00922":"csi_dividend_total_return.csv",
    "H20269":"csi_dividend_lowvol_total_return.csv",
    "H20955":"csi_dividend_lowvol100_total_return.csv",
    "H00300":"csi300_total_return.csv",
}

def sha256(path):
    h=hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda:f.read(1024*1024),b""):
            h.update(block)
    return h.hexdigest()

def main():
    OUT.mkdir(parents=True,exist_ok=True)
    qa_path=REPORTS/"daily_and_monthly_qa.json"
    failures=[]
    warnings=[]
    if not qa_path.exists():
        raise SystemExit("Missing authoritative daily_and_monthly_qa.json; run acquisition pipeline first.")
    qa=json.loads(qa_path.read_text(encoding="utf-8"))
    results={}
    for code,filename in INDEX_FILES.items():
        matches=[(k,v) for k,v in qa.get("indexes",{}).items() if v.get("file")==filename]
        if not matches:
            failures.append("No QA entry for "+code)
            continue
        key,item=matches[0]
        path=RAW/filename
        if not path.exists():
            failures.append("Missing "+str(path.relative_to(ROOT)))
            continue
        checks={
            "identity_status":item.get("current_acquisition_status"),
            "daily_status":item.get("status"),
            "rows":item.get("rows"),
            "start":item.get("first_date"),
            "end":item.get("last_date"),
            "duplicates":item.get("duplicate_dates"),
            "nonpositive_levels":item.get("nonpositive_levels"),
            "weekend_rows":item.get("weekend_rows"),
            "missing_vs_H00300":item.get("trading_days_vs_h00300_missing"),
            "extra_vs_H00300":item.get("trading_days_vs_h00300_extra"),
            "outliers_abs_gt_20pct":len(item.get("daily_return_abs_gt_20pct",[])),
            "max_abs_daily_return":item.get("max_abs_daily_return"),
            "sha256":sha256(path),
            "bytes":path.stat().st_size,
        }
        results[code]=checks
        if checks["identity_status"]!="PASS_IDENTITY_AND_STRUCTURE" or checks["daily_status"]!="PASS":
            failures.append(code+": index identity or daily QA not PASS")
        if checks["duplicates"]!=0 or checks["nonpositive_levels"]!=0 or checks["weekend_rows"]!=0:
            failures.append(code+": duplicate/nonpositive/weekend records found")
        if checks["missing_vs_H00300"]!=0 or checks["extra_vs_H00300"]!=0:
            failures.append(code+": trading dates do not match H00300")
        if checks["outliers_abs_gt_20pct"]!=0:
            warnings.append(code+": daily returns >20% require manual review")
    fx=qa.get("fx",{})
    fx_status=fx.get("combined_status")
    fx_file=RAW/"usd_cny_midpoint_daily_2006_current.csv"
    if not fx_file.exists():
        failures.append("Missing combined USD/CNY daily history")
    if fx_status!="PASS_WITH_CURRENT_YEAR_SOURCE" or not fx.get("current_year_coverage_complete"):
        failures.append("USD/CNY historical/current-year coverage not PASS")
    if fx.get("duplicate_dates_removed")!=0 or fx.get("weekend_rows")!=0 or fx.get("daily_abs_change_gt_2pct",0)>0:
        failures.append("USD/CNY duplicate/weekend/large daily move check failed")
    panel=qa.get("panel",{})
    if panel.get("status")!="PASS_FIVE_EQUITY_PROXY_PANEL":
        failures.append("Five-equity monthly proxy panel not PASS")
    panel_files=[MONTHLY/panel.get("rebased_file",""),MONTHLY/panel.get("returns_file","")]
    for p in panel_files:
        if not p.exists(): failures.append("Missing "+str(p.relative_to(ROOT)))
    sp=qa.get("sp500_proxy",{})
    warnings.append("S&P 500 is a Shiller-derived monthly total-return proxy, not the official licensed SPTR history.")
    warnings.append("The five-equity comparison is not the full 52/28/10/10 portfolio; bonds, gold, cash, CPI, rebalancing and spending tests remain separate work.")
    warnings.append("Dividend-index observations before official publication dates are backfilled historical index values, not real-time investable observations.")
    status="FAIL" if failures else "PASS_WITH_LIMITATIONS"
    report={
        "generated_utc":datetime.now(timezone.utc).isoformat(),
        "status":status,
        "core_four_CSI_daily_QA":"PASS" if len(results)==4 and not failures else "FAIL",
        "indexes":results,
        "fx":{
            "status":fx_status,"rows":fx.get("combined_rows"),
            "start":fx.get("first_date"),"end":fx.get("last_date"),
            "current_year_rows":fx.get("current_year_rows"),
            "current_year_coverage_complete":fx.get("current_year_coverage_complete"),
            "source_2006_2025":"SAFE official historical workbook",
            "source_2026":"SAFE official current-year query page (data supplied by CFETS)",
            "file_sha256":sha256(fx_file) if fx_file.exists() else None,
        },
        "five_equity_monthly_panel":panel,
        "sp500_proxy":sp,
        "failures":failures,
        "limitations":warnings,
        "authoritative_qa_file":str(qa_path.relative_to(ROOT)),
        "authoritative_qa_sha256":sha256(qa_path),
    }
    (OUT/"qa_report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    lines=[
        "# 红利低波研究：数据质量审计","",
        f"**状态：{status}**","",
        "## 核心验收",
        f"- 四条中证全收益指数：{report['core_four_CSI_daily_QA']}",
        f"- USD/CNY日频：{fx_status}；{fx.get('first_date')}—{fx.get('last_date')}；{fx.get('combined_rows')}条",
        f"- 五类股票资产月频比较：{panel.get('status')}；{panel.get('first_month')}—{panel.get('last_month')}；{panel.get('rows')}个月",
        "",
        "## 指数审计"
    ]
    for code,x in results.items():
        lines.append(f"- {code}: {x['start']}—{x['end']}，{x['rows']}条；重复{x['duplicates']}、交易日缺口{x['missing_vs_H00300']}；SHA256 {x['sha256']}")
    lines += ["","## 限制"]+["- "+x for x in warnings]
    lines += ["","## 失败项"]+["- "+x for x in failures]
    (OUT/"qa_report.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
    print(json.dumps({"status":status,"failures":failures,"indexes":len(results),"fx":fx_status,"panel":panel.get("status")},ensure_ascii=False))
    if failures: raise SystemExit(2)

if __name__=="__main__":
    main()
