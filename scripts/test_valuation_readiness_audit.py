#!/usr/bin/env python3
"""Quality gates for the 49-company valuation readiness audit."""
import json
from pathlib import Path
P=Path("data/valuation-model/valuation-readiness-audit.json")
d=json.loads(P.read_text(encoding="utf-8"))
assert d["company_count"]==49 and len(d["records"])==49
assert d["ready_companies"]+d["blocked_companies"]==49
assert d["status"] in {"PASS_READINESS_AUDIT_PARTIAL_COVERAGE","PASS_ALL_ISSUERS_READY"}
for r in d["records"]:
 assert len(r["gates"])==8
 assert r["passed_gates"]==sum(bool(x) for x in r["gates"].values())
 assert (r["status"]=="READY")==all(r["gates"].values())
 if r["valuation_output_status"]=="blocked_no_verified_per_share_fair_value":
  assert r["status"]=="BLOCKED"
print(json.dumps({"status":"PASS_AUDIT_GATES","companies":49,"ready":d["ready_companies"],"blocked":d["blocked_companies"]},ensure_ascii=False))
