"""Preserve reply-check order and final-boundary failure contracts."""

from __future__ import annotations

import json

import pytest

from app.api import chat
from app.services import claim_validator
from app.services.agent_runtime import reply_validation
from tests import test_chat_boundary_baseline as baseline


boundary = baseline.boundary

_ERROR_REPLY = (
    "Scientific-conclusion validation failed, so no qualitative scientific "
    "conclusion is cleared for display. Review the current tool evidence and "
    "rerun the validation step."
)
_LOOP_ERROR_REPLY = (
    "The agent loop timed out and scientific-conclusion validation could not "
    "complete. No scientific conclusion is cleared for display; review the "
    "tool cards and rerun."
)
_WORKFLOW_ERROR_REPLY = (
    "The workflow timed out and scientific-conclusion validation could not "
    "complete. No scientific conclusion is cleared for display; review the "
    "tool cards and rerun."
)


@pytest.mark.parametrize("phase,expected", [
    ("rewrite", ["numeric", "zero_data", "citations", "unsupported_narrative"]),
    ("merged", ["zero_data", "unsupported_narrative", "citations", "numeric"]),
])
@pytest.mark.parametrize("fail_second", [False, True])
def test_candidate_checks_preserve_order_and_exception_short_circuit(
    monkeypatch, phase, expected, fail_second,
):
    observed = []
    results = {name: object() for name in expected}
    evidence = [{"tool": "fixture", "result": {"success": True}}]

    def checker(name):
        def check(reply, tool_results):
            assert reply == "Candidate reply"
            assert tool_results is evidence
            observed.append(name)
            if fail_second and len(observed) == 2:
                raise RuntimeError("second check failed")
            return results[name]
        return check

    for name, symbol in {
        "numeric": "validate_claims",
        "zero_data": "zero_data_but_quantitative",
        "citations": "provenance_citation_violations",
        "unsupported_narrative": "unsupported_literature_narrative_violations",
    }.items():
        monkeypatch.setattr(claim_validator, symbol, checker(name))
    if fail_second:
        with pytest.raises(RuntimeError, match="second check failed"):
            reply_validation._check_reply_candidate("Candidate reply", evidence, phase=phase)
        assert observed == expected[:2]
    else:
        outcome = reply_validation._check_reply_candidate("Candidate reply", evidence, phase=phase)
        assert observed == expected
        assert all(getattr(outcome, name) is value for name, value in results.items())


@pytest.mark.parametrize("boundary_name,expected", [
    ("reply", _ERROR_REPLY),
    ("loop_deadline", _LOOP_ERROR_REPLY),
    ("workflow_timeout", _WORKFLOW_ERROR_REPLY),
])
def test_scientific_conclusion_exception_retains_original_error_and_boundary_text(
    monkeypatch, boundary_name, expected,
):
    failure = RuntimeError("validator unavailable")

    def fail(reply, evidence):
        raise failure

    monkeypatch.setattr(claim_validator, "enforce_scientific_conclusion_gate", fail)
    result = reply_validation.check_scientific_conclusion("Candidate", [], boundary=boundary_name)
    assert result.reply == expected
    assert result.violations == []
    assert result.error is failure
    assert result.error.__traceback__ is not None


@pytest.mark.parametrize("reply", [
    "Cosmology studies the expansion of the universe.",
    "These data prove that dark energy evolves with time.",
])
def test_shared_conclusion_check_preserves_validator_reply_and_violations(reply):
    expected_reply, expected_violations = claim_validator.enforce_scientific_conclusion_gate(reply, [])
    result = reply_validation.check_scientific_conclusion(reply, [])
    assert result.reply == expected_reply
    assert result.violations == expected_violations
    assert result.error is None


async def test_single_reply_conclusion_error_preserves_public_summary_and_traceback(
    boundary, monkeypatch, caplog,
):
    def fail(reply, evidence):
        raise RuntimeError("single conclusion failed")

    monkeypatch.setattr(claim_validator, "enforce_scientific_conclusion_gate", fail)
    payload, _ = await boundary.request(
        "Explain cosmology in ordinary language.",
        [baseline._text("Cosmology studies the expansion of the universe.")],
        stream=False,
    )
    assert payload["reply"] == _ERROR_REPLY
    assert payload["validation_summary"] == {
        **baseline._NO_DATA_SUMMARY,
        "blocked": True,
        "response_disposition": "hard_block",
        "earliest_limiting_stage": "scientific_conclusion_scope",
        "interventions": [{
            "gate": "scientific_conclusion_scope",
            "action": "blocked",
            "reason": "validation_error",
        }],
    }
    record = next(record for record in caplog.records if record.message == "Scientific-conclusion final gate failed closed")
    assert record.exc_info is not None
    assert str(record.exc_info[1]) == "single conclusion failed"
    assert len(boundary.calls) == 1


