#!/usr/bin/env python3
"""Acceptance checks for the external China/HK membership archive audit."""
import json,re
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
a=json.loads((ROOT/"data/index-pit/normalized/china-hk-membership-candidate-audit.json").read_text(encoding="utf-8"))
assert a["status"]=="REFERENCE_ONLY_UNDERLYING_DATA_RIGHTS_UNVERIFIED"
assert re.fullmatch(r"[0-9a-f]{40}",a["source_commit"])
assert a["repository_license"]["spdx_id"]=="Apache-2.0"
assert a["underlying_index_data_rights"]=="UNVERIFIED_PENDING_PROVIDER_CONFIRMATION"
assert a["redistribution"].startswith("BLOCKED")
assert a["backtest_use"].startswith("REFERENCE_ONLY")
assert set(a["indexes"])=={"csi300","csi500","csi1000","hsi"}
assert all(v["found_months"]>0 for v in a["indexes"].values())
assert len(a["snapshot_audits"]) == sum(v["found_months"] for v in a["indexes"].values())
for code, summary in a["indexes"].items():
    audited = [x for x in a["snapshot_audits"] if x["index_code"] == code and x["status"] == "AUDITED"]
    assert len(audited) == summary["found_months"]
    assert all(re.fullmatch(r"[0-9a-f]{64}", x["sha256"]) for x in audited)
assert "generated_at" in a and "source_pushed_at" in a
assert a["weights"]["available"] is False and a["weights"]["rows"]==0
assert a["indexes"]["csi500"]["snapshots_with_invalid_symbols"]>0
assert a["indexes"]["csi500"]["max_members_per_snapshot"]>500
assert any(x["provider"].startswith("CIIS") for x in a["official_acquisition_routes"])
assert any(x["provider"]=="Hang Seng Indexes" for x in a["official_acquisition_routes"])
assert any(x["provider"]=="CIIS Historical Data" for x in a["official_acquisition_routes"])
assert any(x["provider"]=="Hang Seng Indexes public resources" for x in a["official_acquisition_routes"])
assert all("sha256" in x for x in a["snapshot_audits"] if x["status"]=="AUDITED")
assert all("Symbol" not in x and "Name" not in x for x in a["snapshot_audits"])
print(json.dumps({"status":"PASS","source_commit":a["source_commit"],
 "coverage":{k:f'{v["found_months"]}/{v["expected_months"]}' for k,v in a["indexes"].items()},
 "weights":"MISSING","redistribution":"BLOCKED_PENDING_RIGHTS"},ensure_ascii=False,indent=2))
