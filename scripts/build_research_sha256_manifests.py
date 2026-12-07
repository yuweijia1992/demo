#!/usr/bin/env python3
"""Build current SHA256 manifests for valuation and PIT research artifacts."""
from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()

def build(folder: Path, output: Path, label: str):
    files = sorted(
        p for p in folder.rglob("*")
        if p.is_file() and p.resolve() != output.resolve()
        and not p.name.startswith("SHA256SUMS")
        and ".git" not in p.parts
    )
    lines = [
        f"{label} SHA256 manifest",
        f"Generated: {datetime.now(timezone.utc).isoformat(timespec='seconds')}",
        "Hashes below cover exact bytes stored in this repository (compressed files are hashed in compressed form).",
        "",
    ]
    for path in files:
        lines.append(f"{sha256(path)}  {path.relative_to(ROOT).as_posix()}")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("\n".join(lines) + "\n", encoding="utf-8")

def main():
    build(ROOT / "data/index-valuation", ROOT / "data/index-valuation/SHA256SUMS-current.txt", "Global Index Valuation")
    build(ROOT / "data/index-pit", ROOT / "data/index-pit/SHA256SUMS-current.txt", "Point-in-Time Research")

if __name__ == "__main__":
    main()
