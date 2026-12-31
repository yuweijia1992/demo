#!/usr/bin/env python3
import hashlib, json, subprocess, sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
r=subprocess.run([sys.executable,"scripts/build_official_exchange_status_summary.py"],cwd=ROOT,capture_output=True,text=True)
if r.returncode: raise SystemExit(r.stdout+"\n"+r.stderr)
p=ROOT/"data/contrarian/official-exchange-status-summary.json"
d=json.loads(p.read_text(encoding="utf-8"))
szse = d["official_margin"]["szse"]
if szse["status"] == "COMPLETE":
    assert d["overall_status"] == "PASS_OFFICIAL_SSE_SZSE_AND_PROXY_VALIDATED"
    assert szse["matched_official_rows"] >= 3000
    assert szse["daily_paired_market_rows"] >= 3000
else:
    assert d["overall_status"] == "PARTIAL_OFFICIAL_SZSE_MISSING_ESTIMATED_PROXY_VALIDATED"
    assert szse["status"] == "NOT_COMPLETE"
    assert szse["daily_paired_market_rows"] < 3000
assert isinstance(szse.get("progress_checkpoint_pending"), int)
assert 0 <= szse["progress_checkpoint_pending"] <= szse["sse_calendar_rows"]
assert d["official_margin"]["sse"]["rows"]>=3000 and d["official_margin"]["sse"]["is_official"] is True
assert d["official_margin"]["bulk_alignment"]["safe_to_align"] is False
assert d["official_margin"]["bulk_alignment"]["same_position_matches"]==7
assert d["official_margin"]["bulk_alignment"]["same_position_mismatches"]==2
assert d["margin_residual_estimate"]["status"]=="PASS"
assert d["margin_residual_estimate"]["data_tier"]=="third_party_derived_estimate"
assert d["margin_residual_estimate"]["is_official"] is False
assert d["margin_residual_estimate"]["strategy_eligible"] is False
assert d["margin_residual_estimate"]["rows"]>=3000
assert d["margin_residual_estimate"]["flagged_rows"]==0
assert d["margin_residual_estimate"]["volume_fields_remain_null"] is True
assert d["official_etf_shares"]["status"]=="PASS"
assert len(d["official_etf_shares"]["codes"])==6
assert d["official_etf_shares"]["per_code_coverage"]["512100"]["first"]=="2016-11-04"
assert d["official_etf_shares"]["per_code_coverage"]["512100"]["verified_official_archive_floor"]=="2016-11-04"
assert all(len(v)==64 for v in d["source_hashes_sha256"].values())
expected_sources = {
 "sse": "sse-margin-daily.json",
 "official_margin": "official-margin-daily.json",
 "progress": "official-margin-progress.json",
 "eastmoney": "eastmoney-margin-crosscheck.json",
 "proxy": "market-margin-estimated-proxy.json",
 "proxy_qa": "market-margin-estimated-proxy-qa.json",
 "etf": "official-etf-shares-daily.json",
 "etf_qa": "official-etf-shares-qa.json",
 "bulk_alignment": "szse-margin-bulk-alignment-audit.json",
}
for key, filename in expected_sources.items():
    actual = hashlib.sha256((ROOT / "data" / "contrarian" / filename).read_bytes()).hexdigest()
    assert d["source_hashes_sha256"][key] == actual, f"source SHA256 mismatch for {filename}"
print(json.dumps({"status":"PASS","sse_official_rows":d["official_margin"]["sse"]["rows"],
 "official_szse_paired_rows":d["official_margin"]["szse"]["daily_paired_market_rows"],
 "margin_residual_rows":d["margin_residual_estimate"]["rows"],
 "margin_residual_flagged":d["margin_residual_estimate"]["flagged_rows"],
 "etf_official_rows":d["official_etf_shares"]["rows"],"etf_codes":d["official_etf_shares"]["codes"],
 "sha256_sources":len(d["source_hashes_sha256"])},ensure_ascii=False,indent=2))
