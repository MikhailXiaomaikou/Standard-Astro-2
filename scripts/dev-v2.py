#!/usr/bin/env python3
"""Start, inspect, or stop only this checkout's isolated local application.

Usage: python3 scripts/dev-v2.py {start,status,stop}
Optional project-only flags: .local/runtime/settings.env (KEY=value).
Application secrets and process records stay private under .local/runtime.
"""

from __future__ import annotations

import argparse
import base64
import fcntl
from functools import lru_cache
import json
import os
from pathlib import Path
import re
import secrets
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import time
from urllib.error import URLError
from urllib.request import urlopen


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "dev-v2.py"
RUNTIME = ROOT / ".local" / "runtime"
STATE = RUNTIME / "processes.json"
PYTHON = ROOT / "backend" / "venv" / "bin" / "python"
PORTS = {"api": 8020, "frontend": 5220, "redis": 6392}
SYSTEM_ENV = {
    "PATH", "HOME", "USER", "LOGNAME", "SHELL", "LANG", "LC_ALL", "LC_CTYPE",
    "TERM", "SYSTEMROOT", "COMSPEC", "SSL_CERT_FILE", "SSL_CERT_DIR",
    "REQUESTS_CA_BUNDLE", "NODE_EXTRA_CA_CERTS",
}
PATH_ENV = {
    "LOCAL_STORAGE_DIR": RUNTIME / "artifacts",
    "GATE_EVENTS_JSONL_PATH": RUNTIME / "gate_events.jsonl",
    "XDG_CACHE_HOME": RUNTIME / "cache",
    "XDG_CONFIG_HOME": RUNTIME / "config",
    "MPLCONFIGDIR": RUNTIME / "config" / "matplotlib",
    "DUSTMAPS_CONFIG_FNAME": RUNTIME / "config" / "dustmaps.json",
    "TMPDIR": RUNTIME / "tmp",
    "ASTRO_WORKER_HOME": RUNTIME / "worker",
    "ASTRO_WORKER_CACHE_DIR": RUNTIME / "science-worker",
    "SCIENCE_WORKER_CACHE_DIR": RUNTIME / "science-worker",
}
FIXED_ENV = {
    "ENV": "dev",
    "DATABASE_URL": f"sqlite+aiosqlite:///{RUNTIME / 'astro2.db'}",
    "REDIS_URL": "redis://127.0.0.1:6392/0",
    "STORAGE_BACKEND": "local",
    "CORS_ORIGINS": "http://127.0.0.1:5220,http://localhost:5220",
    "LOCAL_CONTROL_ORIGINS": "http://127.0.0.1:5220,http://localhost:5220",
    "PUBLIC_APP_URL": "http://127.0.0.1:5220",
    "VITE_API_URL": "http://127.0.0.1:8020",
    "ASTRO_SETTINGS_FILE": str(RUNTIME / "settings.env"),
    "STANDARD_ASTRO_RELEASE": "2.1.1-local",
    "COBAYA_PACKAGES_PATH": str(ROOT / "backend" / "data" / "cobaya_packages"),
    "PYTHONUNBUFFERED": "1",
    "NETRC": os.devnull,
}
SECRET_KEYS = {
    "JWT_SECRET", "FERNET_KEY", "ADMIN_SECRET", "DELETION_TOMBSTONE_KEY",
    "EVIDENCE_SIGNING_KEY",
}
CODEX_BUNDLED_PATHS = (
    Path("/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex"),
)


class IsolationError(RuntimeError):
    pass


def inside_runtime(path: Path) -> Path:
    resolved = path.resolve()
    expected = ROOT / ".local" / "runtime"
    if not resolved.is_relative_to(expected):
        raise IsolationError(f"Runtime path escapes this project: {path.name}")
    return resolved


def initialize_paths() -> None:
    # Check the ancestors too: never follow .local/runtime to the old project.
    inside_runtime(RUNTIME)
    RUNTIME.mkdir(parents=True, exist_ok=True, mode=0o700)
    RUNTIME.chmod(0o700)
    for path in RUNTIME.rglob("*"):
        if path.is_symlink() or (path.is_file() and path.stat().st_nlink > 1):
            raise IsolationError(f"Runtime contains a shared link: {path.name}")
    for path in [*PATH_ENV.values(), RUNTIME / "logs", RUNTIME / "redis"]:
        inside_runtime(path)
        if path.suffix in {".json", ".jsonl"}:
            continue
        path.mkdir(parents=True, exist_ok=True, mode=0o700)
    # Astropy prefers an existing ~/.astropy unless the actual XDG package
    # directory already exists. Create it before importing scientific packages.
    for base in (PATH_ENV["XDG_CACHE_HOME"], PATH_ENV["XDG_CONFIG_HOME"]):
        for package in ("astropy", "astroquery", "lightkurve"):
            inside_runtime(base / package).mkdir(parents=True, exist_ok=True, mode=0o700)
    for path in (STATE, RUNTIME / "secrets.json", RUNTIME / "settings.env", RUNTIME / "launcher.lock"):
        inside_runtime(path)


