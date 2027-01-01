#!/usr/bin/env python3
"""Check current CSI weight audit metadata without depending on network availability."""
import json
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
p = ROOT / "data/index-pit/normalized/current-csi-weights-audit.json"
if not p.exists():
    raise SystemExit("Current CSI weight audit output missing")
d = json.loads(p.read_text(encoding="utf-8"))
assert d.get("provider") == "China Securities Index Company (CSIndex)"
assert d.get("raw_rows_redistributed") is False
assert d.get("historical_weights_available") is False
assert d.get("redistribution_status") == "NOT_REPUBLISHED_LICENSE_OR_TERMS_REVIEW_REQUIRED"
assert set(d.get("indexes_expected", [])) == {"000300", "000905", "000852", "000985"}
for code, x in d.get("indexes", {}).items():
    assert code in d["indexes_expected"]
    assert x["data_tier"] == "official_provider_latest_snapshot"
    assert x["historical_weight_coverage"] is False
    assert x["raw_file_retained"] is False
    assert len(x["sha256"]) == 64
    assert x["rows"] == x["unique_constituents"] + x["duplicate_constituents"]
    assert x["invalid_weight_rows"] == 0
    assert x["weight_sum_abs_error_pp"] <= 0.5
for code, item in d.get("failures", {}).items():
    assert code in d["indexes_expected"]
    assert item.get("url", "").endswith(f"{code}closeweight.xls")
expected_status = (
    "PASS_CURRENT_SNAPSHOT_AUDIT" if len(d.get("indexes", {})) == 4
    and not d.get("failures") else
    "PARTIAL_SOURCE_UNAVAILABLE" if not d.get("indexes") else
    "PARTIAL_QUALITY_REVIEW_REQUIRED"
)
assert d["status"] == expected_status
print(json.dumps({"status": "PASS", "source_status": d["status"],
                  "indexes_fetched": len(d.get("indexes", {})),
                  "indexes_failed": len(d.get("failures", {})),
                  "historical_weights_available": False}, ensure_ascii=False, indent=2))
