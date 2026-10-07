"""Frozen replay tool exposure, process cleanup and durable task boundaries."""

import asyncio
import json
import os
import sys

import pytest
from pydantic import ValidationError

from app.services.ai_tools import TOOLS, execute_tool
from app.services.ai_tools import newton_sfr as replay
from app.services.prompt_loader import build_allowed_tools
from app.services.research_tasks import coordinator as tasks
from app.services.research_tasks.contracts import TaskCreate
from app.models.task_records import ResearchTask
from tests.test_research_tasks import task_store as task_store


def command(**changes):
    payload = {"title": "NewtonNet frozen replay", "goal": "Reproduce the fixed exploratory comparison",
               "workflow": "newton_sfr_replay", "inputs": {"study": replay.STUDY},
               "idempotency_key": "newton-replay-tests"}
    payload.update(changes)
    return TaskCreate(**payload)


def result():
    # Lifecycle fixture only. Scientific values are tested by the real engine.
    return {"success": True, "__tool_status__": "EXPLORATORY", "analysis_status": "exploratory",
            "data_origin": "cached_real", "source_urls": ["https://www.sdss3.org/dr12/"],
            "publication_ready": False, "__do_not_claim__": True,
            "publication_gate_reasons": ["exploratory_internal_grouped_test"],
            "newton_sfr": {"study_id": replay.STUDY}, "markdown": "# 探索性回放", "predictions_csv": "objID\n"}


def test_fixed_study_is_model_visible_and_rejects_unregistered_inputs():
    assert "replay_newton_sfr" in build_allowed_tools("cosmology")
    schema = next(tool for tool in TOOLS if tool["name"] == "replay_newton_sfr")
    assert schema["input_schema"]["additionalProperties"] is False
    assert command().inputs.study == replay.STUDY
    for inputs in ({"study": "other"}, {"study": replay.STUDY, "path": "/tmp/weights.pt"}, {}):
        with pytest.raises(ValidationError):
            command(inputs=inputs)


def process_script(tmp_path, monkeypatch, source):
    script = tmp_path / "runner.py"
    script.write_text(source)
    monkeypatch.setattr(replay, "RUNNER", script)
    monkeypatch.setattr(replay.settings, "newton_sfr_python", sys.executable)


@pytest.mark.asyncio
async def test_dispatch_preserves_exploratory_scope(tmp_path, monkeypatch):
    process_script(tmp_path, monkeypatch, "print(" + repr(json.dumps(result())) + ")")
    output = await execute_tool("replay_newton_sfr", {"study": replay.STUDY})
    assert output["success"] is True
    assert output["publication_ready"] is False and output["__do_not_claim__"] is True
    assert output["data_origin"] == "cached_real" and output["analysis_status"] == "exploratory"
    assert output["publication_gate_reasons"] == ["exploratory_internal_grouped_test"]
    assert output["newton_sfr"]["study_id"] == replay.STUDY


@pytest.mark.asyncio
@pytest.mark.parametrize("bad", ["NaN", "1e999", "invalid", "publication"])
async def test_corrupt_runtime_output_never_becomes_a_result(tmp_path, monkeypatch, bad):
    output = result()
    if bad == "publication":
        output["publication_ready"] = True
    raw = json.dumps(output)
    if bad in {"NaN", "1e999"}:
        raw = raw[:-1] + ', "bad_number": ' + bad + "}"
    elif bad == "invalid":
        raw = "not JSON"
    process_script(tmp_path, monkeypatch, "print(" + repr(raw) + ")")
    actual = await replay.execute_newton_sfr({"study": replay.STUDY})
    assert actual["success"] is False and actual["__tool_status__"] == "FAILED"
    assert "newton_sfr" not in actual


@pytest.mark.asyncio
async def test_runner_integrity_failure_preserves_diagnosis_without_partial_numbers(tmp_path, monkeypatch):
    failure = {"success": False, "error": "Frozen artifact hash mismatch: coupling/models/FROZEN.json",
               "newton_sfr": {"untrusted_partial_number": 99}}
    process_script(tmp_path, monkeypatch, "import sys\nprint(" + repr(json.dumps(failure)) + ")\nsys.exit(1)\n")
    actual = await replay.execute_newton_sfr({"study": replay.STUDY})
    assert actual["__tool_status__"] == "FAILED"
    assert "Frozen artifact hash mismatch" in actual["error"]
    assert "newton_sfr" not in actual


