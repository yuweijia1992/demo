#!/usr/bin/env python3
"""Audit whether the seven-sleeve history is suitable for a formal investable backtest."""
from __future__ import annotations
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STANDARD = ROOT / "data/asset-returns/asset-return-standard-audit.json"
ESTIMATED = ROOT / "data/investment-estimation-audit.json"
RISK = ROOT / "data/research/portfolio-risk-dashboard-estimated.json"
OUT = ROOT / "data/asset-returns/investability-readiness-audit.json"

def load(path):
    return json.loads(path.read_text(encoding="utf-8"))

def main():
    standard = load(STANDARD)
    estimated = load(ESTIMATED)
    risk = load(RISK)
    assets = standard.get("assets", {})
    formal_rows = sum(int(v.get("formal_backtest_eligible_rows", 0)) for v in assets.values())
    blockers = [
        "Formal strategy eligibility is zero in the canonical seven-sleeve panel.",
        "At least one sleeve includes backfilled pre-publication or modelled history.",
        "The historical panel does not prove contemporaneous product availability and adjusted-price source vintage for every month.",
        "Index and source redistribution/licensing rights are not fully confirmed.",
        "Product-level management/custody fees, bid-ask spread, slippage, tax and withholding are not comprehensively modelled.",
        "The historical monthly period label is not a first-known publication timestamp.",
        "Gold is a spot-price return proxy rather than a fully specified investable fund total-return record.",
    ]
    payload = {
        "schema_version": "1.0.0",
        "status": "BLOCKED_NOT_FORMALLY_INVESTABLE",
        "classification": "ESTIMATED_PROXY_RESEARCH_ONLY",
        "generated_at": standard.get("generated_at"),
        "source_standard_audit": "data/asset-returns/asset-return-standard-audit.json",
        "source_estimation_audit": "data/investment-estimation-audit.json",
        "source_risk_dashboard": "data/research/portfolio-risk-dashboard-estimated.json",
        "asset_count": standard.get("asset_count"),
        "row_count": standard.get("row_count"),
        "period_start": standard.get("period_start"),
        "period_end": standard.get("period_end"),
        "formal_backtest_eligible_rows": formal_rows,
        "formal_strategy_eligible": formal_rows > 0 and not blockers,
        "estimated_research_layer_available": estimated.get("status") == "PASS_WITH_MODELLED_PROXY",
        "model_cost_status": risk.get("cost_model_status", "NOT_RECORDED"),
        "blocking_gaps": blockers,
        "policy": "Historical proxy and sensitivity outputs may be used for research comparison only. No return stream is promoted to a formal strategy until product availability, contemporaneous source vintage, redistribution rights, full return construction and realistic execution costs are evidenced.",
    }
    if payload["asset_count"] != 7 or payload["row_count"] != 7 * 249:
        raise SystemExit("Unexpected seven-sleeve panel shape")
    if formal_rows != 0:
        raise SystemExit("A formal backtest eligible row appeared without explicit issuer/product/legal review")
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"status": payload["status"], "assets": payload["asset_count"],
                      "rows": payload["row_count"], "formal_backtest_eligible_rows": formal_rows,
                      "blockers": len(blockers)}, ensure_ascii=False))

if __name__ == "__main__":
    main()
