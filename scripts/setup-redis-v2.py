#!/usr/bin/env python3
"""Build the pinned Redis dependency inside this project, without sudo."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile


ROOT = Path(__file__).resolve().parents[1]
VERSION = "8.2.9"
SHA256 = "531b314e5557ad76d941f605b3e3162ac61dc141f37c407e1f91fcfe17ea8c30"
URL = f"https://download.redis.io/releases/redis-{VERSION}.tar.gz"


def reject_shared_file(path: Path) -> None:
    if path.is_symlink() or (path.exists() and path.stat().st_nlink != 1):
        raise RuntimeError(f"Redis installation must not follow shared file links: {path.name}")


def install() -> None:
    vendor, binaries = ROOT / ".local/vendor", ROOT / ".local/bin"
    for target in (vendor, binaries):
        for parent in (target, *target.parents):
            if parent == ROOT:
                break
            if parent.is_symlink():
                raise RuntimeError("Redis installation must not follow shared directory links")
        target.mkdir(parents=True, exist_ok=True)
    receipt = binaries / "redis-installation.json"
    archive = vendor / f"redis-{VERSION}.tar.gz"
    build_log = vendor / "redis-install-build.log"
    destinations = [binaries / name for name in ("redis-server", "redis-cli")]
    # Check every write target before downloading or compiling, including
    # dangling links which Path.exists() deliberately reports as absent.
    for path in (archive, build_log, receipt, *destinations):
        reject_shared_file(path)
    if receipt.exists():
        recorded = json.loads(receipt.read_text())
        if recorded.get("source_sha256") != SHA256:
            raise RuntimeError("A different Redis installation exists; preserve it before replacing")
        for name, digest in recorded["binaries"].items():
            path = binaries / name
            if path.is_symlink() or path.stat().st_nlink != 1 or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
                raise RuntimeError("Installed Redis differs from its receipt; refusing replacement")
        print(f"Project-local Redis {VERSION} is already installed")
        return
    for name in ("redis-server", "redis-cli"):
        if (binaries / name).exists() or (binaries / name).is_symlink():
            raise RuntimeError("Unrecorded Redis binary exists; refusing to overwrite it")
    for executable in ("curl", "make", "cc"):
        if not shutil.which(executable):
            raise RuntimeError(f"Redis source installation requires {executable}")
    if not archive.exists():
        reject_shared_file(archive)
        subprocess.run(["curl", "--fail", "--location", "--max-time", "120", "--output", str(archive), URL], check=True)
    if archive.is_symlink() or hashlib.sha256(archive.read_bytes()).hexdigest() != SHA256:
        raise RuntimeError("Redis source checksum does not match the official pinned archive")
    source = vendor / f"redis-{VERSION}"
    if source.exists():
        # A previous QA build may exist. Reuse only the executables built from
        # this exact verified archive during this installation session.
        source = vendor / f"redis-{VERSION}-install"
    if source.exists():
        raise RuntimeError("An unfinished install tree exists; preserve it before retrying")
    source.mkdir()
    with tarfile.open(archive) as bundle:
        bundle.extractall(source, filter="data")
    unpacked = source / f"redis-{VERSION}"
    build_environment = {key: value for key, value in os.environ.items() if key in {"PATH", "HOME", "USER", "LOGNAME", "LANG", "LC_ALL", "TMPDIR"}}
    reject_shared_file(build_log)
    with build_log.open("w") as log:
        subprocess.run(["make", "-j4"], cwd=unpacked, env=build_environment, stdout=log, stderr=subprocess.STDOUT, check=True)
    digests = {}
    for name in ("redis-server", "redis-cli"):
        destination = binaries / name
        reject_shared_file(destination)
        shutil.copyfile(unpacked / "src" / name, destination)
        destination.chmod(0o755)
        digests[name] = hashlib.sha256(destination.read_bytes()).hexdigest()
    reject_shared_file(receipt)
    receipt.write_text(json.dumps({"version": VERSION, "url": URL, "source_sha256": SHA256,
        "hash_source": "https://github.com/redis/redis-hashes", "binaries": digests}, indent=2) + "\n")
    print(f"Installed Redis {VERSION} only in .local/bin; no system service was started")


if __name__ == "__main__":
    install()
