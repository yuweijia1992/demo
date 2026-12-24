#!/usr/bin/env python3
"""Acceptance tests for normalized US index membership and explicit weight gaps."""
import csv,json,subprocess,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
p=subprocess.run([sys.executable,"scripts/normalize_us_index_membership.py"],cwd=ROOT,capture_output=True,text=True)
if p.returncode: raise SystemExit(p.stdout+"\n"+p.stderr)
base=ROOT/"data/index-pit/normalized"
a=json.loads((base/"membership-normalization-audit.json").read_text(encoding="utf-8"))
with (base/"index-membership-us.csv").open(encoding="utf-8",newline="") as f: rows=list(csv.DictReader(f))
with (base/"index-weights-us.csv").open(encoding="utf-8",newline="") as f: weights=list(csv.DictReader(f))
assert len(rows)==a["normalized_membership_rows"]
sp=[r for r in rows if r["index_id"]=="SP500"]
ndx=[r for r in rows if r["index_id"]=="NDX100"]
assert len(sp)==1421 and len(ndx)==11534
assert a["source_datasets"]["nasdaq100"]["snapshot_count"]==112
assert a["source_datasets"]["nasdaq100"]["unique_tickers"]==267
assert all(r["valid_from"] and r["effective_date"]==r["valid_from"] and r["company_name"] for r in sp)
assert all(not r["valid_from"] and not r["valid_to"] and r["effective_date"] for r in ndx)
assert all(r["qa_status"]=="THIRD_PARTY_SOURCE_LICENSED" and r["license"].startswith("MIT") for r in sp)
assert all(r["qa_status"]=="UNVERIFIED_PROVENANCE" and r["license"]=="UNVERIFIED" for r in ndx)
assert len(weights)==0 and a["weights"]["status"]=="MISSING_NO_SOURCE_DATA"
assert a["source_datasets"]["sp500"]["overlap_pairs"]==0
assert a["source_datasets"]["sp500"]["license"].startswith("MIT")
assert a["source_datasets"]["sp500"]["source_url"].startswith("https://github.com/fja05680/sp500/")
assert a["source_datasets"]["sp500"]["unique_tickers"]==1340
assert a["source_datasets"]["sp500"]["open_intervals"]==503
assert all(r["source_provider"]=="FJA05680_GitHub" and r["source_url"] for r in sp)

print(json.dumps({"status":"PASS","sp500_interval_rows":len(sp),"nasdaq100_snapshot_membership_rows":len(ndx),
 "nasdaq100_snapshots":a["source_datasets"]["nasdaq100"]["snapshot_count"],
 "unique_nasdaq100_tickers":a["source_datasets"]["nasdaq100"]["unique_tickers"],
 "weight_rows":len(weights),"provenance":"S&P MIT upstream; Nasdaq snapshot provenance unverified"},ensure_ascii=False,indent=2))
