#!/usr/bin/env python3
"""Quality gates for the 49-company valuation readiness audit."""
import json
from pathlib import Path
P=Path("data/valuation-model/valuation-readiness-audit.json")
REGISTER=Path("data/valuation-model/valuation-verification-register-49.json")
d=json.loads(P.read_text(encoding="utf-8"))
r=json.loads(REGISTER.read_text(encoding="utf-8"))
assert d["company_count"]==49 and len(d["records"])==49
assert d["ready_companies"]+d["blocked_companies"]==49
assert d["status"] in {"PASS_READINESS_AUDIT_PARTIAL_COVERAGE","PASS_ALL_ISSUERS_READY"}
manual_codes={x["code"] for x in r["records"] if len((x.get("manualEvidence") or {}).get("verifiedFields") or {})>=10}
financial_gate_codes={x["code"] for x in d["records"] if x["gates"]["financial_statements"]}
assert manual_codes == financial_gate_codes, (manual_codes, financial_gate_codes)
assert manual_codes == {"600887.SH","02313.HK","000333.SZ"}
for r in d["records"]:
 assert len(r["gates"])==8
 assert r["passed_gates"]==sum(bool(x) for x in r["gates"].values())
 assert (r["status"]=="READY")==all(r["gates"].values())
 if r["valuation_output_status"]=="blocked_no_verified_per_share_fair_value":
  assert r["status"]=="BLOCKED"
print(json.dumps({"status":"PASS_AUDIT_GATES","companies":49,"ready":d["ready_companies"],"blocked":d["blocked_companies"],"manual_statement_evidence_companies":sorted(manual_codes)},ensure_ascii=False))
