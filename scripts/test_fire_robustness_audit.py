#!/usr/bin/env python3
"""Validate regime, correlation, block length and deterministic stress outputs."""
import json,hashlib
from pathlib import Path
p=Path("data/fire-robustness-audit.json")
d=json.loads(p.read_text(encoding="utf-8"))
assert d["sample"]["months"]==249 and d["sample"]["regime_count"]==3
assert set(d["historical_regimes"])=={"2006_2012","2013_2019","2020_2026"}
for v in d["historical_regimes"].values():
 assert v["observations"]>=60
 assert set(v["portfolio_metrics"])=={"0.42","0.45","0.52"}
 assert len(v["asset_correlations"])==6
 assert all(x is None or -1.000001<=x<=1.000001 for x in v["asset_correlations"].values())
assert set(d["block_length_sensitivity"])=={"42_equity","45_equity","52_equity"}
for e in d["block_length_sensitivity"].values():
 for mode in ("fixed","dynamic"):
  assert set(e[mode]["depletion_share_by_block_months"])=={"12","24","36"}
  assert all(v is None or 0<=v<=1 for v in e[mode]["depletion_share_by_block_months"].values())
assert len(d["deterministic_50y_stress_scenarios"])==5
for scenario in d["deterministic_50y_stress_scenarios"].values():
 assert len(scenario["results"])==6
 assert all(x["is_probability"] is False for x in scenario["results"])
assert len(d["source_matrix_sha256"])==64 and len(d["source_fire_sha256"])==64
print(json.dumps({"status":"PASS","regimes":3,"block_lengths":3,"deterministic_scenarios":5,"results":30},ensure_ascii=False))
