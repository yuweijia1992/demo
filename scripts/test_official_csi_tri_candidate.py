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
rights = audit.get("rights_review", {})
assert rights.get("status") == "BLOCKED_PENDING_WRITTEN_CONFIRMATION"
assert rights.get("public_endpoint_access_is_not_a_redistribution_license") is True
assert rights.get("written_confirmation_required") is True
assert audit.get("rights_review_status") == rights.get("status")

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
    assert item.get("monthly_sampling_quality") == "PASS_CONSECUTIVE_MONTH_ENDS", code
    assert item.get("month_end_observations", 0) >= 100, code
    assert item.get("monthly_return_observations") == item.get("month_end_observations") - 1, code
    assert item.get("calendar_months_missing") == [], code
    assert len(item.get("monthly_candidate_sha256", "")) == 64, code
    if code == "H00300":
        overlap = item.get("overlap_reconciliation", {})
        assert overlap.get("status") == "COMPARISON_COMPLETE_REVIEW_REQUIRED", overlap
        assert overlap.get("overlap_observations", 0) >= 200, overlap
        assert len(overlap.get("source_matrix_sha256", "")) == 64, overlap
        source_matrix = ROOT / "data/investment-monthly.csv"
        assert hashlib.sha256(source_matrix.read_bytes()).hexdigest() == overlap["source_matrix_sha256"], overlap
        assert -1.0 <= float(overlap.get("correlation")) <= 1.0, overlap
        for metric in ("mean_absolute_error_pp", "median_absolute_error_pp", "rmse_pp",
                       "p95_absolute_error_pp", "max_absolute_error_pp"):
            assert float(overlap.get(metric)) >= 0.0, (code, metric, overlap)
        assert overlap.get("interpretation", "").lower().find("do not replace") >= 0, overlap
        assert overlap.get("independence_assessment", "").startswith("NOT_PROVEN"), overlap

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

    monthly_rel = item.get("monthly_candidate_file")
    assert monthly_rel and monthly_rel.startswith("data/index-pit/cn/csi-tri-candidate/"), (code, monthly_rel)
    monthly = ROOT / monthly_rel
    assert monthly.is_file(), (code, "month-end candidate file missing on runner")
    monthly_raw = monthly.read_bytes()
    assert hashlib.sha256(monthly_raw).hexdigest() == item["monthly_candidate_sha256"], code
    with monthly.open(encoding="utf-8-sig", newline="") as f:
        monthly_rows = list(csv.DictReader(f))
    assert len(monthly_rows) == item["month_end_observations"], (code, len(monthly_rows), item["month_end_observations"])
    months = [r["month"] for r in monthly_rows]
    assert months == sorted(set(months)), code
    assert monthly_rows[0]["month"] == item["month_end_start"] and monthly_rows[-1]["month"] == item["month_end_end"], code
    for row in monthly_rows:
        assert row["month_end_trade_date"].startswith(row["month"]), (code, row)
        assert float(row["month_end_close"]) > 0, (code, row)
        previous_month = row["previous_month"]
        if previous_month:
            assert row["return_pct"] != "", (code, row)
            expected_return = (float(row["month_end_close"]) / float(row["previous_month_end_close"]) - 1.0) * 100.0
            assert abs(float(row["return_pct"]) - expected_return) < 1e-8, (code, row)
        else:
            assert row["return_pct"] == "", (code, row)
    monthly_tracked = subprocess.run(
        ["git", "ls-files", "--error-unmatch", monthly_rel],
        cwd=ROOT, capture_output=True, text=True
    )
    assert monthly_tracked.returncode != 0, f"Month-end candidate CSV unexpectedly tracked: {monthly_rel}"
    summary[code] = {"status": status, "rows": len(rows), "range": [rows[0]["date"], rows[-1]["date"]],
                     "month_end_observations": len(monthly_rows), "monthly_return_observations": item["monthly_return_observations"],
                     "overlap_reconciliation": item.get("overlap_reconciliation")}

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
    "month_end_candidate_files_tracked": False,
    "rights_review": rights.get("status"),
    "live_matrix_promoted": False,
}, ensure_ascii=False, indent=2))
