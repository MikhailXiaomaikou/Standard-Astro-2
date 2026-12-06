"""Audit fix N6: OS junk must not fail the bundle check; real stray files must."""

from __future__ import annotations

import shutil

import pytest

from app.services.newton_sfr import BUNDLE_DIR, ReplayVerificationError, verify_bundle

APPLEDOUBLE = b"\x00\x05\x16\x07\x00\x02\x00\x00Mac OS X        "


@pytest.fixture
def bundle(tmp_path):
    copied = tmp_path / "bundle"
    shutil.copytree(BUNDLE_DIR, copied)
    return copied


def test_file_manager_metadata_is_ignored_and_reported(bundle):
    clean = verify_bundle(bundle)
    assert clean["ignored_os_metadata_files"] == []
    (bundle / ".DS_Store").write_bytes(b"\x00\x00\x00\x01Bud1")
    (bundle / "coupling/models/.DS_Store").write_bytes(b"\x00")
    (bundle / "coupling/Thumbs.db").write_bytes(b"\xd0\xcf\x11\xe0")
    (bundle / "physicsnet/desktop.ini").write_text("[.ShellClassInfo]\n")
    (bundle / "coupling/._models").write_bytes(APPLEDOUBLE)
    (bundle / "coupling/models/._FROZEN.json").write_bytes(APPLEDOUBLE)
    verified = verify_bundle(bundle)
    assert verified["ignored_os_metadata_files"] == [
        ".DS_Store", "coupling/._models", "coupling/Thumbs.db", "coupling/models/.DS_Store",
        "coupling/models/._FROZEN.json", "physicsnet/desktop.ini"]
    # Nothing else about the verified inventory changes.
    assert {**verified, "ignored_os_metadata_files": []} == clean
    assert verified["verified_bundle_files"] == 67 and verified["all_frozen_hashes_match"] is True


@pytest.mark.parametrize("relative, content", [
    ("coupling/models/.gitkeep", b""),
    ("coupling/src/injected.py", b"pass\n"),
    ("coupling/src/._injected.py", b"raise SystemExit\n"),       # not AppleDouble, no such sibling
    ("coupling/src/._newton_bridge.py", b"raise SystemExit\n"),  # sibling exists, but not AppleDouble
    ("coupling/src/._orphan", APPLEDOUBLE),                      # AppleDouble without the file it describes
    ("coupling/models/.ds_store", b"\x00"),                      # only exact, well-known names are ignored
    ("coupling/data/notes.txt", b"note\n"),
    ("physicsnet/experiments/compact/compact.pt.bak", b"\x00"),
    ("coupling/src/__pycache__/newton_bridge.cpython-312.pyc", b"\x00"),
])
def test_unexpected_real_files_are_still_rejected(bundle, relative, content):
    path = bundle / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    with pytest.raises(ReplayVerificationError, match="Unexpected files in frozen bundle"):
        verify_bundle(bundle)


def test_symlink_named_like_os_metadata_is_rejected(bundle, tmp_path):
    outside = tmp_path / "outside"
    outside.write_bytes(b"\x00")
    (bundle / "coupling/.DS_Store").symlink_to(outside)
    with pytest.raises(ReplayVerificationError, match="Unexpected files in frozen bundle"):
        verify_bundle(bundle)


def test_tampering_is_detected_even_next_to_ignored_metadata(bundle):
    (bundle / "coupling/data/.DS_Store").write_bytes(b"\x00")
    target = bundle / "coupling/data/training_labels_and_split.csv"
    target.write_bytes(target.read_bytes() + b"\n")
    with pytest.raises(ReplayVerificationError, match="Frozen artifact hash mismatch"):
        verify_bundle(bundle)
