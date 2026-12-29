"""Offline safety checks for the independent installer; no package installation."""

import importlib.util
import json
import os
from pathlib import Path
from types import SimpleNamespace
import subprocess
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
                                    PYTHON=self.root / "backend/venv/bin/python", CACHE=self.root / ".local/setup",
                                    NEWTON_VENV=self.root / "backend/newton-venv",
                                    NEWTON_PYTHON=self.root / "backend/newton-venv/bin/python")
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

    def test_installer_preserves_plain_download_proxies(self):
        proxies = {"HTTP_PROXY": "http://proxy.example:8080", "HTTPS_PROXY": "https://[::1]:8443/",
                   "NO_PROXY": "localhost,127.0.0.1,::1,10.0.0.0/8,.example"}
        proxies.update({key.lower(): value for key, value in proxies.items()})
        with patch.dict(os.environ, proxies, clear=True):
            env = setup.installer_environment()
        for key, value in proxies.items():
            self.assertEqual(env[key], value)

    def test_installer_never_passes_proxy_credentials_or_registry_overrides(self):
        unsafe = {"HTTP_PROXY": "http://user:password@proxy.example",
                  "https_proxy": "https://proxy.example/?token=value",
                  "no_proxy": "http://user@proxy.example", "NPM_CONFIG_REGISTRY": "https://other.example",
                  "UV_INDEX_URL": "https://other.example", "PIP_INDEX_URL": "https://other.example"}
        with patch.dict(os.environ, unsafe, clear=True):
            self.assertTrue(set(unsafe).isdisjoint(setup.installer_environment()))

    def test_node_version_boundaries_match_installer_guidance(self):
        with patch.object(setup.shutil, "which", side_effect=lambda name: name), patch.object(setup, "run") as run:
            for version in ("v20.19.0", "v22.12.0", "v24.0.0"):
                with self.subTest(version=version):
                    run.return_value = version
                    self.assertEqual(setup.check_node(), "npm")
            for version in ("v20.18.0", "v21.0.0", "v22.11.0", "v23.0.0"):
                with self.subTest(version=version), self.assertRaisesRegex(setup.SetupError, r"20\.19.*22\.12.*24"):
                    run.return_value = version
                    setup.check_node()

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

    def test_npm_hardlinks_are_accepted_only_when_all_names_are_local(self):
        modules = self.root / "frontend/node_modules"
        native = modules / "@esbuild/linux-x64/bin/esbuild"
        executable = modules / "esbuild/bin/esbuild"
        for binary in (native, executable):
            binary.parent.mkdir(parents=True)
        native.write_bytes(b"binary")
        os.link(native, executable)
        setup.check_mutable_tree(modules)
        self.assertTrue(native.samefile(executable))
        os.link(native, self.root / "frontend/outside")
        with self.assertRaisesRegex(setup.SetupError, "共享文件"):
            setup.check_mutable_tree(modules)

    def test_npm_symlink_cannot_mask_an_external_hardlink(self):
        modules = self.root / "frontend/node_modules"
        modules.mkdir(parents=True)
        binary = modules / "binary"
        binary.touch()
        os.link(binary, self.root / "outside")
        (modules / "alias").symlink_to(binary)
        with self.assertRaisesRegex(setup.SetupError, "共享文件"):
            setup.check_mutable_tree(modules)

    def test_even_internal_hardlinks_are_rejected_in_cache_and_venvs(self):
        for directory in (setup.CACHE, setup.VENV, setup.NEWTON_VENV):
            with self.subTest(directory=directory):
                directory.mkdir(parents=True)
                (directory / "first").touch()
                os.link(directory / "first", directory / "second")
                with self.assertRaisesRegex(setup.SetupError, "共享文件"):
                    setup.check_mutable_tree(directory)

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

    def test_default_install_prepares_scientific_runtime(self):
        runtime = self.root / ".local/runtime"
        launcher = SimpleNamespace(
            RUNTIME=runtime, local_settings=lambda: {},
            initialize_paths=lambda: runtime.mkdir(parents=True),
            read_state=lambda: {"services": {}}, owned_process=lambda *_: False,
        )
        with patch.object(setup, "check_node", return_value="npm"), \
                patch.object(setup, "check_venv", return_value=True), \
                patch.object(setup.shutil, "which", return_value="uv"), \
                patch.object(setup, "load_launcher", return_value=launcher), \
                patch.object(setup, "run"), \
                patch.object(setup, "prepare_newton_environment") as prepare, \
                patch.object(setup.sys, "argv", ["setup-v2.py"]):
            self.assertEqual(setup.main(), 0)
        prepare.assert_called_once_with("uv", None)

    def test_existing_complete_newton_environment_is_reused(self):
        with patch.object(setup, "check_newton_venv", return_value=True), \
                patch.object(setup, "newton_dependencies_ready", return_value=True), \
                patch.object(setup, "run") as run:
            setup.prepare_newton_environment("uv", None)
        run.assert_not_called()

    def test_missing_newton_packages_are_installed_only_in_science_environment(self):
        with patch.object(setup, "check_newton_venv", return_value=True), \
                patch.object(setup, "newton_dependencies_ready", side_effect=[False, True]), \
                patch.object(setup, "run") as run:
            setup.prepare_newton_environment("uv", None)
        commands = [call.args[0] for call in run.call_args_list]
        self.assertTrue(any(str(setup.NEWTON_PYTHON) in command for command in commands))
        self.assertFalse(any(str(setup.PYTHON) in command for command in commands))
        self.assertTrue(any(str(self.root / "backend/requirements-newton-sfr.txt") in command for command in commands))
        self.assertTrue(any(command[command.index("--torch-backend") + 1] == "cpu"
                            for command in commands if "--torch-backend" in command))

    def test_fresh_science_environment_is_created_with_python_312(self):
        with patch.object(setup, "check_newton_venv", side_effect=[False, True]), \
                patch.object(setup, "newton_dependencies_ready", return_value=True), \
                patch.object(setup, "run") as run:
            setup.prepare_newton_environment("uv", None)
        commands = [call.args[0] for call in run.call_args_list]
        self.assertEqual(commands[0], ["uv", "--no-config", "venv", "--no-project",
                                      "--python", "3.12", str(setup.NEWTON_VENV)])
        self.assertFalse(any(str(setup.PYTHON) in command for command in commands))

    def test_linux_pip_fallback_uses_cpu_source_and_isolated_configuration(self):
        (self.root / "backend").mkdir()
        (self.root / "backend/requirements-newton-sfr.txt").write_text("torch==2.14.1\n")
        with patch.object(setup, "check_newton_venv", return_value=True), \
                patch.object(setup, "newton_dependencies_ready", side_effect=[False, True]), \
                patch.object(setup.sys, "platform", "linux"), \
                patch.object(setup, "run") as run:
            setup.prepare_newton_environment(None, None)
        commands = [call.args[0] for call in run.call_args_list]
        self.assertTrue(any("Configuration(isolated=True)" in " ".join(command) for command in commands))
        cpu_install = next(command for command in commands if "--index-url" in command)
        self.assertEqual(cpu_install[cpu_install.index("--index-url") + 1],
                         "https://download.pytorch.org/whl/cpu")
        self.assertIn("torch==2.14.1", cpu_install)
        self.assertTrue(all(command[0] == str(setup.NEWTON_PYTHON) for command in commands))

    def test_science_environment_rejects_shared_system_packages(self):
        setup.NEWTON_PYTHON.parent.mkdir(parents=True)
        setup.NEWTON_PYTHON.touch()
        (setup.NEWTON_VENV / "pyvenv.cfg").write_text("include-system-site-packages = true\n")
        info = {"version": [3, 12], "prefix": str(setup.NEWTON_VENV), "base_prefix": "/base"}
        with patch.object(setup, "python_info", return_value=info):
            with self.assertRaisesRegex(setup.SetupError, "共享系统包"):
                setup.check_newton_venv()

    def test_science_environment_rejects_another_projects_prefix(self):
        setup.NEWTON_PYTHON.parent.mkdir(parents=True)
        setup.NEWTON_PYTHON.touch()
        info = {"version": [3, 12], "prefix": "/another-project/venv", "base_prefix": "/base"}
        with patch.object(setup, "python_info", return_value=info):
            with self.assertRaisesRegex(setup.SetupError, "不会覆盖"):
                setup.check_newton_venv()

    def test_science_dependency_probe_rejects_wrong_versions_and_import_failure(self):
        (self.root / "backend").mkdir()
        versions = {"numpy": "2.5.3", "pandas": "3.0.6", "torch": "2.14.1",
                    "astropy": "8.0.1", "pyarrow": "25.0.1"}
        (self.root / "backend/requirements-newton-sfr.txt").write_text(
            "\n".join(f"{name}=={version}" for name, version in versions.items()))
        with patch.object(setup, "run", return_value=json.dumps(versions)):
            self.assertTrue(setup.newton_dependencies_ready())
        with patch.object(setup, "run", return_value=json.dumps({**versions, "torch": "0.0.0"})):
            self.assertFalse(setup.newton_dependencies_ready())
        with patch.object(setup, "run", side_effect=subprocess.CalledProcessError(1, ["python"])):
            self.assertFalse(setup.newton_dependencies_ready())

    def test_check_mode_fails_for_an_existing_incomplete_science_environment(self):
        with patch.object(setup, "check_node", return_value="npm"), \
                patch.object(setup, "check_venv", return_value=True), \
                patch.object(setup, "check_newton_venv", return_value=True), \
                patch.object(setup, "newton_dependencies_ready", return_value=False), \
                patch.object(setup.shutil, "which", return_value="uv"), \
                patch.object(setup, "load_launcher", return_value=SimpleNamespace(local_settings=lambda: {})), \
                patch.object(setup, "run") as run, \
                patch.object(setup.sys, "argv", ["setup-v2.py", "--check"]):
            self.assertEqual(setup.main(), 1)
        run.assert_not_called()
        self.assertEqual(list(self.root.iterdir()), [])

    def test_installation_does_not_succeed_with_missing_scientific_imports(self):
        with patch.object(setup, "check_newton_venv", return_value=True), \
                patch.object(setup, "newton_dependencies_ready", return_value=False), \
                patch.object(setup, "run"):
            with self.assertRaises(setup.SetupError):
                setup.prepare_newton_environment("uv", None)


if __name__ == "__main__":
    unittest.main()
