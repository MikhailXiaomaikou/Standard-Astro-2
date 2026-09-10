"""Offline safety checks for the independent installer; no package installation."""

import importlib.util
import os
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch


spec = importlib.util.spec_from_file_location("setup_v2", Path(__file__).resolve().parents[1] / "setup-v2.py")
setup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(setup)


class SetupIsolationTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.patch = patch.multiple(setup, ROOT=self.root, VENV=self.root / "backend/venv",
                                    PYTHON=self.root / "backend/venv/bin/python", CACHE=self.root / ".local/setup")
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def test_explicit_false_and_other_settings_are_unchanged(self):
        settings = self.root / "settings.env"
        original = b'# My settings\nRESEARCH_TASKS_ENABLED="false" # deliberate\nEXTERNAL_COBAYA_ENABLED=false\n'
        settings.write_bytes(original)
        secrets = self.root / "secrets.json"
        secrets.write_text("private-existing-key")
        self.assertFalse(setup.enable_tasks_unless_configured(settings))
        self.assertEqual(settings.read_bytes(), original)
        self.assertEqual(secrets.read_text(), "private-existing-key")

    def test_enable_is_append_only_and_idempotent(self):
        settings = self.root / "settings.env"
        settings.write_text("EXTERNAL_COBAYA_ENABLED=false")
        self.assertTrue(setup.enable_tasks_unless_configured(settings))
        enabled = settings.read_bytes()
        self.assertTrue(enabled.startswith(b"EXTERNAL_COBAYA_ENABLED=false\n"))
        self.assertEqual(enabled.count(b"RESEARCH_TASKS_ENABLED="), 1)
        self.assertFalse(setup.enable_tasks_unless_configured(settings))
        self.assertEqual(settings.read_bytes(), enabled)

    def test_linked_settings_are_not_modified(self):
        previous = self.root / "old-settings"
        previous.write_text("original")
        settings = self.root / "settings.env"
        settings.symlink_to(previous)
        with self.assertRaises(setup.SetupError):
            setup.enable_tasks_unless_configured(settings)
        self.assertEqual(previous.read_text(), "original")

    def test_installer_does_not_inherit_credentials_or_package_destinations(self):
        old = {"PATH": "/usr/bin", "HOME": str(self.root), "JWT_SECRET": "secret", "DATABASE_URL": "old-db",
               "PYTHONPATH": "old-path", "VIRTUAL_ENV": "old-venv", "PIP_TARGET": "old-packages",
               "NPM_CONFIG_PREFIX": "old-node", "UV_PROJECT_ENVIRONMENT": "old-uv", "NODE_OPTIONS": "--require old-script"}
        with patch.dict(os.environ, old, clear=True):
            env = setup.installer_environment()
        for key in set(old) - {"PATH", "HOME"}:
            self.assertNotIn(key, env)
        self.assertEqual(env["PIP_CONFIG_FILE"], os.devnull)
        self.assertEqual(env["NPM_CONFIG_USERCONFIG"], os.devnull)
        self.assertEqual(env["NPM_CONFIG_GLOBALCONFIG"], str(setup.CACHE / "empty-global.npmrc"))
        self.assertEqual(env["UV_LINK_MODE"], "copy")
        self.assertTrue(Path(env["UV_CACHE_DIR"]).is_relative_to(self.root))

    def test_shared_dependency_directory_is_rejected(self):
        external = self.root / "old-env"
        external.mkdir()
        (self.root / "backend").mkdir()
        setup.VENV.symlink_to(external, target_is_directory=True)
        with self.assertRaises(setup.SetupError):
            setup.project_path("backend/venv")

    def test_nested_site_packages_link_is_rejected_but_interpreter_link_is_allowed(self):
        (setup.VENV / "bin").mkdir(parents=True)
        setup.PYTHON.symlink_to("/usr/bin/python3")
        setup.check_mutable_tree(setup.VENV, interpreter_links=True)
        package_parent = setup.VENV / "lib/python3.11"
        package_parent.mkdir(parents=True)
        previous = self.root / "old-packages"
        previous.mkdir()
        (package_parent / "site-packages").symlink_to(previous, target_is_directory=True)
        with self.assertRaises(setup.SetupError):
            setup.check_mutable_tree(setup.VENV, interpreter_links=True)

    def test_shared_cache_file_is_rejected(self):
        setup.CACHE.mkdir(parents=True)
        previous = self.root / "previous-wheel"
        previous.write_text("old-package")
        os.link(previous, setup.CACHE / "shared-wheel")
        with self.assertRaises(setup.SetupError):
            setup.check_mutable_tree(setup.CACHE)
        self.assertEqual(previous.read_text(), "old-package")

    def test_check_mode_performs_no_installation_or_setting_write(self):
        with patch.object(setup, "check_node", return_value="npm"), \
                patch.object(setup, "check_venv", return_value=False), \
                patch.object(setup.shutil, "which", return_value="uv"), \
                patch.object(setup, "load_launcher", return_value=SimpleNamespace(local_settings=lambda: {})), \
                patch.object(setup, "run") as run, \
                patch.object(setup.sys, "argv", ["setup-v2.py", "--check"]):
            self.assertEqual(setup.main(), 0)
        run.assert_not_called()
        self.assertEqual(list(self.root.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
