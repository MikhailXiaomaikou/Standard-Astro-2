#!/usr/bin/env python3
"""Freeze committed public source contracts without reading runtime secrets."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import subprocess


ROOT = Path(__file__).resolve().parents[1]
CONTRACT_PATHS = (
    "backend/app/api", "backend/app/models", "backend/app/services/ai_tools",
    "backend/app/services/ai_tools_cosmology.py", "backend/app/services/agent_runtime",
    "backend/app/services/research_tasks", "backend/app/services/registered_workflows.py",
    "backend/app/services/workflow_registry_v2.py", "backend/app/services/claim_validator.py",
    "backend/app/services/result_provenance.py", "backend/app/services/server_evidence.py",
    "backend/app/services/evidence_pack_v2.py", "backend/app/services/worker_contract.py",
    "backend/app/services/worker_protocol.py", "backend/app/prompts", "backend/app/config.py",
    "backend/.env.example", "backend/data/registry", "frontend/src/api",
    "frontend/src/pages/Chat/chatMessages.ts", "frontend/src/utils/chatStorage.ts",
    "backend/alembic", "backend/pytest.ini", "backend/requirements.lock",
    "frontend/package.json", "frontend/package-lock.json",
)


def freeze(output: Path, revision: str) -> dict:
    resolved = subprocess.check_output(
        ["git", "rev-parse", "--verify", f"{revision}^{{commit}}"], cwd=ROOT, text=True,
    ).strip()
    output.mkdir(parents=True, exist_ok=True)
    manifest_path = output / "manifest.json"
    if manifest_path.exists():
        raise SystemExit("Snapshot already exists; select a new output directory")
    raw = subprocess.check_output(
        ["git", "ls-tree", "-r", "--name-only", resolved, "--", *CONTRACT_PATHS],
        cwd=ROOT, text=True,
    )
    records = {}
    for relative in raw.splitlines():
        data = subprocess.check_output(["git", "show", f"{resolved}:{relative}"], cwd=ROOT)
        target = output / "contracts" / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        records[relative] = {"sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}
    archive = output / "source.tar"
    subprocess.run(
        ["git", "archive", "--format=tar", "-o", str(archive.resolve()), resolved],
        cwd=ROOT, check=True,
    )
    result = {
        "revision": resolved, "contract_files": records,
        "source_archive_sha256": hashlib.sha256(archive.read_bytes()).hexdigest(),
        "scope": "Committed source only; no environment, credentials or runtime data",
    }
    manifest_path.write_text(json.dumps(result, indent=2) + "\n")
    return {"revision": resolved, "contract_file_count": len(records), "output": str(output)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--revision", default="HEAD")
    arguments = parser.parse_args()
    print(json.dumps(freeze(arguments.output, arguments.revision), indent=2))
