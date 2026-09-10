"""Offline Redis installer regressions; no network, compiler, or service calls."""

import hashlib
import importlib.util
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch


spec = importlib.util.spec_from_file_location("setup_redis_v2", Path(__file__).resolve().parents[1] / "setup-redis-v2.py")
setup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(setup)
ARCHIVE_BYTES = b"verified offline archive fixture"


class RedisInstallerIsolationTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name).resolve()
        self.root = self.directory / "project"
        self.vendor = self.root / ".local/vendor"
        self.binaries = self.root / ".local/bin"
        self.vendor.mkdir(parents=True)
        self.binaries.mkdir()
        patches = patch.multiple(setup, ROOT=self.root, SHA256=hashlib.sha256(ARCHIVE_BYTES).hexdigest())
        patches.start()
        self.addCleanup(patches.stop)
        available = patch.object(setup.shutil, "which", return_value="/offline/tool")
        available.start()
        self.addCleanup(available.stop)
        runner = patch.object(setup.subprocess, "run", side_effect=self.run_tool)
        self.tool_run = runner.start()
        self.addCleanup(runner.stop)
        archive = patch.object(setup.tarfile, "open")
        archive.start().return_value.__enter__.return_value.extractall.side_effect = self.extract_fixture
        self.addCleanup(archive.stop)

    def extract_fixture(self, destination, *, filter):
        self.assertEqual(filter, "data")
        source = destination / f"redis-{setup.VERSION}" / "src"
        source.mkdir(parents=True)
        for name in ("redis-server", "redis-cli"):
            (source / name).write_bytes(f"offline {name}".encode())

    def run_tool(self, arguments, **kwargs):
        if arguments[0] == "curl":
            Path(arguments[arguments.index("--output") + 1]).write_bytes(ARCHIVE_BYTES)
        elif arguments[0] == "make":
            kwargs["stdout"].write("offline compilation output")
        else:
            self.fail(f"Unexpected executable: {arguments[0]}")
        return SimpleNamespace(returncode=0)

    def assert_link_rejected(self, name, link_type):
        paths = {
            "archive": self.vendor / f"redis-{setup.VERSION}.tar.gz",
            "log": self.vendor / "redis-install-build.log",
            "server": self.binaries / "redis-server",
            "cli": self.binaries / "redis-cli",
            "receipt": self.binaries / "redis-installation.json",
        }
        target = self.directory / "unrelated-file"
        original = ARCHIVE_BYTES if name == "archive" else b"preserve unrelated content"
        if link_type != "dangling":
            target.write_bytes(original)
        if link_type == "hardlink":
            os.link(target, paths[name])
        else:
            paths[name].symlink_to(target)
        error = None
        try:
            setup.install()
        except Exception as exc:
            error = exc
        if link_type == "dangling":
            self.assertFalse(target.exists(), f"Installer created an external {name} target")
        else:
            self.assertEqual(target.read_bytes(), original, f"Installer changed external {name} content")
        self.assertIsInstance(error, RuntimeError)
        self.tool_run.assert_not_called()

    def assert_all_links_rejected(self, link_type):
        for name in ("archive", "log", "server", "cli", "receipt"):
            with self.subTest(path=name):
                directory = self.directory / name
                root = directory / "project"
                vendor, binaries = root / ".local/vendor", root / ".local/bin"
                vendor.mkdir(parents=True)
                binaries.mkdir()
                self.tool_run.reset_mock()
                with patch.multiple(self, directory=directory, root=root, vendor=vendor, binaries=binaries), patch.object(setup, "ROOT", root):
                    self.assert_link_rejected(name, link_type)

    def test_existing_file_symlinks_are_rejected_before_any_install_write(self):
        self.assert_all_links_rejected("symlink")

    def test_dangling_file_symlinks_are_rejected_before_any_install_write(self):
        self.assert_all_links_rejected("dangling")

    def test_file_hardlinks_are_rejected_before_any_install_write(self):
        self.assert_all_links_rejected("hardlink")

    def test_normal_install_and_recorded_install_are_idempotent(self):
        setup.install()
        files = [*self.binaries.iterdir(), self.vendor / "redis-install-build.log"]
        before = {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in files}
        receipt = json.loads((self.binaries / "redis-installation.json").read_text())
        self.assertEqual(set(receipt["binaries"]), {"redis-server", "redis-cli"})
        self.assertEqual(receipt["source_sha256"], setup.SHA256)
        self.tool_run.reset_mock()
        setup.install()
        self.tool_run.assert_not_called()
        self.assertEqual({path: (path.read_bytes(), path.stat().st_mtime_ns) for path in files}, before)


if __name__ == "__main__":
    unittest.main()
