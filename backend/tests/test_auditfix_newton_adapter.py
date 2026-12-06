"""Audit fixes N4/N7: replay result contract and child-process environment."""

from __future__ import annotations

import json
import sys

import pytest

from app.services.ai_tools import newton_sfr as replay


def _payload(**changes) -> dict:
    # Lifecycle fixture only. Scientific values are tested by the real engine.
    payload = {"success": True, "__tool_status__": "EXPLORATORY", "analysis_status": "exploratory",
               "data_origin": "cached_real", "publication_ready": False, "__do_not_claim__": True,
               "newton_sfr": {"study_id": replay.STUDY}, "markdown": "# 探索性回放", "predictions_csv": "objID\n"}
    payload.update(changes)
    return payload


def _runner(tmp_path, monkeypatch, source: str) -> None:
    script = tmp_path / "runner.py"
    script.write_text(source, encoding="utf-8")
    monkeypatch.setattr(replay, "RUNNER", script)
    monkeypatch.setattr(replay.settings, "newton_sfr_python", sys.executable)


@pytest.mark.asyncio
@pytest.mark.parametrize("flag", ["missing", False, None, "true", 1])
async def test_success_without_the_do_not_claim_flag_is_withheld(tmp_path, monkeypatch, flag):
    payload = _payload()
    if flag == "missing":
        del payload["__do_not_claim__"]
    else:
        payload["__do_not_claim__"] = flag
    _runner(tmp_path, monkeypatch, "print(" + repr(json.dumps(payload)) + ")")
    actual = await replay.execute_newton_sfr({"study": replay.STUDY})
    assert actual["success"] is False and actual["__tool_status__"] == "FAILED"
    assert actual["error_class"] == "invalid_replay_result"
    assert actual["__do_not_claim__"] is True
    assert "newton_sfr" not in actual and "markdown" not in actual


@pytest.mark.asyncio
async def test_flagged_exploratory_success_is_still_released(tmp_path, monkeypatch):
    _runner(tmp_path, monkeypatch, "print(" + repr(json.dumps(_payload())) + ")")
    actual = await replay.execute_newton_sfr({"study": replay.STUDY})
    assert actual == _payload()


def test_the_real_runner_sets_the_flag_on_success_and_failure():
    # The contract above is only satisfiable if both producers set the flag.
    engine = (replay.BACKEND / "app/services/newton_sfr/engine.py").read_text(encoding="utf-8")
    runner = replay.RUNNER.read_text(encoding="utf-8")
    assert '"publication_ready": False, "__do_not_claim__": True' in engine
    assert '"__do_not_claim__": True' in runner


@pytest.mark.asyncio
async def test_child_process_does_not_inherit_service_secrets(tmp_path, monkeypatch):
    secrets = {"ANTHROPIC_API_KEY": "sk-test-not-real", "DATABASE_URL": "postgresql://user:pw@host/db",
               "EVIDENCE_SIGNING_KEY": "not-a-real-key", "PYTHONPATH": "/untrusted", "PYTHONSTARTUP": "/untrusted.py"}
    for name, value in secrets.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("LC_ALL", "C.UTF-8")
    monkeypatch.setenv("OMP_NUM_THREADS", "8")
    _runner(tmp_path, monkeypatch,
            "import json, os\nprint(json.dumps(dict(" + repr(_payload()) + ", child_environment=dict(os.environ))))\n")
    actual = await replay.execute_newton_sfr({"study": replay.STUDY})
    assert actual["success"] is True
    child = actual["child_environment"]
    for name, value in secrets.items():
        assert name not in child
        assert value not in child.values()
    assert child["LC_ALL"] == "C.UTF-8"
    assert child["PYTHONDONTWRITEBYTECODE"] == "1" and child["PYTHONUTF8"] == "1"
    assert {child[name] for name in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "VECLIB_MAXIMUM_THREADS")} == {"1"}
    allowed = {"PATH", "HOME", "LANG", "LANGUAGE", "TMPDIR", "TZ", "PYTHONDONTWRITEBYTECODE", "PYTHONUTF8",
               "OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"}
    # The interpreter itself may add a few bookkeeping variables on some platforms.
    unexpected = {name for name in child if name not in allowed and not name.startswith(("LC_", "__"))}
    assert unexpected == set()


def test_minimal_environment_is_built_from_an_allowlist(monkeypatch):
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    monkeypatch.setenv("HOME", "/home/replay")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-not-real")
    monkeypatch.setenv("LD_PRELOAD", "/untrusted.so")
    environment = replay.replay_environment()
    assert environment["PATH"] == "/usr/bin:/bin" and environment["HOME"] == "/home/replay"
    assert "OPENAI_API_KEY" not in environment and "LD_PRELOAD" not in environment