@pytest.mark.parametrize("stream", [False, True], ids=["http", "sse"])
async def test_merged_reply_conclusion_error_retains_merged_state_and_traceback(
    boundary, monkeypatch, caplog, stream,
):
    original = claim_validator.enforce_scientific_conclusion_gate
    checked = []

    def fail_merged(reply, evidence):
        checked.append(reply)
        if "\n\n" in reply:
            raise RuntimeError("merged conclusion failed")
        return original(reply, evidence)

    monkeypatch.setattr(claim_validator, "enforce_scientific_conclusion_gate", fail_merged)
    first = "Catalog selection requires a clearly stated target."
    second = "Literature context requires a traceable source."
    payload, _ = await boundary.request(
        "Explain catalog selection and literature context qualitatively.",
        [baseline._text(first), baseline._text(second)], stream=stream,
    )
    assert checked == [first, second, first + "\n\n" + second]
    assert payload["reply"] == _ERROR_REPLY
    assert payload["validation_summary"] == {
        **baseline._NO_DATA_SUMMARY,
        "citation_gate": "blocked",
        "blocked": True,
        "response_disposition": "hard_block",
        "earliest_limiting_stage": "scientific_conclusion_validation_error",
        "reason": "scientific_conclusion_validation_error",
        "safe_fallback": (
            "Review the merged gate interventions and rerun the failed "
            "validation path before relying on the result."
        ),
        "interventions": [{
            "gate": "scientific_conclusion_scope",
            "action": "blocked",
            "reason": "validation_error",
            "error_class": "RuntimeError",
        }],
    }
    record = next(record for record in caplog.records if record.message == "Merged scientific-conclusion gate failed closed")
    assert record.exc_info is not None
    assert str(record.exc_info[1]) == "merged conclusion failed"
    assert len(boundary.calls) == 2


async def test_loop_deadline_conclusion_error_keeps_early_return_metadata(monkeypatch):
    events = []

    def fail(reply, evidence):
        raise RuntimeError("deadline conclusion failed")

    async def provider_must_not_run(**kwargs):
        raise AssertionError("Expired loop must not call a provider")

    async def collect(event):
        events.append(event)

    monkeypatch.setattr(claim_validator, "enforce_scientific_conclusion_gate", fail)
    monkeypatch.setattr(chat, "_llm_messages_create", provider_must_not_run)
    result = await chat._run_agent_loop(
        system="Test system",
        messages=[{"role": "user", "content": "Explain cosmology."}],
        tools=[], provider_api_keys={}, agent_name="orchestrator",
        python_session_id="conclusion-deadline-test",
        workflow_budget={"agent_loop_seconds": 0.0}, on_event=collect,
    )
    assert result["reply"] == _LOOP_ERROR_REPLY + (
        "\n\n(Agent loop timed out after 0 seconds. "
        "Results above are partial and checkpointed for continuation.)"
    )
    assert result["hit_deadline"] is True
    assert result["hit_iteration_cap"] is False
    assert result["validation_summary"] == {
        "schema_version": 2,
        "numeric_gate": "not_run",
        "citation_gate": "blocked",
        "regen_count": 0,
        "blocked": True,
        "limited": False,
        "response_disposition": "hard_block",
        "task_kind": "general",
        "earliest_limiting_stage": "scientific_conclusion_scope",
        "missing_dependencies": ["loop_deadline"],
        "safe_fallback": "Retry the task so the validation stack can complete.",
        "reason": "scientific_conclusion_validation_error",
        "interventions": [{
            "gate": "scientific_conclusion_scope",
            "action": "blocked",
            "reason": "validation_error",
        }],
    }
    assert [event["type"] for event in events] == ["workflow_budget"]


async def test_sse_timeout_conclusion_error_preserves_persisted_summary_and_wire_shape(
    boundary, app_client, test_user, monkeypatch,
):
    from app.services import server_evidence

    persisted = []

    async def expire_after_tool(**kwargs):
        await kwargs["on_event"]({
            "type": "tool_result",
            "tool": "get_object_info",
            "tool_call_id": "timeout-tool",
            "result": {"success": True, "target": "fixture"},
        })
        raise TimeoutError("workflow expired")

    async def capture_evidence(**kwargs):
        persisted.append(kwargs)

    def fail(reply, evidence):
        assert evidence[0]["tool"] == "get_object_info"
        raise RuntimeError("timeout conclusion failed")

    monkeypatch.setattr(chat, "_run_orchestrated_chat", expire_after_tool)
    monkeypatch.setattr(server_evidence, "append_server_evidence", capture_evidence)
    monkeypatch.setattr(claim_validator, "enforce_scientific_conclusion_gate", fail)
    response = await app_client.post(
        "/api/chat/message/stream",
        headers={"Authorization": f"Bearer {test_user[1]}"},
        json={"messages": [{"role": "user", "content": "Explain cosmology."}]},
    )
    assert response.status_code == 200, response.text
    frames = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
    text_frames = [frame for frame in frames if frame["type"] == "text"]
    assert len(text_frames) == 1
    assert text_frames[0]["content"] == _WORKFLOW_ERROR_REPLY
    assert frames[-1]["type"] == "done"
    assert len(persisted) == 1
    assert persisted[0]["assistant_reply"] == _WORKFLOW_ERROR_REPLY
    assert persisted[0]["validation_summary"] == {
        "schema_version": 1,
        "numeric_gate": "not_run",
        "citation_gate": "blocked",
        "blocked": True,
        "reason": "scientific_conclusion_validation_error",
        "interventions": [{
            "gate": "scientific_conclusion_scope",
            "action": "blocked",
            "reason": "validation_error",
            "error_class": "RuntimeError",
        }],
    }
    assert text_frames[0]["validation_summary"] == persisted[0]["validation_summary"]
    assert not boundary.calls
