#!/usr/bin/env python3
"""Deployment gate: reject stale or changed code/data relative to the tested release manifest."""
import json,hashlib,sys,subprocess
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
M=ROOT/"data/system-release-manifest.json"
def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def main():
 if not M.exists(): raise SystemExit("BLOCKED: system release manifest is missing")
 m=json.loads(M.read_text(encoding="utf-8"))
 if m.get("deploy_eligible") is not True or m.get("e2e_checks_failed",1)!=0:
  raise SystemExit("BLOCKED: E2E report did not pass technical gates")
 branch=subprocess.check_output(["git","branch","--show-current"],cwd=ROOT,text=True).strip()
 if branch and branch != "main":
  raise SystemExit(f"BLOCKED: deployment must validate main, not {branch}")
 try:
  subprocess.check_call(["git","merge-base","--is-ancestor",m["tested_commit_sha"],"HEAD"],cwd=ROOT,
                        stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
 except subprocess.CalledProcessError:
  raise SystemExit("BLOCKED: tested commit is not an ancestor of deployment HEAD")
 mismatches=[]
 for group in ("output_sha256","code_sha256"):
  for rel,expected in (m.get(group) or {}).items():
   p=ROOT/rel
   if not p.is_file() or sha(p)!=expected: mismatches.append(rel)
 if mismatches:
  raise SystemExit("BLOCKED: main no longer matches tested release: "+", ".join(mismatches))
 # The acceptance job may add only artifacts already covered by output_sha256,
 # plus the release manifest itself. Any code or unrelated data commit after
 # the tested SHA blocks publication, even when individual listed hashes still match.
 changed=subprocess.check_output(["git","diff","--name-only",m["tested_commit_sha"],"HEAD"],cwd=ROOT,text=True).splitlines()
 allowed=set(m.get("output_sha256",{})) | {"data/system-release-manifest.json"}
 unexpected=sorted(set(changed)-allowed)
 if unexpected:
  raise SystemExit("BLOCKED: files changed outside the tested release output allowlist: "+", ".join(unexpected))
 report=json.loads((ROOT/"data/system-e2e-acceptance-report.json").read_text(encoding="utf-8"))
 if report.get("checks_failed")!=0 or report.get("tested_commit_sha")!=m.get("tested_commit_sha") or report.get("overall_status") not in {"PASS","PARTIAL"}:
  raise SystemExit("BLOCKED: release manifest and E2E report commit/status mismatch")
 print(json.dumps({"status":"PASS_DEPLOYMENT_GATE","tested_commit_sha":m["tested_commit_sha"],"e2e_status":m["e2e_overall_status"],"known_blockers":len(m.get("known_blockers",[]))},ensure_ascii=False))
if __name__=="__main__": main()
