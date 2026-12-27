#!/usr/bin/env python3
"""Validate official CSI TRI candidate files without promoting them to production data."""
from __future__ import annotations
import csv
import hashlib
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AUDIT = ROOT / "data/index-pit/cn/csi-tri-source-audit.json"
EXPECTED = {"H00300", "H00905", "H00852", "H00985"}
READY_MINIMUMS = {"H00300": 4000, "H00905": 4000, "H00852": 2500, "H00985": 4500}

audit = json.loads(AUDIT.read_text(encoding="utf-8"))
assert set(audit.get("indexes", {})) == EXPECTED, "Unexpected CSI candidate index set"
assert audit.get("coverage_gate") in {
    "PASS_CANDIDATE_SERIES_COLLECTED",
    "INCOMPLETE_OR_IDENTITY_REVIEW",
}, audit.get("coverage_gate")
assert audit.get("publication_gate") == "BLOCKED_RIGHTS_REVIEW", audit.get("publication_gate")
policy = audit.get("public_data_policy", "").lower()
assert "not committed" in policy and ("not published" in policy or "not committed or published" in policy), policy
assert "endpoint" in audit and "csindex" in audit.get("endpoint", "").lower()

summary = {}
for code in sorted(EXPECTED):
    item = audit["indexes"][code]
    status = item.get("status")
    assert status in {"CANDIDATE_READY", "PARTIAL_OR_IDENTITY_REVIEW", "REQUEST_FAILED"}, (code, status)
    if status != "CANDIDATE_READY":
        summary[code] = {"status": status, "rows": item.get("rows", 0)}
        continue

    assert item.get("series_identity_check") == "PASS_TOTAL_RETURN_NAME", code
    assert item.get("rows", 0) >= READY_MINIMUMS[code], (code, item.get("rows"))
    assert item.get("chronological") is True, code
    assert item.get("errors") == [], code
    assert len(item.get("candidate_sha256", "")) == 64, code
    assert item.get("start") and item.get("end"), code
    assert item.get("response_chunks", 0) >= 1, code
    assert all(len(x) == 64 for x in item.get("response_hashes", [])), code

    rel = item.get("candidate_file")
    assert rel and rel.startswith("data/index-pit/cn/csi-tri-candidate/"), (code, rel)
    candidate = ROOT / rel
    assert candidate.is_file(), (code, "candidate file missing on runner")
    raw = candidate.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == item["candidate_sha256"], code
    with candidate.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == item["rows"], (code, len(rows), item["rows"])
    assert rows[0]["date"] == item["start"] and rows[-1]["date"] == item["end"], code
    assert all(set(("date", "index_code", "close", "source_url")).issubset(row) for row in rows), code

    tracked = subprocess.run(
        ["git", "ls-files", "--error-unmatch", rel],
        cwd=ROOT, capture_output=True, text=True
    )
    assert tracked.returncode != 0, f"Candidate CSV unexpectedly tracked: {rel}"
    summary[code] = {"status": status, "rows": len(rows), "range": [rows[0]["date"], rows[-1]["date"]]}

# A candidate collection is never a live matrix replacement. The workflow commits
# the provenance audit only; a separate rights/method review is mandatory.
for code in EXPECTED:
    expected_name = audit["indexes"][code].get("expected_name")
    if expected_name:
        assert "Total Return" in expected_name, (code, expected_name)
print(json.dumps({
    "status": "PASS",
    "coverage_gate": audit["coverage_gate"],
    "publication_gate": audit["publication_gate"],
    "indexes": summary,
    "candidate_files_tracked": False,
    "live_matrix_promoted": False,
}, ensure_ascii=False, indent=2))
