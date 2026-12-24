#!/usr/bin/env python3
"""Acceptance checks for the consolidated investment research data foundation audit."""
import json, subprocess, sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
run=subprocess.run([sys.executable,"scripts/audit_research_data_foundation.py"],cwd=ROOT,capture_output=True,text=True)
if run.returncode:
    raise SystemExit(run.stdout+"\n"+run.stderr)
p=ROOT/"data/research-data-foundation-audit.json"
a=json.loads(p.read_text(encoding="utf-8"))
assert a["overall_status"]=="PARTIAL"
assert a["common_sample"]["common_observations"]==a["portfolio_return_matrix"]["observations"]
assert a["common_sample"]["segments"]==2
assert a["portfolio_return_matrix"]["recomputed_against_source_matrix"] is True
assert a["point_in_time_financials"]["annual_financial_metric_values"]==4612
assert a["point_in_time_financials"]["values_with_announcement_dates"]==4158
assert a["historical_index_constituents"]["status"]=="PARTIAL_US_ONLY"
assert a["official_index_total_returns"][2]["observations"]["count"]==0
assert len(a["source_file_sha256"])>=7
print(json.dumps({"status":"PASS","common_observations":a["common_sample"]["common_observations"],
 "segments":a["common_sample"]["segments"],"pit_dated":a["point_in_time_financials"]["values_with_announcement_dates"],
 "pit_total":a["point_in_time_financials"]["annual_financial_metric_values"],
 "membership":a["historical_index_constituents"]["status"]},ensure_ascii=False,indent=2))