def write_json(path: Path, value: dict) -> None:
    inside_runtime(path)
    temporary = path.with_name(path.name + ".tmp")
    inside_runtime(temporary)
    with os.fdopen(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as handle:
        json.dump(value, handle, indent=2)
        handle.flush()
        os.fsync(handle.fileno())
    temporary.chmod(0o600)
    temporary.replace(path)


def read_state() -> dict:
    inside_runtime(STATE)
    if not STATE.exists():
        return {"services": {}}
    state = json.loads(STATE.read_text())
    if not isinstance(state.get("services"), dict):
        raise IsolationError("Invalid process record; no processes will be signalled")
    return state


def local_settings() -> dict[str, str]:
    path = inside_runtime(RUNTIME / "settings.env")
    result = {}
    if not path.exists():
        return result
    for number, line in enumerate(path.read_text().splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        key, separator, raw = line.partition("=")
        key = key.strip()
        # This file deliberately accepts feature switches, not deployment keys.
        if not separator or not re.fullmatch(r"[A-Z][A-Z0-9_]*_ENABLED", key):
            raise IsolationError(f"settings.env line {number}: only explicit *_ENABLED flags are supported")
        values = shlex.split(raw, comments=True)
        value = values[0].lower() if len(values) == 1 else ""
        if value not in {"0", "1", "true", "false", "yes", "no", "on", "off"}:
            raise IsolationError(f"settings.env line {number}: expected a boolean")
        result[key] = value
    return result


def build_environment(redis_available: bool) -> dict[str, str]:
    # Do not inherit application credentials, endpoints, scientific flags or
    # another checkout's .env. Reject dangerous path overrides explicitly.
    for key, target in PATH_ENV.items():
        if key in os.environ and key not in {"TMPDIR", "XDG_CACHE_HOME", "XDG_CONFIG_HOME", "MPLCONFIGDIR"}:
            if Path(os.environ[key]).resolve() != target.resolve():
                raise IsolationError(f"Inherited {key} is not this project's runtime path")
    for key in ("DATABASE_URL", "REDIS_URL", "STORAGE_BACKEND", "ASTRO_SETTINGS_FILE", "COBAYA_PACKAGES_PATH"):
        if os.environ.get(key) and os.environ[key] != FIXED_ENV[key]:
            raise IsolationError(f"Inherited {key} conflicts with the independent runtime")
    env = {key: value for key, value in os.environ.items() if key in SYSTEM_ENV}
    env.update(FIXED_ENV)
    env.update({key: str(inside_runtime(value)) for key, value in PATH_ENV.items()})
    env.update(local_settings())
    # Finder launches may not include the desktop app's bundled Codex on PATH.
    # Resolve installed executables here; never inherit another project's CLI
    # command override. The explicit project-local enablement flags still apply.
    env.pop("CLAUDE_CLI_ENABLED", None)
    executable = shutil.which("codex", path=env.get("PATH", os.defpath))
    if not executable:
        executable = next((str(path) for path in CODEX_BUNDLED_PATHS if path.is_file() and os.access(path, os.X_OK)), None)
    if executable:
        env["OPENAI_CLI_COMMAND"] = executable
    env["CONNECTOR_CACHE_BACKEND"] = "redis" if redis_available else "sqlite"
    secret_path = inside_runtime(RUNTIME / "secrets.json")
    if secret_path.exists():
        stored = json.loads(secret_path.read_text())
        if set(stored) != SECRET_KEYS or not all(isinstance(v, str) and len(v) >= 32 for v in stored.values()):
            raise IsolationError("Invalid private runtime secrets; refusing to replace them")
        secret_path.chmod(0o600)
    else:
        stored = {key: secrets.token_hex(32) for key in SECRET_KEYS}
        stored["FERNET_KEY"] = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()
        write_json(secret_path, stored)
    env.update(stored)
    env["DELETION_TOMBSTONE_KEY_ID"] = "astro2-local-deletion-v1"
    env["EVIDENCE_SIGNING_KEY_ID"] = "astro2-local-evidence-v1"
    return env


def process_info(pid: int, field: str) -> str:
    result = subprocess.run(
        ["ps", "-ww", "-p", str(pid), "-o", field + "="], capture_output=True, text=True,
    )
    return result.stdout.strip() if result.returncode == 0 else ""


@lru_cache(maxsize=1)
def interpreter_identity() -> str:
    # macOS framework Python replaces argv[0] with Python.app's executable.
    # Ask the project's interpreter itself, never infer identity from a PID file.
    code = "import os,subprocess; print(subprocess.check_output(['ps','-p',str(os.getpid()),'-o','comm='],text=True).strip())"
    return subprocess.check_output([str(PYTHON), "-c", code], text=True).strip()


def owned_process(service: str, record: dict) -> bool:
    pid, token = record.get("pid"), record.get("token", "")
    if not isinstance(pid, int) or pid <= 1 or not re.fullmatch(r"[a-f0-9]{32}", token):
        return False
    suffix = " ".join([str(SCRIPT), "_serve", service, token])
    executables = {str(PYTHON), str(PYTHON.resolve()), interpreter_identity()}
    return (
        process_info(pid, "command") in {f"{executable} {suffix}" for executable in executables}
        and bool(record.get("started"))
        and process_info(pid, "lstart") == record["started"]
    )


def port_free(port: int) -> bool:
    with socket.socket() as sock:
        # Match the services' bind semantics: closed connections in TIME_WAIT
        # must not be mistaken for a live listener during an immediate restart.
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def commands(redis_executable: str | None) -> dict[str, tuple[list[str], Path]]:
    node = shutil.which("node")
    vite = ROOT / "frontend" / "node_modules" / "vite" / "bin" / "vite.js"
    if not PYTHON.is_file() or not node or not vite.is_file():
        raise IsolationError("Install this project's backend/venv and frontend/node_modules first")
    result = {
        "api": ([str(PYTHON), "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8020"], ROOT / "backend"),
        "frontend": ([node, str(vite), "--host", "127.0.0.1", "--port", "5220", "--strictPort"], ROOT / "frontend"),
    }
    if redis_executable:
        result = {
            "redis": ([redis_executable, "--bind", "127.0.0.1", "--port", "6392", "--dir", str(RUNTIME / "redis"), "--appendonly", "yes", "--appendfsync", "everysec", "--maxmemory-policy", "noeviction"], RUNTIME),
            **result,
            "worker": ([str(PYTHON), "-m", "celery", "-A", "celery_worker", "worker", "--loglevel=INFO", "--concurrency=1", "--pool=solo", "-Q", "control,maintenance,verification,science.short,science.heavy"], ROOT / "backend"),
            "beat": ([str(PYTHON), "-m", "celery", "-A", "celery_worker", "beat", "--loglevel=INFO", "--schedule", str(RUNTIME / "celerybeat-schedule"), "--pidfile", str(RUNTIME / "celerybeat.pid")], ROOT / "backend"),
        }
    return result


def redis_executable() -> str | None:
    """Prefer this checkout's optional local installation over system Redis."""
    candidate = ROOT / ".local/bin/redis-server"
    if candidate.exists() or candidate.is_symlink():
        if candidate.is_symlink() or not candidate.resolve().is_relative_to(ROOT) or candidate.stat().st_nlink != 1:
            raise IsolationError("Project Redis executable is shared; refusing to run it")
        if not os.access(candidate, os.X_OK):
            raise IsolationError("Project Redis executable is not executable")
        return str(candidate)
    return shutil.which("redis-server")


def serve(service: str, token: str) -> int:
    stopping = False

    def request_stop(_signum, _frame):
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)
    # A launcher crash before publishing ownership must not orphan a service.
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and not stopping:
        record = read_state().get("services", {}).get(service, {})
        if record.get("pid") == os.getpid() and record.get("token") == token:
            break
        time.sleep(0.05)
    else:
        return 2
    redis_path = redis_executable()
    command, cwd = commands(redis_path)[service]
    env = build_environment(bool(redis_path))
    env["APP_ROLE"] = {"worker": "control_worker", "beat": "beat"}.get(service, "api")
    child = subprocess.Popen(command, cwd=cwd, env=env)
    try:
        while child.poll() is None and not stopping:
            time.sleep(0.2)
    finally:
        if child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=12)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
    return child.returncode or 0


