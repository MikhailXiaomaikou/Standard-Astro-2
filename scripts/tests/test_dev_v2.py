"""Isolation and process-ownership tests for the standalone local launcher."""

from contextlib import contextmanager
import importlib.util
import os
from pathlib import Path
import socket
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch


spec = importlib.util.spec_from_file_location("dev_v2", Path(__file__).resolve().parents[1] / "dev-v2.py")
launcher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(launcher)


class LauncherIsolationTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        root = Path(self.directory.name).resolve()
        runtime = root / ".local" / "runtime"
        patches = {
            "ROOT": root, "RUNTIME": runtime, "STATE": runtime / "processes.json",
            "SCRIPT": root / "scripts" / "dev-v2.py", "PYTHON": root / "backend" / "venv" / "bin" / "python",
            "PATH_ENV": {key: runtime / value.relative_to(launcher.RUNTIME) for key, value in launcher.PATH_ENV.items()},
            "FIXED_ENV": {key: value.replace(str(launcher.ROOT), str(root)) for key, value in launcher.FIXED_ENV.items()},
        }
        self.patcher = patch.multiple(launcher, **patches)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)
        self.identity = patch.object(launcher, "interpreter_identity", return_value=str(launcher.PYTHON))
        self.identity.start()
        self.addCleanup(self.identity.stop)
        self.environment = patch.dict(os.environ, {"PATH": os.environ.get("PATH", "")}, clear=True)
        self.environment.start()
        self.addCleanup(self.environment.stop)
        launcher.initialize_paths()

    def test_secrets_persist_without_inheriting_old_credentials(self):
        with patch.dict(os.environ, {"JWT_SECRET": "old-application-secret", "S3_BUCKET": "old-data", "LIGHTWEIGHT_VERIFICATION_ENABLED": "true"}):
            first = launcher.build_environment(False)
            second = launcher.build_environment(False)
        self.assertNotEqual(first["JWT_SECRET"], "old-application-secret")
        self.assertEqual(first["JWT_SECRET"], second["JWT_SECRET"])
        self.assertNotIn("S3_BUCKET", first)
        self.assertNotIn("LIGHTWEIGHT_VERIFICATION_ENABLED", first)
        self.assertEqual(first["NETRC"], os.devnull)
        self.assertEqual(first["CONNECTOR_CACHE_BACKEND"], "sqlite")
        self.assertEqual((launcher.RUNTIME / "secrets.json").stat().st_mode & 0o777, 0o600)

    def test_shared_database_and_redis_are_rejected(self):
        for key, value in {"DATABASE_URL": "sqlite+aiosqlite:////old/astro.db", "REDIS_URL": "redis://localhost:6379/0", "LOCAL_STORAGE_DIR": "/old/artifacts"}.items():
            with self.subTest(key=key), patch.dict(os.environ, {key: value}):
                with self.assertRaises(launcher.IsolationError):
                    launcher.build_environment(False)

    def test_bot_control_uses_only_the_independent_frontend_origins(self):
        with patch.dict(os.environ, {"LOCAL_CONTROL_ORIGINS": "http://127.0.0.1:5173,https://public.example"}):
            env = launcher.build_environment(False)
        self.assertEqual(
            env.get("LOCAL_CONTROL_ORIGINS"),
            "http://127.0.0.1:5220,http://localhost:5220",
        )
        self.assertEqual(env["LOCAL_CONTROL_ORIGINS"], env["CORS_ORIGINS"])

    def test_local_redis_is_preferred_and_shared_binary_is_rejected(self):
        binary = launcher.ROOT / ".local/bin/redis-server"
        binary.parent.mkdir(parents=True)
        binary.write_text("project executable")
        binary.chmod(0o755)
        with patch.object(launcher.shutil, "which", return_value="/system/redis-server"):
            self.assertEqual(launcher.redis_executable(), str(binary))
        borrowed = launcher.ROOT / "borrowed-redis"
        os.link(binary, borrowed)
        with self.assertRaises(launcher.IsolationError):
            launcher.redis_executable()

    def test_redis_symlink_is_not_followed(self):
        binary = launcher.ROOT / ".local/bin/redis-server"
        binary.parent.mkdir(parents=True)
        binary.symlink_to("/unrelated/redis-server")
        with self.assertRaises(launcher.IsolationError):
            launcher.redis_executable()

    def test_astronomy_xdg_directories_exist_before_scientific_imports(self):
        env = launcher.build_environment(False)
        for key in ("XDG_CACHE_HOME", "XDG_CONFIG_HOME"):
            for package in ("astropy", "astroquery", "lightkurve"):
                directory = Path(env[key]) / package
                self.assertTrue(directory.is_dir())
                self.assertTrue(directory.resolve().is_relative_to(launcher.RUNTIME))
                self.assertFalse(directory.is_symlink())
        dustmaps = Path(env["DUSTMAPS_CONFIG_FNAME"])
        self.assertTrue(dustmaps.parent.is_dir())
        self.assertTrue(dustmaps.resolve().is_relative_to(launcher.RUNTIME))
        self.assertFalse(dustmaps.is_dir())

    def test_database_symlink_is_rejected_before_start(self):
        old_database = launcher.ROOT / "old.db"
        old_database.write_text("original")
        (launcher.RUNTIME / "astro2.db").symlink_to(old_database)
        with self.assertRaises(launcher.IsolationError):
            launcher.initialize_paths()
        self.assertEqual(old_database.read_text(), "original")

    def test_project_settings_allow_flags_but_not_shared_paths(self):
        path = launcher.RUNTIME / "settings.env"
        path.write_text("RESEARCH_TASKS_ENABLED=true\n")
        self.assertEqual(launcher.build_environment(False)["RESEARCH_TASKS_ENABLED"], "true")
        path.write_text("DATABASE_URL=sqlite+aiosqlite:////old/astro.db\n")
        with self.assertRaises(launcher.IsolationError):
            launcher.build_environment(False)

    def test_cli_commands_are_resolved_without_inheriting_command_overrides(self):
        with (
            patch.dict(os.environ, {"OPENAI_CLI_COMMAND": "/old/project/codex", "CLAUDE_CLI_COMMAND": "/old/project/claude"}),
            patch.object(launcher.shutil, "which", side_effect=lambda name, **kwargs: f"/installed/bin/{name}"),
        ):
            env = launcher.build_environment(False)
        self.assertEqual(env.get("OPENAI_CLI_COMMAND"), "/installed/bin/codex")
        self.assertNotIn("CLAUDE_CLI_COMMAND", env)
        self.assertNotIn("OPENAI_CLI_ENABLED", env)
        self.assertNotIn("CLAUDE_CLI_ENABLED", env)

    def test_bundled_codex_is_found_when_finder_path_has_no_codex(self):
        bundled = launcher.ROOT / "Applications/ChatGPT.app/codex"
        bundled.parent.mkdir(parents=True)
        bundled.write_text("#!/bin/sh\nexit 0\n")
        bundled.chmod(0o755)
        with (
            patch.object(launcher.shutil, "which", return_value=None),
            patch.object(launcher, "CODEX_BUNDLED_PATHS", (bundled,), create=True),
        ):
            env = launcher.build_environment(False)
            self.assertEqual(env.get("OPENAI_CLI_COMMAND"), str(bundled))
            bundled.chmod(0o644)
            self.assertNotIn("OPENAI_CLI_COMMAND", launcher.build_environment(False))

    def test_cli_enablement_is_project_local_and_explicit(self):
        (launcher.RUNTIME / "settings.env").write_text("OPENAI_CLI_ENABLED=1\nCLAUDE_CLI_ENABLED=1\n")
        with patch.dict(os.environ, {"OPENAI_API_KEY": "old-key", "ANTHROPIC_API_KEY": "old-key"}):
            env = launcher.build_environment(False)
        self.assertEqual(env["OPENAI_CLI_ENABLED"], "1")
        self.assertNotIn("CLAUDE_CLI_ENABLED", env)
        self.assertNotIn("CLAUDE_CLI_COMMAND", env)
        self.assertNotIn("OPENAI_API_KEY", env)
        self.assertNotIn("ANTHROPIC_API_KEY", env)

    def test_stop_never_signals_an_unowned_live_process(self):
        child = subprocess.Popen(["sleep", "30"])
        self.addCleanup(lambda: (child.terminate(), child.wait()) if child.poll() is None else None)
        state = {"services": {"api": {"pid": child.pid, "token": "a" * 32, "started": launcher.process_info(child.pid, "lstart")}}}
        with patch.object(launcher.os, "kill") as kill:
            launcher.stop(state)
        kill.assert_not_called()
        self.assertIsNone(child.poll())

    def test_pid_reuse_or_token_mismatch_is_not_owned(self):
        record = {"pid": 54321, "token": "a" * 32, "started": "before"}
        expected = " ".join([str(launcher.PYTHON), str(launcher.SCRIPT), "_serve", "api", "a" * 32])
        with patch.object(launcher, "process_info", side_effect=[expected, "after"]):
            self.assertFalse(launcher.owned_process("api", record))
        with patch.object(launcher, "process_info", return_value=expected.replace("a" * 32, "b" * 32)):
            self.assertFalse(launcher.owned_process("api", record))

    def test_port_conflict_does_not_spawn_or_stop_processes(self):
        with patch.object(launcher, "port_free", return_value=False), patch.object(launcher.subprocess, "Popen") as spawn, patch.object(launcher.os, "kill") as kill:
            with self.assertRaises(launcher.IsolationError):
                launcher.start()
        spawn.assert_not_called()
        kill.assert_not_called()

    @contextmanager
    def simulated_start(self, *, redis=True):
        launcher.PYTHON.parent.mkdir(parents=True)
        launcher.PYTHON.touch()
        vite = launcher.ROOT / "frontend/node_modules/vite/bin/vite.js"
        vite.parent.mkdir(parents=True)
        vite.touch()
        with (
            patch.object(launcher, "port_free", return_value=True),
            patch.object(launcher, "redis_executable", return_value="/bin/redis-server" if redis else None),
            patch.object(launcher.shutil, "which", return_value="/bin/node"),
            patch.object(launcher.subprocess, "Popen", side_effect=[SimpleNamespace(pid=n) for n in range(100, 105)]),
            patch.object(launcher, "process_info", return_value="started"),
            patch.object(launcher, "owned_process", return_value=True),
            patch.object(launcher, "urlopen") as probe,
            patch.object(launcher.time, "sleep"),
            patch.object(launcher, "stop") as stop,
        ):
            yield probe, stop

    def test_celery_waits_for_api_and_frontend_before_reading_sqlite(self):
        with self.simulated_start() as (probe, stop):
            # First the API is still initializing, then Vite isn't ready.
            def responses():
                for code in (503, 200, 200, 503, 200, 200):
                    self.assertEqual(list(launcher.read_state()["services"]), ["redis", "api", "frontend"])
                    yield SimpleNamespace(status=code)

            probe.return_value.__enter__.side_effect = responses()
            launcher.start()
            self.assertEqual(probe.call_count, 6)
            self.assertEqual(list(launcher.read_state()["services"]), ["redis", "api", "frontend", "worker", "beat"])
            stop.assert_not_called()

    def test_readiness_timeout_cleans_up_only_started_services(self):
        with self.simulated_start() as (probe, stop), patch.object(launcher.time, "monotonic", side_effect=[0, 1, 56]):
            probe.side_effect = launcher.URLError("not ready")
            with self.assertRaisesRegex(launcher.IsolationError, "readiness timed out"):
                launcher.start()
            stop.assert_called_once()
            self.assertEqual(list(stop.call_args.args[0]["services"]), ["redis", "api", "frontend"])

    def test_lost_worker_ownership_fails_start_and_rolls_back(self):
        with self.simulated_start() as (probe, stop), patch.object(
            launcher, "owned_process", side_effect=lambda name, record: name != "worker"
        ):
            probe.return_value.__enter__.return_value.status = 200
            with self.assertRaisesRegex(launcher.IsolationError, "worker exited"):
                launcher.start()
            stop.assert_called_once_with(launcher.read_state())

    def test_start_without_redis_only_runs_web_services(self):
        with self.simulated_start(redis=False) as (probe, stop):
            probe.return_value.__enter__.return_value.status = 200
            launcher.start()
            self.assertEqual(list(launcher.read_state()["services"]), ["api", "frontend"])
            self.assertFalse(launcher.read_state()["background_jobs"])
            stop.assert_not_called()

    def test_recently_closed_service_port_is_reusable(self):
        with socket.socket() as server:
            server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            server.bind(("127.0.0.1", 0))
            server.listen()
            port = server.getsockname()[1]
            self.assertFalse(launcher.port_free(port))
            with socket.create_connection(("127.0.0.1", port)) as client:
                accepted, _ = server.accept()
                accepted.close()
                self.assertEqual(client.recv(1), b"")
        self.assertTrue(launcher.port_free(port))

    def test_stop_waits_for_port_release_after_supervisor_exits(self):
        state = {"services": {"api": {"pid": 54321, "token": "a" * 32, "started": "before"}}}
        with (
            patch.object(launcher, "owned_process", side_effect=[True, False, False, False]),
            patch.object(launcher, "port_free", side_effect=[False, True, True]) as probe,
            patch.object(launcher.os, "kill") as kill,
            patch.object(launcher.time, "sleep") as sleep,
        ):
            launcher.stop(state)
        kill.assert_called_once_with(54321, launcher.signal.SIGTERM)
        sleep.assert_called_once()
        self.assertEqual(probe.call_count, 3)

if __name__ == "__main__":
    unittest.main()
