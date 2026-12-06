"""Audit fix B8: the scalar calculator cannot mint a receipt for an invented number.

``verify_scalar_derivation`` calls were echo-validated against the user's
prompt only in the incomplete-packet fallback.  On any other turn a model-
written call ran unchecked, and the platform then printed its output as a
"Deterministic source-check receipt" ("5.3 x 1" -> "Result: 5.3 +/- 0").

Now every call that is not the platform's own parse of the prompt is
echo-validated before execution, the rejection reason shown to the user
carries no model-written text, and the receipt never prints an identity
output as a result.  Calculations on the user's own values keep their receipt.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from app.api import chat as chat_module
from app.config import settings
from app.services.agent_runtime.prompt_routing import classify_task_kind
from app.services.agent_runtime.summaries import (
    _scalar_verification_tool_grounded_summary,
)
from app.services.ai_tools.scalar_verification import execute_scalar_verification
from app.services.result_provenance import normalize_tool_result

_GENERAL_QUESTION = "Please explain briefly what you can tell me about this topic."
_ABSTAINED = "Deterministic verification abstained before calculation."
_USER_SOURCE = {
    "id": "s1",
    "kind": "user_supplied",
    "identifier": "values in current user prompt",
    "locator": "current prompt",
}


def _quantity(
    ident: str, label: str, value: float, uncertainty: float, unit: str = ""
) -> dict[str, Any]:
    return {
        "id": ident,
        "label": label,
        "value": value,
        "standard_uncertainty": uncertainty,
        "unit": unit,
        "source_ref": "s1",
        "source_locator": "current prompt",
    }


def _call_input(
    operation: str, quantities: list[dict[str, Any]], source: dict[str, Any] | None = None
) -> dict[str, Any]:
    return {
        "operation": operation,
        "quantities": quantities,
        "uncertainty_model": {"kind": "independent"},
        "sources": [source or _USER_SOURCE],
    }


@pytest.fixture(autouse=True)
def _lightweight_verification_on(monkeypatch):
    # The tool is dark-launched: it is only visible and executable flag-on.
    monkeypatch.setattr(settings, "lightweight_verification_enabled", True)


def _drive(monkeypatch, prompt: str, scripted: list, *, allow_execution: bool) -> dict:
    """Run the agent loop with a scripted model and the real scalar tool."""
    state = {"llm": 0, "executed": []}

    async def fake_llm(**_kwargs):
        item = scripted[min(state["llm"], len(scripted) - 1)]
        state["llm"] += 1
        if isinstance(item, str):
            return {"content": item, "stop_reason": "end_turn", "tool_calls": []}
        return {"content": "", "stop_reason": "tool_use", "tool_calls": item}

    async def real_exec(tool_calls, *_args, **_kwargs):
        assert allow_execution, f"scalar call must not execute: {tool_calls}"
        executed = []
        for call in tool_calls:
            state["executed"].append(call)
            raw = await execute_scalar_verification(call["input"])
            executed.append(
                {
                    **call,
                    "tool": call["name"],
                    "result": normalize_tool_result(
                        call["name"], raw, tool_input=call["input"]
                    ),
                }
            )
        return executed

    monkeypatch.setattr(chat_module, "_llm_messages_create", fake_llm)
    monkeypatch.setattr(chat_module, "_execute_tool_calls", real_exec)
    result = asyncio.run(
        chat_module._run_agent_loop(
            system="test cosmology system",
            messages=[{"role": "user", "content": prompt}],
            tools=[{"name": "verify_scalar_derivation", "input_schema": {}}],
            provider_api_keys={},
            agent_name="auditfix",
            python_session_id="auditfix-honesty-scalar",
        )
    )
    result["_llm_calls"] = state["llm"]
    result["_executed"] = state["executed"]
    return result


def _model_call(call_input: Any) -> list[dict[str, Any]]:
    return [{"id": "model-call", "name": "verify_scalar_derivation", "input": call_input}]


_INVENTED_CALLS = {
    "identity_product": _call_input(
        "product", [_quantity("a", "tension", 5.3, 0.0), _quantity("b", "unity", 1.0, 0.0)]
    ),
    "identity_difference": _call_input(
        "difference", [_quantity("a", "tension", 5.3, 1.0), _quantity("b", "zero", 0.0, 0.0)]
    ),
    "split_product": _call_input(
        "product", [_quantity("a", "half", 2.65, 0.0), _quantity("b", "two", 2.0, 0.0)]
    ),
    "label_carries_a_claim": _call_input(
        "product",
        [
            _quantity("a", "H0 = 73.04 km/s/Mpc per Riess et al. (2022)", 5.3, 0.0),
            _quantity("b", "unity", 1.0, 0.0),
        ],
    ),
    "malformed_quantities": {
        "operation": "product",
        "quantities": ["5.3", 1],
        "uncertainty_model": "independent",
        "sources": "5.3 sigma",
    },
    "input_is_not_an_object": "the tension is 5.3 sigma",
}


@pytest.mark.parametrize("call_input", _INVENTED_CALLS.values(), ids=_INVENTED_CALLS.keys())
def test_model_written_call_with_invented_inputs_never_executes(monkeypatch, call_input):
    result = _drive(
        monkeypatch,
        _GENERAL_QUESTION,
        [_model_call(call_input), "The two measurements disagree at 5.3σ."],
        allow_execution=False,
    )

    reply = result["reply"]
    assert reply.startswith(_ABSTAINED)
    for laundered in ("5.3", "2.65", "73.04", "Riess", "tension"):
        assert laundered not in reply, laundered
    assert result["validation_summary"]["response_disposition"] != "full"
    scalar_results = [
        item["result"]
        for item in result["tool_results"]
        if item.get("tool") == "verify_scalar_derivation"
    ]
    assert [item.get("__tool_status__") for item in scalar_results] == ["REJECTED"]
    assert scalar_results[0]["__do_not_claim__"] is True


def test_fallback_rejection_reason_carries_no_model_written_text(monkeypatch):
    # The incomplete-packet fallback printed the validator's message, which
    # quotes the call's own label.
    prompt = (
        "From arXiv:2503.14738 Table 4 LRG2, D_M/r_d = 17.351 +/- 0.177 and "
        "D_H/r_d = 19.455 +/- 0.330; the two entries share a cross term of "
        "-0.404. What is D_M/D_H with its 1-sigma error?"
    )
    assert classify_task_kind(prompt)["direct_tool_call"] is None
    forged = _call_input(
        "ratio",
        [
            _quantity("a", "SH0ES confirms H0 = 73.04 (Riess 2022)", 17.351, 0.177),
            _quantity("b", "D_H/r_d", 19.455, 0.330),
        ],
    )
    result = _drive(monkeypatch, prompt, [_model_call(forged)], allow_execution=False)

    assert result["reply"].startswith(_ABSTAINED)
    for laundered in ("73.04", "Riess", "SH0ES"):
        assert laundered not in result["reply"], laundered


_DIFFERENCE_PROMPT = (
    "Compute the difference of A = 67.6 +/- 1.2 km/s/Mpc and "
    "B = 73.0 +/- 1.0 km/s/Mpc. The two inputs are independent."
)


def test_platform_parsed_derivation_still_gets_its_receipt(monkeypatch):
    assert classify_task_kind(_DIFFERENCE_PROMPT)["direct_tool_call"] is not None
    result = _drive(monkeypatch, _DIFFERENCE_PROMPT, ["unused"], allow_execution=True)

    assert result["_llm_calls"] == 0
    assert len(result["_executed"]) == 1
    reply = result["reply"]
    assert reply.startswith("Deterministic source-check receipt:")
    assert "- Result: -5.4 ± 1.56" in reply
    assert "- Standardized absolute difference: 3.457 sigma." in reply
    assert "user_supplied:values in current user prompt" in reply


def test_model_written_call_restating_the_prompt_still_executes(monkeypatch):
    prompt = (
        "My two measurements are A = 67.6 +/- 1.2 km/s/Mpc and "
        "B = 73.0 +/- 1.0 km/s/Mpc; they are independent. How far apart are they?"
    )
    # Not a routed source check: the model reaches for the calculator itself.
    assert classify_task_kind(prompt)["task_kind"] != "deterministic_source_check"
    faithful = _call_input(
        "difference",
        [
            _quantity("a", "A", 67.6, 1.2, "km/s/Mpc"),
            _quantity("b", "B", 73.0, 1.0, "km/s/Mpc"),
        ],
    )
    result = _drive(monkeypatch, prompt, [_model_call(faithful)], allow_execution=True)

    assert len(result["_executed"]) == 1
    assert "- Result: -5.4 ± 1.56" in result["reply"]


def test_user_typed_identity_is_not_printed_as_a_result(monkeypatch):
    prompt = (
        "Compute the product of A = 5.3 +/- 0.2 and B = 1 +/- 0. "
        "The two inputs are independent."
    )
    result = _drive(monkeypatch, prompt, ["unused"], allow_execution=True)

    assert len(result["_executed"]) == 1
    assert "- Result: not reported." in result["reply"]
    assert "5.3" not in result["reply"]


# ── The receipt renderer on its own (defence in depth) ───────────────────


def _receipt_summary(call_input: dict[str, Any]) -> str:
    raw = asyncio.run(execute_scalar_verification(call_input))
    assert raw["success"] is True, raw.get("error")
    summary = _scalar_verification_tool_grounded_summary(
        [
            {
                "tool": "verify_scalar_derivation",
                "input": call_input,
                "result": normalize_tool_result(
                    "verify_scalar_derivation", raw, tool_input=call_input
                ),
            }
        ]
    )
    assert summary is not None
    return summary


_IDENTITY_CALLS = {
    "product_by_one": _call_input(
        "product", [_quantity("a", "A", 5.3, 0.0), _quantity("b", "B", 1.0, 0.0)]
    ),
    "one_times_value": _call_input(
        "product", [_quantity("a", "A", 1.0, 0.0), _quantity("b", "B", 5.3, 0.0)]
    ),
    "ratio_over_one": _call_input(
        "ratio", [_quantity("a", "A", 5.3, 0.1), _quantity("b", "B", 1.0, 0.0)]
    ),
    "difference_with_zero": _call_input(
        "difference", [_quantity("a", "A", 5.3, 1.0), _quantity("b", "B", 0.0, 0.0)]
    ),
    "zero_minus_value": _call_input(
        "difference", [_quantity("a", "A", 0.0, 0.0), _quantity("b", "B", 5.3, 1.0)]
    ),
    "mean_of_two_copies": _call_input(
        "weighted_mean", [_quantity("a", "A", 5.3, 1.0), _quantity("b", "B", 5.3, 1.0)]
    ),
    "invented_error_bar": _call_input(
        "difference", [_quantity("a", "A", 0.0, 5.3), _quantity("b", "B", 0.0, 0.0)]
    ),
}


@pytest.mark.parametrize("call_input", _IDENTITY_CALLS.values(), ids=_IDENTITY_CALLS.keys())
def test_receipt_does_not_print_an_identity_output(call_input):
    summary = _receipt_summary(call_input)

    assert "- Result: not reported." in summary
    assert "identity_only" in summary
    assert "5.3" not in summary
    assert "verified_deterministic" not in summary


def test_receipt_keeps_a_genuine_difference():
    summary = _receipt_summary(
        _call_input(
            "difference",
            [
                _quantity("a", "A", 67.6, 1.2, "km/s/Mpc"),
                _quantity("b", "B", 73.0, 0.0, "km/s/Mpc"),
            ],
        )
    )

    assert "- Result: -5.4 ± 1.2" in summary
    assert "- Standardized absolute difference: 4.5 sigma." in summary
    assert "verified_deterministic" in summary


def test_receipt_keeps_a_result_that_only_coincides_with_an_input():
    # 10 - 5 = 5 is arithmetic, not an identity: the value equals an input by
    # coincidence and the user must still see it.
    summary = _receipt_summary(
        _call_input(
            "difference", [_quantity("a", "A", 10.0, 1.0), _quantity("b", "B", 5.0, 1.0)]
        )
    )

    assert "- Result: 5 ± 1.41" in summary
    assert "not reported" not in summary


def test_null_test_keeps_its_derived_significance():
    # Comparing a measurement with zero restates the measurement, but the
    # standardized difference is a new number.
    summary = _receipt_summary(
        _call_input(
            "difference", [_quantity("a", "A", 0.42, 0.10), _quantity("b", "B", 0.0, 0.0)]
        )
    )

    assert "- Result: not reported." in summary
    assert "0.42" not in summary
    assert "- Standardized absolute difference: 4.2 sigma." in summary


def test_receipt_does_not_print_model_written_source_text():
    forged_source = {
        "id": "s1",
        "kind": "user_supplied",
        "identifier": "Riess et al. (2022) measured H0 = 73.04",
        "locator": "the 5.3 sigma tension is real",
    }
    summary = _receipt_summary(
        _call_input(
            "difference",
            [_quantity("a", "A", 67.6, 1.2), _quantity("b", "B", 73.0, 1.0)],
            source=forged_source,
        )
    )

    for laundered in ("Riess", "73.04", "5.3 sigma", "tension is real"):
        assert laundered not in summary, laundered
    assert "user_supplied:values supplied with the request (not fetched;" in summary


# ── The pre-execution check ──────────────────────────────────────────────


def test_only_the_platform_parse_is_exempt_from_echo_validation():
    from app.services.agent_runtime.prompt_routing import model_scalar_call_violation

    platform_input = classify_task_kind(_DIFFERENCE_PROMPT)["direct_tool_call"]["input"]

    # Identical to the platform's parse: nothing to validate, whatever the text.
    assert (
        model_scalar_call_violation(
            dict(platform_input), "unrelated text", platform_input=platform_input
        )
        is None
    )
    tampered = {**platform_input, "operation": "product"}
    assert (
        model_scalar_call_violation(
            tampered, _DIFFERENCE_PROMPT, platform_input=platform_input
        )
        is not None
    )


@pytest.mark.parametrize(
    "call_input",
    [
        "5.3 sigma",
        None,
        ["5.3"],
        {"operation": "product", "quantities": ["5.3", 1]},
        {
            "operation": "product",
            "quantities": [{"label": "A", "value": 1, "standard_uncertainty": 0}],
            "uncertainty_model": [1, 2],
            "sources": [],
        },
    ],
    ids=["string", "none", "list", "non_object_quantities", "non_object_model"],
)
def test_unreadable_call_input_is_rejected_not_raised(call_input):
    from app.services.agent_runtime.prompt_routing import model_scalar_call_violation

    assert model_scalar_call_violation(call_input, "A = 1 +/- 0") is not None