@pytest.mark.asyncio
async def test_timeout_stops_real_child_and_withholds_output(tmp_path, monkeypatch):
    pidfile = tmp_path / "pid"
    process_script(tmp_path, monkeypatch,
                   f"import os, time\nfrom pathlib import Path\nPath({str(pidfile)!r}).write_text(str(os.getpid()))\ntime.sleep(30)\n")
    monkeypatch.setattr(replay, "REPLAY_TIMEOUT_SECONDS", 0.5)
    actual = await replay.execute_newton_sfr({"study": replay.STUDY})
    assert actual["error_class"] == "replay_timeout"
    with pytest.raises(ProcessLookupError):
        os.kill(int(pidfile.read_text()), 0)


@pytest.mark.asyncio
async def test_cancellation_waits_for_real_child_to_stop(tmp_path, monkeypatch):
    pidfile = tmp_path / "pid"
    process_script(tmp_path, monkeypatch,
                   f"import os, time\nfrom pathlib import Path\nPath({str(pidfile)!r}).write_text(str(os.getpid()))\ntime.sleep(30)\n")
    pending = asyncio.create_task(replay.execute_newton_sfr({"study": replay.STUDY}))
    for _ in range(100):
        if pidfile.exists():
            break
        await asyncio.sleep(0.01)
    assert pidfile.exists()
    pending.cancel()
    with pytest.raises(asyncio.CancelledError):
        await pending
    with pytest.raises(ProcessLookupError):
        os.kill(int(pidfile.read_text()), 0)


@pytest.mark.asyncio
async def test_missing_runtime_and_invalid_inputs_are_explicit_failures(tmp_path, monkeypatch):
    monkeypatch.setattr(replay.settings, "newton_sfr_python", str(tmp_path / "missing"))
    missing = await replay.execute_newton_sfr({"study": replay.STUDY})
    assert missing["error_class"] == "replay_runtime_unavailable"
    invalid = await replay.execute_newton_sfr({"study": replay.STUDY, "model": "untrusted"})
    assert invalid["error_class"] == "invalid_replay_inputs"


@pytest.mark.asyncio
async def test_replay_task_releases_only_verified_exploratory_history(task_store):
    factory, owner, other = task_store
    async with factory() as db:
        task = await tasks.create_task(db, owner.id, command())
        task = await tasks.start_task(db, owner.id, task.id, task.version)

    async def executor(claim):
        assert claim["tool_name"] == "replay_newton_sfr"
        assert claim["args"]["study"] == replay.STUDY
        assert claim["args"]["_task_execution_binding"]["step_key"] == "replay_newton_sfr"
        return result()

    assert await tasks.run_pending_once(factory, executor=executor) == 1
    async with factory() as db:
        view = await tasks.serialize_task(db, await db.get(ResearchTask, task.id))
        assert view["status"] == "completed" and view["scientific_status"] == "exploratory"
        assert view["text_release"] == "released" and view["publication_ready"] is False
        historical = await tasks.historical_result(db, owner.id, task.id)
        assert historical["read_only"] is True and historical["new_turn_claim_trust"] is False
        assert historical["result"]["markdown"] == "# 探索性回放"
        with pytest.raises(tasks.TaskError):
            await tasks.historical_result(db, other.id, task.id)


@pytest.mark.asyncio
async def test_failed_replay_never_publishes_task_evidence(task_store):
    factory, owner, _ = task_store
    async with factory() as db:
        task = await tasks.create_task(db, owner.id, command())
        task = await tasks.start_task(db, owner.id, task.id, task.version)

    async def executor(_claim):
        return replay._failure("Frozen input changed", "replay_integrity_failed")

    assert await tasks.run_pending_once(factory, executor=executor) == 1
    async with factory() as db:
        view = await tasks.serialize_task(db, await db.get(ResearchTask, task.id))
        assert view["status"] == "failed" and view["publication_ready"] is False
        assert view["text_release"] != "released"
        with pytest.raises(tasks.TaskError):
            await tasks.historical_result(db, owner.id, task.id)
