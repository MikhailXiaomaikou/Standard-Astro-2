"""A fixed, local CPU replay; callers cannot provide paths or model weights."""

from __future__ import annotations

import asyncio
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import signal
import sys

from app.config import settings
from app.services.research_tasks.contracts import NewtonSfrInputs

BACKEND = Path(__file__).resolve().parents[3]
RUNNER = BACKEND / "app/services/newton_sfr/runner.py"
STUDY = "sdss_newton_sfr_20261004"
REPLAY_TIMEOUT_SECONDS = 180
MAX_RESULT_BYTES = 4 * 1024 * 1024
_INHERITED_ENVIRONMENT = frozenset({"PATH", "HOME", "LANG", "LANGUAGE", "TMPDIR", "TZ"})

TOOL_SCHEMAS = [{
    "name": "replay_newton_sfr",
    "description": (
        "Replay the fixed SDSS NewtonNet/SFR exploratory experiment locally using "
        "frozen weights. Recompute projected stellar-mass tidal proxies, held-out "
        "predictions and paired grouped uncertainty; compare ordinary, analytic "
        "gravity and learned gravity models. Return a Chinese report and CSV. "
        "No training, uploaded catalogues, causal inference or publication claim."
    ),
    "input_schema": {
        "type": "object", "additionalProperties": False,
        "properties": {"study": {"type": "string", "enum": [STUDY]}},
        "required": ["study"],
    },
}]


def replay_python() -> Path:
    if settings.newton_sfr_python:
        # Do not resolve the venv symlink: Python needs that path to discover
        # the environment's pyvenv.cfg and its installed scientific packages.
        return Path(settings.newton_sfr_python).expanduser().absolute()
    dedicated = BACKEND / "newton-venv/bin/python"
    return dedicated if dedicated.is_file() else Path(sys.executable)


def replay_runtime_manifest() -> dict:
    executable = replay_python()
    environment = executable.parent.parent
    sites = list(environment.glob("lib/python*/site-packages"))
    wanted = {"numpy", "pandas", "torch", "astropy", "pyarrow"}
    versions = {name: "unavailable" for name in wanted}
    for dist in importlib.metadata.distributions(path=[str(path) for path in sites]):
        name = str(dist.metadata.get("Name", "")).lower()
        if name in wanted:
            versions[name] = dist.version
    bundle = BACKEND / "data/newton_sfr/manifest.json"
    return {
        "study": STUDY,
        "python": str(executable),
        "python_sha256": hashlib.sha256(executable.read_bytes()).hexdigest() if executable.is_file() else "unavailable",
        "libraries": versions,
        "bundle_manifest_sha256": hashlib.sha256(bundle.read_bytes()).hexdigest() if bundle.is_file() else "unavailable",
    }


def replay_environment() -> dict[str, str]:
    """Minimal child environment: the scientific runtime never sees service secrets.

    Only process basics are inherited by name; API keys, database URLs and any
    Python path overrides stay in the parent.
    """
    inherited = {key: value for key, value in os.environ.items()
                 if key in _INHERITED_ENVIRONMENT or key.startswith("LC_")}
    # The report is Chinese JSON on stdout; do not let a bare locale pick ASCII.
    inherited.update(PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1", OPENBLAS_NUM_THREADS="1",
                     OMP_NUM_THREADS="1", VECLIB_MAXIMUM_THREADS="1")
    return inherited


def _failure(message: str, error_class: str) -> dict:
    return {"success": False, "error": message, "error_class": error_class,
            "__tool_status__": "FAILED", "publication_ready": False,
            "__do_not_claim__": True}


async def _stop(process) -> None:
    if process.returncode is None:
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        try:
            await asyncio.wait_for(process.wait(), timeout=2)
        except TimeoutError:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            await process.wait()


def _reject_constant(value):
    raise ValueError(f"Non-finite JSON value: {value}")


async def execute_newton_sfr(inputs: dict) -> dict:
    try:
        NewtonSfrInputs.model_validate({key: value for key, value in inputs.items()
                                       if key != "_task_execution_binding"})
    except ValueError:
        return _failure("Choose the registered frozen SDSS NewtonNet/SFR study.", "invalid_replay_inputs")
    executable = replay_python()
    if not executable.is_file():
        return _failure("The local scientific Python runtime is missing. See docs/NEWTON_SFR.md.", "replay_runtime_unavailable")
    environment = replay_environment()
    try:
        process = await asyncio.create_subprocess_exec(
            str(executable), "-B", str(RUNNER), cwd=str(BACKEND), env=environment,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            start_new_session=True,
        )
    except OSError:
        return _failure("The local scientific Python runtime could not start. See docs/NEWTON_SFR.md.", "replay_runtime_unavailable")
    try:
        stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=REPLAY_TIMEOUT_SECONDS)
    except asyncio.CancelledError:
        await _stop(process)
        raise
    except TimeoutError:
        await _stop(process)
        return _failure("Frozen replay exceeded its local CPU time limit; the process was stopped.", "replay_timeout")
    if process.returncode:
        # Keep diagnostics bounded and never pass a partially produced result.
        detail = stderr.decode("utf-8", errors="replace")[-1500:]
        if len(stdout) <= MAX_RESULT_BYTES:
            try:
                failure = json.loads(stdout, parse_constant=_reject_constant)
                if isinstance(failure, dict) and failure.get("success") is False and isinstance(failure.get("error"), str):
                    detail = failure["error"][:1500]
            except (ValueError, TypeError):
                pass
        return _failure("Frozen replay failed its runtime or integrity checks. " + detail, "replay_failed")
    try:
        if len(stdout) > MAX_RESULT_BYTES:
            raise ValueError("Replay output exceeded the bounded result size")
        result = json.loads(stdout, parse_constant=_reject_constant)
        if (not isinstance(result, dict) or result.get("success") is not True
                or result.get("publication_ready") is not False
                or result.get("__do_not_claim__") is not True
                or result.get("__tool_status__") != "EXPLORATORY"
                or not isinstance(result.get("newton_sfr"), dict)
                or result["newton_sfr"].get("study_id") != STUDY
                or not isinstance(result.get("markdown"), str)
                or not isinstance(result.get("predictions_csv"), str)):
            raise ValueError("Invalid scientific replay result contract")
        # Reject non-finite values including overflowed JSON exponents.
        json.dumps(result, allow_nan=False)
    except (ValueError, TypeError):
        return _failure("Frozen replay produced an invalid result; scientific output is withheld.", "invalid_replay_result")
    return result
