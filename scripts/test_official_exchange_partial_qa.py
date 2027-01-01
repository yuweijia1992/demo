#!/usr/bin/env python3
"""Assert that incomplete histories remain warnings, not false data-integrity failures."""
import json, subprocess, sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
run=subprocess.run([sys.executable,"scripts/validate_official_exchange_data.py"],
                   cwd=ROOT,text=True,capture_output=True)
if run.returncode:
    raise SystemExit(run.stdout+"\n"+run.stderr)
p=ROOT/"data/contrarian/official-exchange-qa.json"
d=json.loads(p.read_text(encoding="utf-8"))
assert d["data_integrity_status"]=="PASS"
assert d["completeness_status"] in ("COMPLETE","PARTIAL_OFFICIAL_HISTORY")
assert d["overall"] != "FAILED"
assert d["checks"]["margin_unique_date"] is True
assert d["checks"]["margin_exchange_pair_and_sum"] is True
assert d["checks"]["etf_unique_date_code"] is True
assert d["checks"]["source_attribution"] is True
if d["completeness_status"] != "COMPLETE":
    assert d["coverage_warnings"]
    assert d["checks"]["margin_date_coverage_at_least_99_9pct"] is False or d["checks"]["etf_trading_day_coverage_at_least_98pct"] is False
proxy=d["margin_proxy"]
assert proxy["is_official"] is False and proxy["strategy_eligible"] is False
print(json.dumps({
    "status":"PASS",
    "data_integrity_status":d["data_integrity_status"],
    "completeness_status":d["completeness_status"],
    "official_margin_coverage":d["margin"]["matched_coverage"],
    "official_margin_rows":d["margin"]["rows"],
    "official_margin_expected_calendar_rows":d["margin"]["sse_source_rows"],
    "coverage_warnings":d["coverage_warnings"],
    "cross_check_warnings":d["cross_check_warnings"],
    "overall":d["overall"]
},ensure_ascii=False,indent=2))
