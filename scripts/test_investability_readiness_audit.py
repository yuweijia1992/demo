#!/usr/bin/env python3
"""Verify formal strategy eligibility remains blocked until all investment evidence is present."""
import json
from pathlib import Path
root=Path(".")
p=json.loads((root/"data/asset-returns/investability-readiness-audit.json").read_text(encoding="utf-8"))
assert p["status"]=="BLOCKED_NOT_FORMALLY_INVESTABLE"
assert p["classification"]=="ESTIMATED_PROXY_RESEARCH_ONLY"
assert p["asset_count"]==7 and p["row_count"]==7*249
assert p["formal_backtest_eligible_rows"]==0
assert p["formal_strategy_eligible"] is False
assert p["estimated_research_layer_available"] is True
assert len(p["blocking_gaps"])>=6
print(json.dumps({"status":"PASS_RESEARCH_ONLY_GATES","assets":p["asset_count"],"rows":p["row_count"],"formal_backtest_eligible":0,"blockers":len(p["blocking_gaps"])},ensure_ascii=False))
