#!/usr/bin/env python3
"""Verify the release manifest is internally consistent before deployment."""
import json,hashlib,subprocess
from pathlib import Path
root=Path(".")
m=json.loads((root/"data/system-release-manifest.json").read_text(encoding="utf-8"))
assert len(m["tested_commit_sha"])==40
assert m["e2e_checks_failed"]==0 and m["deploy_eligible"] is True
assert m["e2e_overall_status"] in {"PARTIAL","PASS"}
for group in ("output_sha256","code_sha256"):
 assert m[group]
 for rel,expected in m[group].items():
  p=root/rel
  assert p.is_file(),rel
  actual=hashlib.sha256(p.read_bytes()).hexdigest()
  assert actual==expected,(rel,expected,actual)
assert m["output_sha256"]["data/system-e2e-acceptance-report.json"]
report=json.loads((root/"data/system-e2e-acceptance-report.json").read_text(encoding="utf-8"))
assert report["tested_commit_sha"]==m["tested_commit_sha"]
input_files = m.get("input_files_included", [])
assert len(input_files) == len(set(input_files)), "duplicate entries in input_files_included"
for rel in input_files:
 assert rel in m["output_sha256"], f"producer-declared raw input is not SHA256-bound: {rel}"
 assert (root/rel).is_file(), f"producer-declared raw input is missing: {rel}"
financial_audit=json.loads((root/"data/a-share-valuation-v2/all-a-share-financial-quality-audit.json").read_text(encoding="utf-8"))
for raw in financial_audit.get("raw_files",[]):
 rel=raw["path"]
 assert rel in input_files, f"financial raw input omitted from input_files_included: {rel}"
 assert m["output_sha256"].get(rel) == raw["sha256"], f"financial raw input SHA mismatch: {rel}"
assert "data/investment-monthly-estimated.csv" in m["output_sha256"]
assert "data/asset-returns/investability-readiness-audit.json" in m["output_sha256"]
print(json.dumps({"status":"PASS_RELEASE_SNAPSHOT","tested_commit_sha":m["tested_commit_sha"],"verified_outputs":len(m["output_sha256"]),"verified_code_files":len(m["code_sha256"])} ,ensure_ascii=False))
