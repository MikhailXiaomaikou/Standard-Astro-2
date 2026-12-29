"""Regression tests for local .env compatibility."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


BACKEND_DIR = Path(__file__).resolve().parent.parent


def _run_in_fresh_interpreter(
    workdir: Path,
    code: str,
    extra_env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    env = {
        "PATH": os.environ.get("PATH", ""),
        "HOME": os.environ.get("HOME", ""),
        "PYTHONPATH": str(BACKEND_DIR),
        "ASTRO_SETTINGS_FILE": str(workdir / ".env"),
    }
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        [sys.executable, "-c", code],
        cwd=workdir,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_no_writable_home_keeps_astropy_paths_link_free(tmp_path: Path) -> None:
    result = _run_in_fresh_interpreter(
        tmp_path,
        """
import os
from pathlib import Path
from app import config

config._LOCAL_RUNTIME_DIR = Path.cwd()
os.environ["HOME"] = str(Path.cwd() / "missing")
config._ensure_writable_home()
from astropy.config.paths import get_cache_dir_path, get_config_dir_path

home = Path.cwd() / "library-home"
assert get_config_dir_path() == home / ".config/astropy"
assert get_cache_dir_path() == home / ".cache/astropy"
assert not any(path.is_symlink() for path in home.rglob("*"))
""",
        extra_env={"HOME": str(tmp_path)},
    )
    assert result.returncode == 0, result.stderr


def test_full_env_example_copy_does_not_crash_settings(tmp_path: Path) -> None:
    """Runtime-only keys in the documented example are accepted."""

    example = (BACKEND_DIR / ".env.example").read_text(encoding="utf-8")
    (tmp_path / ".env").write_text(example, encoding="utf-8")

    result = _run_in_fresh_interpreter(
        tmp_path,
        (
            "import app.config\n"
            "assert app.config.settings.shared_deepseek_api_key_enabled is False\n"
            "print('BOOT_OK')\n"
        ),
    )

    assert result.returncode == 0, result.stderr
    assert "BOOT_OK" in result.stdout
    assert "extra_forbidden" not in result.stderr


def test_real_environment_wins_over_declared_dotenv_field(tmp_path: Path) -> None:
    """Hosted and launch-command variables retain precedence over .env."""

    (tmp_path / ".env").write_text(
        "SHARED_DEEPSEEK_API_KEY_ENABLED=0\n",
        encoding="utf-8",
    )

    result = _run_in_fresh_interpreter(
        tmp_path,
        (
            "import app.config\n"
            "assert app.config.settings.shared_deepseek_api_key_enabled is True\n"
            "print('REAL_ENV_WINS')\n"
        ),
        extra_env={"SHARED_DEEPSEEK_API_KEY_ENABLED": "1"},
    )

    assert result.returncode == 0, result.stderr
    assert "REAL_ENV_WINS" in result.stdout


def test_default_writable_paths_belong_to_the_independent_project(tmp_path: Path) -> None:
    """Defaults must remain isolated even without launcher path overrides."""
    result = _run_in_fresh_interpreter(
        tmp_path,
        "from pathlib import Path\n"
        "import app.config as config\n"
        "runtime = Path(config.__file__).resolve().parents[2] / '.local' / 'runtime'\n"
        "assert config._LOCAL_RUNTIME_DIR == runtime\n"
        "assert config.settings.database_url == f'sqlite+aiosqlite:///{runtime / \"astro2.db\"}'\n"
        "assert Path(config.settings.local_storage_dir) == runtime / 'artifacts'\n"
        "assert Path(config.settings.gate_events_jsonl_path) == runtime / 'gate_events.jsonl'\n"
        "assert Path(config.settings.science_worker_cache_dir) == runtime / 'science-worker'\n"
        "print('INDEPENDENT_DEFAULTS_OK')\n",
    )
    assert result.returncode == 0, result.stderr
    assert "INDEPENDENT_DEFAULTS_OK" in result.stdout
