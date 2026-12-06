"""Fail-closed provenance checks before any frozen code or weights are loaded."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path, PurePosixPath

BUNDLE_DIR = Path(__file__).resolve().parents[3] / "data" / "newton_sfr"
BUNDLE_MANIFEST_SHA256 = "60209b0c35d160eb606099c740471aa02ac05b38138a47c4aeac1a2236d25e71"
STUDY_ID = "sdss_newton_sfr_20261004"


# File-manager bookkeeping that appears when a user merely opens the folder.
_OS_METADATA_NAMES = frozenset({".DS_Store", "Thumbs.db", "desktop.ini"})
_APPLEDOUBLE_MAGIC = b"\x00\x05\x16\x07"


class ReplayVerificationError(ValueError):
    """The supplied artifacts or recomputation do not match frozen evidence."""


def _is_os_metadata(path: Path) -> bool:
    """Recognise OS junk narrowly, so unexpected real files are still rejected.

    The replay opens manifest-listed paths only; a file skipped here is never
    read as an input or executed.
    """
    if path.is_symlink():
        return False
    if path.name in _OS_METADATA_NAMES:
        return True
    # macOS AppleDouble companion ("._name") of an entry that exists beside it.
    if path.name.startswith("._") and len(path.name) > 2 and (path.parent / path.name[2:]).exists():
        with path.open("rb") as handle:
            return handle.read(4) == _APPLEDOUBLE_MAGIC
    return False


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_json(path: Path):
    def reject_constant(value):
        raise ReplayVerificationError(f"Nonfinite JSON value in {path.name}: {value}")

    return json.loads(path.read_text(encoding="utf-8"), parse_constant=reject_constant)


def require(condition, message: str):
    if not condition:
        raise ReplayVerificationError(message)


def verify_bundle(bundle_dir: Path = BUNDLE_DIR) -> dict:
    """Verify the pinned inventory and original manifests, without importing ML.

    The optional directory supports trusted local verification/tests only. It is
    deliberately absent from the tool schema and command-line interface.
    """
    root = Path(bundle_dir).resolve(strict=True)
    manifest_path = root / "manifest.json"
    require(not manifest_path.is_symlink(), "Bundle manifest must not be a symlink")
    require(digest(manifest_path) == BUNDLE_MANIFEST_SHA256, "Bundle manifest hash mismatch")
    manifest = read_json(manifest_path)
    require(manifest["study_id"] == STUDY_ID, "Unexpected study identity")
    hashes = manifest["sha256"]
    for relative, expected in hashes.items():
        pure = PurePosixPath(relative)
        require(not pure.is_absolute() and ".." not in pure.parts, "Unsafe bundle path")
        path = root.joinpath(*pure.parts)
        require(path.resolve() == path and path.is_file(), f"Missing or linked bundle file: {relative}")
        require(digest(path) == expected, f"Frozen artifact hash mismatch: {relative}")
    inventory, ignored = set(), []
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        relative = str(path.relative_to(root))
        if relative not in hashes and relative != "manifest.json" and _is_os_metadata(path):
            ignored.append(relative)
        else:
            inventory.add(relative)
    require(inventory == set(hashes) | {"manifest.json"}, "Unexpected files in frozen bundle")

    coupling = root / "coupling"
    frozen = read_json(coupling / "models/FROZEN.json")
    original_refs = {
        **frozen["source_sha256"], **frozen["inputs_sha256"], **frozen["model_sha256"],
    }
    checked = 0
    for relative, expected in original_refs.items():
        key = f"coupling/{relative}"
        require(hashes.get(key) == expected, f"Original frozen manifest mismatch: {relative}")
        checked += 1
    require(
        hashes["coupling/docs/PROTOCOL_FROZEN.json"] == frozen["protocol_freeze_sha256"],
        "Original protocol manifest mismatch",
    )
    protocol = read_json(coupling / "docs/PROTOCOL_FROZEN.json")
    for relative, expected in protocol["sha256"].items():
        if f"coupling/{relative}" in hashes:
            require(hashes[f"coupling/{relative}"] == expected, f"Frozen protocol artifact mismatch: {relative}")
    metrics = read_json(coupling / "results/model_metrics.json")
    evaluation = read_json(coupling / "results/coupling_evaluation.json")
    require(hashes["coupling/models/FROZEN.json"] == metrics["freeze_sha256"], "Metrics freeze identity mismatch")
    require(
        hashes["coupling/results/test_predictions.csv"] == metrics["predictions_sha256"]
        == evaluation["predictions_sha256"], "Saved predictions identity mismatch",
    )
    physics = read_json(root / "physicsnet/experiments/compact/frozen_manifest.json")
    for relative in ("compact_model.py", "experiments/compact/compact.pt"):
        require(hashes[f"physicsnet/{relative}"] == physics["sha256"][relative], "Original compact model identity mismatch")
    return {
        "bundle_manifest_sha256": BUNDLE_MANIFEST_SHA256,
        "verified_bundle_files": len(hashes),
        "verified_original_frozen_references": checked,
        "all_frozen_hashes_match": True,
        "ignored_os_metadata_files": sorted(ignored),
        "original_model_manifest_sha256": hashes["coupling/models/FROZEN.json"],
        "original_physics_weights_sha256": hashes["physicsnet/experiments/compact/compact.pt"],
    }
