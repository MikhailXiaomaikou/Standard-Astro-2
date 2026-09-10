"""Offline failure contracts through the authenticated HTTP/SSE entry points.

The shared boundary fixture isolates external I/O. Runtime construction,
orchestration, tool dispatch, retries, and final reply gates remain real.
Provider timeouts are injected immediately; no real provider or clock wait runs.
"""

from collections import deque
from copy import deepcopy
import json
from types import SimpleNamespace

import pytest

from app.ai.inference_router import inference_router
from tests import test_chat_boundary_baseline as baseline
from tests.test_chat_boundary_baseline import (
    _NO_DATA_SUMMARY,
    _object_call,
    _text,
)


boundary = baseline.boundary
catalog_connector = baseline.catalog_connector


_BAD_MEASUREMENT = "The catalog parallax is 7.353 mas."
_SINGLE_PROMPT = "Read the SIMBAD entry for boundary-fixture-target and state its parallax."
_MERGED_PROMPT = "Explain catalog selection and literature context qualitatively."
_SAFE_CONTEXT = "Literature context requires a traceable source."
_MERGED_SAFE_FALLBACK = (
    "Review the merged gate interventions and rerun the failed validation path "
    "before relying on the result."
)


@pytest.fixture
def failure_provider(boundary, monkeypatch):
    """Retain boundary's I/O isolation but allow a scripted completion to fail."""
    script = deque()
    calls = []
    unexpected = []

    async def complete(messages, **kwargs):
        calls.append(deepcopy({"messages": messages, **kwargs}))
        if not script:
            unexpected.append("unscripted provider completion")
            raise AssertionError(unexpected[-1])
        response = script.popleft()
        if isinstance(response, Exception):
            raise response
        return deepcopy(response)

    monkeypatch.setattr(inference_router.backends["deepseek"], "complete", complete)
    yield SimpleNamespace(script=script, calls=calls)
    assert not unexpected, unexpected
    assert not script, "provider script was not fully consumed"


async def _request(app_client, test_user, prompt, *, stream):
    response = await app_client.post(
        "/api/chat/message/stream" if stream else "/api/chat/message",
        headers={"Authorization": f"Bearer {test_user[1]}"},
        json={
            "messages": [{"role": "user", "content": prompt}],
            "context": {
                "api_provider": "deepseek",
                "api_key": "boundary-fixture-only-not-a-real-key",
                "model_profile": "deepseek:v4-pro",
                "python_session_id": "boundary-fixture-session",
            },
        },
    )
    frames = [
        json.loads(line[6:]) for line in response.text.splitlines()
        if stream and line.startswith("data: ")
    ]
    return response, frames


def _final_payload(response, frames, *, stream):
    assert response.status_code == 200, response.text
    if not stream:
        return response.json()
    assert frames[-1]["type"] == "done"
    assert not [frame for frame in frames if frame["type"] == "error"], frames
    final_frames = [frame for frame in frames if frame["type"] == "text"]
    assert len(final_frames) == 1, frames
    return {"reply": final_frames[0]["content"], **final_frames[0]}


@pytest.mark.parametrize("stream", [False, True], ids=["http", "sse"])
@pytest.mark.parametrize("error_type", [TimeoutError, RuntimeError], ids=["timeout", "exception"])
async def test_provider_failure_is_reported_without_a_successful_reply(
    app_client, test_user, boundary, failure_provider, stream, error_type,
):
    failure_provider.script.append(error_type("fixture-provider-failure"))
    response, frames = await _request(
        app_client, test_user, "Explain cosmology in ordinary language.", stream=stream,
    )
    assert len(failure_provider.calls) == 1
    expected = "All configured AI backends failed: deepseek: fixture-provider-failure"
    if stream:
        # Once SSE headers are sent, transport success carries an explicit
        # application error followed by done, never a successful final text.
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        assert boundary.wire_chunks[0].startswith(b": ")
        assert frames[-2:] == [{"type": "error", "message": expected}, {"type": "done"}]
        assert not [frame for frame in frames if frame["type"] in {"text", "agent_text"}]
    else:
        # The real inference router wraps provider-level timeouts as an AI
        # service failure. This is separate from the endpoint workflow timer.
        assert response.status_code == 502
        assert response.json() == {"detail": f"AI service error: {expected}"}