def stop(state: dict) -> None:
    signalled = {}
    for service, record in reversed(list(state["services"].items())):
        if owned_process(service, record):
            os.kill(record["pid"], signal.SIGTERM)
            signalled[service] = record
        elif process_info(record.get("pid", 0), "command"):
            print(f"{service}: ownership mismatch; left untouched")
    deadline = time.monotonic() + 18
    while time.monotonic() < deadline:
        supervisors_running = any(owned_process(name, value) for name, value in signalled.items())
        ports_occupied = any(name in PORTS and not port_free(PORTS[name]) for name in signalled)
        if not supervisors_running and not ports_occupied:
            break
        time.sleep(0.2)
    remaining = {name: value for name, value in state["services"].items() if owned_process(name, value)}
    write_json(STATE, {"services": remaining})
    if remaining:
        raise IsolationError("Owned processes are still stopping; process records were retained")
    occupied = [name for name in signalled if name in PORTS and not port_free(PORTS[name])]
    if occupied:
        raise IsolationError(f"Service ports are still occupied: {', '.join(occupied)}; no additional process was signalled")
    print("Standard Astro 2.1 stopped; unrelated processes were not signalled")


def _launch_service(service: str, state: dict, env: dict[str, str]) -> None:
    token = secrets.token_hex(16)
    command = [str(PYTHON), str(SCRIPT), "_serve", service, token]
    log_path = inside_runtime(RUNTIME / "logs" / f"{service}.log")
    with log_path.open("a") as log:
        child = subprocess.Popen(command, cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
    state["services"][service] = {"pid": child.pid, "token": token, "started": process_info(child.pid, "lstart")}
    write_json(STATE, state)


def _check_supervisors(state: dict) -> None:
    for service, record in state["services"].items():
        if not owned_process(service, record):
            raise IsolationError(f"{service} exited; inspect .local/runtime/logs/{service}.log")


def start() -> None:
    state = read_state()
    if any(owned_process(name, value) for name, value in state["services"].items()):
        raise IsolationError("This runtime already has running services; use status or stop first")
    for port in PORTS.values():
        if not port_free(port):
            raise IsolationError(f"Port {port} is occupied; no existing process was stopped")
    redis_path = redis_executable()
    services = commands(redis_path)
    env = build_environment(bool(redis_path))
    state = {"services": {}, "background_jobs": bool(redis_path)}
    # FastAPI's lifespan initializes the local SQLite schema. Celery reconciles
    # research_jobs at startup, so wait for the API before starting either job service.
    background = ("worker", "beat")
    try:
        for service in services:
            if service not in background:
                _launch_service(service, state, env)
        deadline = time.monotonic() + 55
        while time.monotonic() < deadline:
            _check_supervisors(state)
            ready = set()
            for service, endpoint in {"api": "/health", "frontend": "/"}.items():
                try:
                    with urlopen(f"http://127.0.0.1:{PORTS[service]}{endpoint}", timeout=1) as response:
                        if response.status == 200:
                            ready.add(service)
                except (URLError, OSError):
                    pass
            if ready == {"api", "frontend"}:
                break
            time.sleep(0.25)
        else:
            raise IsolationError("Startup readiness timed out; inspect .local/runtime/logs")
        for service in background:
            if service in services:
                _launch_service(service, state, env)
        _check_supervisors(state)
    except BaseException:
        stop(state)
        raise
    print("Standard Astro 2.1: http://127.0.0.1:5220 (API: http://127.0.0.1:8020)")
    if not redis_path:
        print("Research tasks use the isolated database coordinator. Redis is not installed, so Celery background jobs are unavailable.")
    else:
        print("Dedicated Redis, Celery worker and scheduler started; scientific capabilities retain their configured gates")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["start", "status", "stop", "_serve"])
    parser.add_argument("service", nargs="?")
    parser.add_argument("token", nargs="?")
    args = parser.parse_args()
    try:
        initialize_paths()
        if args.action == "_serve":
            return serve(args.service, args.token)
        with (RUNTIME / "launcher.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if args.action == "start":
                start()
            elif args.action == "stop":
                stop(read_state())
            else:
                state = read_state()
                result = {name: ("running" if owned_process(name, record) else "stopped or ownership changed") for name, record in state["services"].items()}
                print(json.dumps({"services": result, "frontend": "http://127.0.0.1:5220", "background_jobs_configured": state.get("background_jobs", False)}, indent=2))
        return 0
    except (IsolationError, ValueError, OSError) as exc:
        print(f"Cannot proceed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
