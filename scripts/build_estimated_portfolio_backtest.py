#!/usr/bin/env python3
"""Build the estimated/proxy portfolio backtest using the existing audited engine."""
from __future__ import annotations
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENGINE_PATH = ROOT / "scripts/build_portfolio_backtest.py"
MATRIX = ROOT / "data/investment-monthly-estimated.csv"
MANIFEST = ROOT / "data/investment-estimation-audit.json"
OUT = ROOT / "data/investment-portfolio-backtest-estimated.json"
CSV_OUT = ROOT / "data/investment-portfolio-monthly-estimated.csv"

def main():
    spec = importlib.util.spec_from_file_location("estimated_backtest_engine", ENGINE_PATH)
    if spec is None or spec.loader is None:
        raise RuntimeError("Could not load the existing portfolio backtest engine")
    engine = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(engine)

    engine.MATRIX = MATRIX
    engine.MANIFEST = MANIFEST
    engine.OUT = OUT
    engine.CSV_OUT = CSV_OUT
    engine.QUARANTINED_MONTHS = set()
    engine.WEIGHTS = {
        "csi300_total_return_pct": 0.20,
        "cn_dividend_total_return_cny_pct": 0.14,
        "hang_seng_estimated_proxy_total_return_cny_pct": 0.08,
        "sp500_total_return_cny_pct": 0.10,
        "china_bond_wealth_return_cny_pct": 0.28,
        "gold_cny_return_pct": 0.10,
        "cny_cash_total_return_estimated_pct": 0.10,
    }
    engine.NAMES = {
        "csi300_total_return_pct": "A股宽基：沪深300全收益（缺失尾部由H00300替代官方源补齐）",
        "cn_dividend_total_return_cny_pct": "A股红利：中证红利H00922全收益（上市前历史为回溯值）",
        "hang_seng_estimated_proxy_total_return_cny_pct": "港股：2800.HK ETF代理 + 前段恒生价格/股息模型",
        "sp500_total_return_cny_pct": "美股：标普500第三方/Shiller人民币总回报代理",
        "china_bond_wealth_return_cny_pct": "中国债券：中债财富候选序列",
        "gold_cny_return_pct": "黄金：人民币金价变动",
        "cny_cash_total_return_estimated_pct": "现金：H11025货币指数 + 511990现金ETF代理",
    }
    engine.main()

    result = json.loads(OUT.read_text(encoding="utf-8"))
    audit = json.loads(MANIFEST.read_text(encoding="utf-8"))
    result["matrix_file"] = str(MATRIX.relative_to(ROOT))
    result["quarantine_policy"] = "Raw H11025 2016-09 remains blank and unmodified. In this separate estimated matrix, the 511990 adjusted cash ETF return proxy substitutes for the seven H11025 gap months 2016-09..2017-03; these are ETF proxy values, not H11025 observations."
    result["methodology"] = [
        "Equity total 52%: A-share broad 20% (CSI300 total return with H00300 alternate-source tail), A-share dividend 14% (CSI H00922 total return with pre-publication backfill flags), Hong Kong 8% (2800.HK ETF CNY proxy plus explicit pre-ETF HSI price/dividend estimate), and US 10% (third-party S&P 500 CNY total return with Shiller-derived proxy tail).",
        "Bonds total 28%: ChinaBond wealth candidate series; mapping and redistribution rights remain subject to independent verification.",
        "Gold 10% uses RMB gold price changes; this is not a gold fund total-return series. CNY cash 10% uses H11025 when present and 511990 ETF proxy in the seven missing months.",
        "Real CNY return=(1+nominal portfolio return)/(1+China CPI MoM)-1.",
        "The upstream estimated matrix applies only documented alternate-source/index backfill/model substitutions. Each row retains quality, source and method fields; this backtest engine itself performs no additional missing-return fill.",
        "The canonical H11025 2016-09 value remains quarantined and blank. The estimated panel includes 511990 adjusted-return proxies for 2016-09 through 2017-03 without changing the raw source.",
        "Historical rolling-window negative share is descriptive, not a forecast probability. Windows overlap.",
        "Block bootstrap uses contiguous complete estimated-sample segments. Results remain conditional on source-proxy choices and model assumptions.",
        "This is an estimated mixed-source research portfolio, not a pure official-index or fully investable product record. ETF costs, tracking effects, taxes, withholding, fees and execution timing are not fully modelled."
    ]
    quality_by_field = audit.get("field_quality_counts", {})
    for leg in result.get("legs", []):
        leg["quality_counts"] = quality_by_field.get(leg["field"], {})
        leg["status"] = "ESTIMATED_SOURCE_LAYER_WITH_ROW_LEVEL_FLAGS"
    result["data_layer"] = {
        "classification": "ESTIMATED_AND_ALTERNATE_SOURCE_NOT_OFFICIAL_COMPLETE_HISTORY",
        "audit_file": str(MANIFEST.relative_to(ROOT)),
        "dataset_file": str(MATRIX.relative_to(ROOT)),
        "dataset_version": audit.get("dataset_version"),
        "quality_counts": audit.get("field_quality_counts"),
        "limitations": audit.get("limitations"),
    }
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "status": result.get("status"),
        "sample": result.get("proxy_portfolio"),
        "matrix_sha256": result.get("matrix_sha256"),
        "data_classification": result["data_layer"]["classification"],
    }, ensure_ascii=False, indent=2))

if __name__ == "__main__":
    main()