@pytest.mark.parametrize("merged,stream", [(False, False), (True, True)], ids=["single-http", "merged-sse"])
async def test_numeric_rewrites_exhaust_without_clearing_unsupported_measurement(
    boundary, catalog_connector, merged, stream,
):
    script = [_object_call(), *[_text(_BAD_MEASUREMENT) for _ in range(3)]]
    if merged:
        script.append(_text(_SAFE_CONTEXT))
    payload, frames = await boundary.request(
        _MERGED_PROMPT if merged else _SINGLE_PROMPT, script, stream=stream,
    )
    assert catalog_connector == [
        ("detail", "boundary-fixture-target"), ("identifiers", "boundary-fixture-target"),
    ]
    assert len(boundary.calls) == (5 if merged else 4)
    assert all(call["tools"] == [] for call in boundary.calls[2:4])
    assert "[unverified: 7.353]" in payload["reply"]
    assert _BAD_MEASUREMENT not in payload["reply"]
    summary = payload["validation_summary"]
    assert summary == {
        **_NO_DATA_SUMMARY,
        "numeric_gate": "blocked", "blocked": True,
        "response_disposition": "hard_block", "regen_count": 2,
        "earliest_limiting_stage": "numeric_claims",
        "limited": merged,
        "safe_fallback": _MERGED_SAFE_FALLBACK if merged else None,
        "interventions": [{
            "gate": "numeric_claims", "action": "blocked", "reason": "regen_exhausted",
        }],
    }
    if merged:
        assert _SAFE_CONTEXT in payload["reply"]
        assert [event["agent"] for event in boundary.inference_events] == [
            "data_agent", "data_agent", "data_agent", "data_agent", "literature_agent",
        ]
        handoff = json.dumps(boundary.calls[-1]["messages"])
        assert "withheld" in handoff.lower()
        assert _BAD_MEASUREMENT not in handoff
        kinds = [frame["type"] for frame in frames]
        assert kinds.index("tool_result") < kinds.index("gate_event") < kinds.index("text")
    # The existing stream emits draft agent_text before final validation.
    # These assertions cover the final reply, not the safety of early drafts.


@pytest.mark.parametrize("stream", [False, True], ids=["http", "sse"])
async def test_failed_numeric_rewrite_keeps_the_final_gate_closed(
    app_client, test_user, failure_provider, catalog_connector, stream,
):
    failure_provider.script.extend([
        _object_call(), _text(_BAD_MEASUREMENT), TimeoutError("fixture-rewrite-timeout"),
    ])
    response, frames = await _request(app_client, test_user, _SINGLE_PROMPT, stream=stream)
    payload = _final_payload(response, frames, stream=stream)
    assert len(failure_provider.calls) == 3
    assert failure_provider.calls[-1]["tools"] == []
    assert _BAD_MEASUREMENT not in payload["reply"]
    assert "[unverified: 7.353]" in payload["reply"]
    summary = payload["validation_summary"]
    assert summary == {
        **_NO_DATA_SUMMARY,
        "numeric_gate": "blocked", "blocked": True,
        "response_disposition": "hard_block", "regen_count": 1,
        "earliest_limiting_stage": "numeric_claims",
        "interventions": [{
            "gate": "numeric_claims", "action": "blocked", "reason": "regen_call_failed",
        }],
    }
    if stream:
        kinds = [frame["type"] for frame in frames]
        assert kinds.index("tool_result") < kinds.index("gate_event") < kinds.index("text")


@pytest.mark.parametrize("stream", [False, True], ids=["http", "sse"])
async def test_merged_reply_does_not_clear_an_unretrieved_citation(boundary, stream):
    payload, frames = await boundary.request(
        _MERGED_PROMPT,
        [_text("Catalog selection requires a clearly stated target."), _text("For background, see arXiv:1404.7159.")],
        stream=stream,
    )
    assert len(boundary.calls) == 2
    assert [event["agent"] for event in boundary.inference_events] == ["data_agent", "literature_agent"]
    summary = payload["validation_summary"]
    assert summary == {
        **_NO_DATA_SUMMARY,
        "citation_gate": "limited", "limited": True,
        "response_disposition": "limited",
        "earliest_limiting_stage": "citation_methodology",
        "interventions": [{
            "gate": "citation_methodology", "action": "annotated_limited",
            "reason": "merged_reply_citation_gap",
        }, {
            "gate": "citation_methodology", "action": "annotated_limited", "reason": "",
        }],
    }
    assert "NOT verified" in payload["reply"]
    assert "Limited answer: citation provenance gaps" in payload["reply"]
    assert {
        "gate": "citation_methodology", "action": "annotated_limited",
        "reason": "merged_reply_citation_gap",
    } in summary["interventions"], summary
    if stream:
        kinds = [frame["type"] for frame in frames]
        assert kinds.index("gate_event") < kinds.index("text") < kinds.index("done")
