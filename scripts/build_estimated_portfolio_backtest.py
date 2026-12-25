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
    result["quarantine_policy"] = "Raw H11025 2016-09 remains blank and unmodified. In this separate estimated matrix, the 511990 adjusted cash ETF return proxy substitutes for the seven H11025 gap months 2016-09..2017-03; these are ETF proxy values, not H11025 observations."
    result.setdefault("methodology", []).append("Input fields include explicitly flagged alternate-source and modelled values documented in investment-estimation-audit.json; this engine itself performs no additional missing-value fill.")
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
