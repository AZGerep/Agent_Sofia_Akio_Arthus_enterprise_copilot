"""Build a clean release ZIP for Sofia.

Usage:
    python scripts/build_release_artifact.py --output /mnt/data/Agent_Sofia_release.zip
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

EXCLUDED_DIRS = {
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".git",
    ".venv",
    "venv",
    "sofia_audit",
}
EXCLUDED_SUFFIXES = {".pyc", ".pyo", ".log", ".coverage"}
EXCLUDED_NAMES = {"coverage.xml", ".coverage", ".env", ".env.local"}
INCLUDED_ROOTS = {"src", "tests", "scripts", "docs", "database", "infra"}
INCLUDED_FILES = {
    "README.md",
    "requirements.txt",
    "pytest.ini",
    ".coveragerc",
    ".env.example",
    "Dockerfile",
    "docker-compose.yml",
    "azure-pipelines.yml",
}


def should_include(path: Path, root: Path) -> bool:
    rel = path.relative_to(root)
    parts = set(rel.parts)
    if parts.intersection(EXCLUDED_DIRS):
        return False
    if path.name in EXCLUDED_NAMES:
        return False
    if any(str(path).endswith(suffix) for suffix in EXCLUDED_SUFFIXES):
        return False
    if path.is_dir():
        return False
    return rel.parts[0] in INCLUDED_ROOTS or str(rel) in INCLUDED_FILES


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def build(output: Path, root: Path) -> dict[str, object]:
    output.parent.mkdir(parents=True, exist_ok=True)
    entries: list[dict[str, str]] = []
    files = sorted(path for path in root.rglob("*") if path.is_file() and should_include(path, root))
    manifest = {
        "name": "Agent Sofia",
        "release_profile": "prod_core_no_real_connectors",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "excluded": sorted(list(EXCLUDED_DIRS | EXCLUDED_NAMES | EXCLUDED_SUFFIXES)),
        "file_count": 0,
        "files": [],
    }
    with ZipFile(output, "w", ZIP_DEFLATED) as zf:
        for path in files:
            rel = path.relative_to(root).as_posix()
            data = path.read_bytes()
            digest = sha256_bytes(data)
            zf.writestr(rel, data)
            entries.append({"path": rel, "sha256": digest})
        manifest["file_count"] = len(entries)
        manifest["files"] = entries
        manifest_bytes = json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True).encode("utf-8")
        zf.writestr("RELEASE_MANIFEST.json", manifest_bytes)
        sums = "\n".join(f"{item['sha256']}  {item['path']}" for item in entries) + "\n"
        zf.writestr("SHA256SUMS.txt", sums.encode("utf-8"))
    return {"output": str(output), "file_count": len(entries), "sha256": sha256_bytes(output.read_bytes())}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True)
    parser.add_argument("--root", default=str(Path(__file__).resolve().parents[1]))
    args = parser.parse_args()
    print(json.dumps(build(Path(args.output), Path(args.root).resolve()), indent=2))


if __name__ == "__main__":
    main()
