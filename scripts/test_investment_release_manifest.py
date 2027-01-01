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
print(json.dumps({"status":"PASS_RELEASE_SNAPSHOT","tested_commit_sha":m["tested_commit_sha"],"verified_outputs":len(m["output_sha256"]),"verified_code_files":len(m["code_sha256"])} ,ensure_ascii=False))
