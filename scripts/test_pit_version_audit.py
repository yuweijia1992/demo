#!/usr/bin/env python3
"""Verify PIT lineage and conservative historical-availability gates."""
import csv,json,hashlib
from pathlib import Path
root=Path(".")
a=json.loads((root/"data/financial-standardized/pit-version-audit.json").read_text(encoding="utf-8"))
p=root/a["ledger_file"]
with p.open(encoding="utf-8-sig",newline="") as f: rows=list(csv.DictReader(f))
assert a["record_count"]==len(rows)>0
assert a["issuer_count"]==49
assert a["backtest_eligible_count"]==0
assert a["ledger_sha256"]==hashlib.sha256(p.read_bytes()).hexdigest()
for r in rows:
 assert r["report_period_end"]
 assert r["captured_at"]
 assert r["source_archive_sha256"]
 assert r["value"]==""
 assert len(r["value_sha256"])==64
 assert r["value_exported"]=="False"
 assert r["source_version_id"]==""
 assert r["revision_id"]==""
 assert r["restatement_vintage_status"]=="not_proven"
 assert r["backtest_eligible"]=="False"
 if r["backtest_eligible"]=="True":
  assert r["verified_first_available_at"] and r["verification_document_url"] and r["verification_page"]
print(json.dumps({"status":"PASS_CONSERVATIVE_PIT_GATES","records":len(rows),"issuers":49,"backtest_eligible":0},ensure_ascii=False))
