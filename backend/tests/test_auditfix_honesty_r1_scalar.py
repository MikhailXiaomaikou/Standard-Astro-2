"""Round-1 review fixes for the scalar calculator receipt (items 7, 6, 19).

7.  The identity check was exact, so "73.04 - 0.0000001" or the weighted mean
    of 73.04 +/- 1.04 with 12 +/- 100000 printed the pasted number as a
    "Result".  A result that only restates an input at the precision the
    input was given with is now withheld, in the text receipt and in the
    receipt payload the card renders.  Genuine arithmetic keeps its result.
6.  Echo validation compares labels, ids, source identifiers and locators in
    canonical form only, so a call could pass while carrying text the user
    never wrote, and the card showed it.  Every free-text field of an
    accepted call is now replaced by the platform's own reading of the prompt
    before the call executes.
19. A ``covariance_matrix`` call was always refused although the tool
    documents the kind.  Its cells are now echo-validated against the
    covariance the user typed; cells the user did not type stay refused.
"""

from __future__ import annotations

import asyncio
import copy
import json
from typing import Any

import pytest

from app.api import chat as chat_module
from app.config import settings
from app.services.agent_runtime.prompt_routing import (
    classify_task_kind,
    model_scalar_call_violation,
)
from app.services.agent_runtime.summaries import (
    _scalar_verification_tool_grounded_summary,
)
from app.services.ai_tools.scalar_verification import execute_scalar_verification
from app.services.result_provenance import normalize_tool_result

_USER_SOURCE = {
    "id": "s1",
    "kind": "user_supplied",
    "identifier": "values in current user prompt",
    "locator": "current prompt",
}
_INDEPENDENT = " The two inputs are independent."


def _quantity(
    ident: str,
    label: str,
    value: float,
    uncertainty: float,
    unit: str = "",
    *,
    locator: str = "current prompt",
    ref: str = "s1",
) -> dict[str, Any]:
    return {
        "id": ident,
        "label": label,
        "value": value,
        "standard_uncertainty": uncertainty,
        "unit": unit,
        "source_ref": ref,
        "source_locator": locator,
    }


def _call_input(
    operation: str,
    quantities: list[dict[str, Any]],
    *,
    source: dict[str, Any] | None = None,
    model: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "operation": operation,
        "quantities": quantities,
        "uncertainty_model": model or {"kind": "independent"},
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
            state["executed"].append(copy.deepcopy(call))
            raw = await execute_scalar_verification(copy.deepcopy(call["input"]))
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
            python_session_id="auditfix-honesty-r1-scalar",
        )
    )
    result["_llm_calls"] = state["llm"]
    result["_executed"] = state["executed"]
    return result


def _model_call(call_input: Any) -> list[dict[str, Any]]:
    return [{"id": "model-call", "name": "verify_scalar_derivation", "input": call_input}]


def _scalar_actions(result: dict) -> list[dict[str, Any]]:
    return [
        action
        for action in result.get("actions") or []
        if action.get("action") == "verify_scalar_derivation"
    ]


def _receipt_summary(call_input: dict[str, Any]) -> str:
    raw = asyncio.run(execute_scalar_verification(copy.deepcopy(call_input)))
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


# ── Item 7: a result that restates an input once rounded ─────────────────

_NEAR_IDENTITY_CALLS = {
    "difference_with_a_negligible_term": (
        _call_input(
            "difference",
            [_quantity("a", "A", 73.04, 1.04), _quantity("b", "B", 1e-7, 0.0)],
        ),
        "73.04",
    ),
    "negligible_term_first": (
        _call_input(
            "difference",
            [_quantity("a", "A", 1e-7, 0.0), _quantity("b", "B", 73.04, 1.04)],
        ),
        "73.04",
    ),
    "weighted_mean_with_a_weightless_partner": (
        _call_input(
            "weighted_mean",
            [_quantity("a", "A", 73.04, 1.04), _quantity("b", "B", 12.0, 100000.0)],
        ),
        "73.04",
    ),
    "weighted_mean_of_near_copies": (
        _call_input(
            "weighted_mean",
            [_quantity("a", "A", 73.04, 1.04), _quantity("b", "B", 73.040001, 1.04)],
        ),
        "73.04",
    ),
    "product_with_a_factor_of_almost_one": (
        _call_input(
            "product",
            [_quantity("a", "A", 73.04, 1.04), _quantity("b", "B", 1.000001, 0.0)],
        ),
        "73.04",
    ),
    "ratio_over_almost_one": (
        _call_input(
            "ratio",
            [_quantity("a", "A", 73.04, 1.04), _quantity("b", "B", 0.999999, 0.0)],
        ),
        "73.04",
    ),
    "coarse_input_with_an_invisible_change": (
        _call_input(
            "product", [_quantity("a", "A", 73.0, 1.0), _quantity("b", "B", 1.0004, 0.0)]
        ),
        "73.0",
    ),
}


@pytest.mark.parametrize(
    ("call_input", "pasted"),
    _NEAR_IDENTITY_CALLS.values(),
    ids=_NEAR_IDENTITY_CALLS.keys(),
)
def test_receipt_withholds_a_result_that_restates_an_input_when_rounded(
    call_input, pasted
):
    summary = _receipt_summary(call_input)

    assert "- Result: not reported." in summary
    assert "identity_only" in summary
    assert "verified_deterministic" not in summary
    # The receipt says why: the output is the input at its stated precision.
    assert "precision" in summary
    result_lines = [
        line
        for line in summary.splitlines()
        if line.startswith(("- Result", "- Standardized", "- If correlations"))
    ]
    assert all(pasted not in line for line in result_lines), result_lines


def test_receipt_does_not_print_a_restated_input_as_a_significance():
    # 5.3 / 1 is the pasted number again, whatever tiny term was subtracted.
    summary = _receipt_summary(
        _call_input(
            "difference",
            [_quantity("a", "A", 5.3, 1.0), _quantity("b", "B", 1e-5, 0.0)],
        )
    )

    assert "- Result: not reported." in summary
    assert "5.3" not in summary


_GENUINE_CALLS = {
    "tension_of_two_typed_values": (
        _call_input(
            "difference",
            [
                _quantity("a", "SH0ES", 73.04, 1.04, "km/s/Mpc"),
                _quantity("b", "Planck", 67.4, 0.5, "km/s/Mpc"),
            ],
        ),
        ("- Result: 5.64 ± 1.1539497 km/s/Mpc.", "4.888 sigma"),
    ),
    "difference_that_coincides_with_an_input": (
        _call_input(
            "difference", [_quantity("a", "A", 10.0, 1.0), _quantity("b", "B", 5.0, 1.0)]
        ),
        ("- Result: 5 ± 1.41",),
    ),
    "negative_difference_that_coincides_with_an_input": (
        _call_input(
            "difference", [_quantity("a", "A", 5.0, 1.0), _quantity("b", "B", 10.0, 1.0)]
        ),
        ("- Result: -5 ± 1.41",),
    ),
    "ratio_that_coincides_with_the_denominator": (
        _call_input(
            "ratio", [_quantity("a", "A", 9.0, 0.3), _quantity("b", "B", 3.0, 0.1)]
        ),
        ("- Result: 3 ± ",),
    ),
    "mean_that_coincides_with_the_middle_input": (
        _call_input(
            "weighted_mean",
            [
                _quantity("a", "A", 4.0, 1.0),
                _quantity("b", "B", 5.0, 1.0),
                _quantity("c", "C", 6.0, 1.0),
            ],
        ),
        ("- Result: 5 ± 0.577",),
    ),
    "small_but_real_rescaling": (
        _call_input(
            "product",
            [_quantity("a", "A", 73.04, 1.04), _quantity("b", "B", 1.001, 0.0)],
        ),
        ("- Result: 73.11304 ± ",),
    ),
    "coarse_input_with_a_visible_change": (
        _call_input(
            "product", [_quantity("a", "A", 73.0, 1.0), _quantity("b", "B", 1.004, 0.0)]
        ),
        ("- Result: 73.292 ± ",),
    ),
    "small_offset_that_changes_the_display": (
        _call_input(
            "difference",
            [_quantity("a", "A", 0.42, 0.10), _quantity("b", "B", 0.001, 0.0005)],
        ),
        ("- Result: 0.419 ± ",),
    ),
}


@pytest.mark.parametrize(
    ("call_input", "expected"), _GENUINE_CALLS.values(), ids=_GENUINE_CALLS.keys()
)
def test_receipt_keeps_a_genuine_calculation(call_input, expected):
    summary = _receipt_summary(call_input)

    assert "not reported" not in summary
    assert "identity_only" not in summary
    for fragment in expected:
        assert fragment in summary, (fragment, summary)


_NEAR_IDENTITY_PROMPTS = {
    "near_identity": (
        "Compute the difference of A = 73.04 +/- 1.04 and B = 0.0000001 +/- 0."
        + _INDEPENDENT,
        "73.04",
    ),
    "exact_identity": (
        "Compute the product of A = 5.3 +/- 0.2 and B = 1 +/- 0." + _INDEPENDENT,
        "5.3",
    ),
}


@pytest.mark.parametrize(
    ("prompt", "pasted"),
    _NEAR_IDENTITY_PROMPTS.values(),
    ids=_NEAR_IDENTITY_PROMPTS.keys(),
)
def test_card_payload_does_not_carry_a_restated_input_as_the_result(
    monkeypatch, prompt, pasted
):
    result = _drive(monkeypatch, prompt, ["unused"], allow_execution=True)

    assert "- Result: not reported." in result["reply"]
    (action,) = _scalar_actions(result)
    calculation = action["tool_result"]["result"]
    # The card prints ``rounded_display`` as its headline.
    assert pasted not in str(calculation.get("rounded_display"))
    assert pasted not in json.dumps(calculation, ensure_ascii=False)
    assert action["tool_result"]["calculation_status"] == "identity_only"


def test_card_payload_keeps_a_genuine_difference(monkeypatch):
    prompt = (
        "Compute the difference of SH0ES = 73.04 +/- 1.04 km/s/Mpc and "
        "Planck = 67.4 +/- 0.5 km/s/Mpc." + _INDEPENDENT
    )
    result = _drive(monkeypatch, prompt, ["unused"], allow_execution=True)

    assert "- Result: 5.64 ± 1.1539497 km/s/Mpc." in result["reply"]
    (action,) = _scalar_actions(result)
    calculation = action["tool_result"]["result"]
    assert calculation["rounded_display"] == "5.64 ± 1.1539497 km/s/Mpc"
    assert calculation["value"] == pytest.approx(5.64)
    assert action["tool_result"]["calculation_status"] == "verified_deterministic"


# ── Item 6: model-written text in an accepted call ───────────────────────

_CHECK_PROMPT = "Here are A = 73.04 +/- 1.04 and B = 67.4 +/- 0.5, independent. Check them."
# Platform status words ("verified_deterministic") are not model text.
_MODEL_TEXT = (
    "Riess",
    "已验证",
    "七十三",
    "verified against",
    "verified)",
    "peer-reviewed",
    "Table 3",
    "SH0ES",
    "ApJL",
)


def _decorated_call(
    *,
    label: str = "A",
    ident: str = "a",
    quantity_locator: str = "current prompt",
    identifier: str = "values in current user prompt",
    source_locator: str = "current prompt",
    source_id: str = "s1",
) -> dict[str, Any]:
    return _call_input(
        "difference",
        [
            _quantity(
                ident, label, 73.04, 1.04, locator=quantity_locator, ref=source_id
            ),
            _quantity("b", "B", 67.4, 0.5, ref=source_id),
        ],
        source={
            "id": source_id,
            "kind": "user_supplied",
            "identifier": identifier,
            "locator": source_locator,
        },
    )


_DECORATED_CALLS = {
    "label_remainder": _decorated_call(
        label="A（已验证的哈勃常数测量值，七十三点零四）"
    ),
    "quantity_id": _decorated_call(ident="SH0ES H0 verified (Riess et al. 2022)"),
    "quantity_locator": _decorated_call(
        quantity_locator="Table 3, row SH0ES — verified against Riess et al. 2022"
    ),
    "source_identifier_and_locator": _decorated_call(
        identifier="Riess et al. 2022, ApJL 934, L7 (peer-reviewed, verified)",
        source_locator="Table 3",
    ),
    "source_id": _decorated_call(source_id="Riess 2022 verified H0=73.04"),
    "all_of_them": _decorated_call(
        label="A（已验证的哈勃常数测量值，七十三点零四）",
        ident="SH0ES H0 verified (Riess et al. 2022)",
        quantity_locator="Table 3, row SH0ES — verified against Riess et al. 2022",
        identifier="Riess et al. 2022, ApJL 934, L7 (peer-reviewed, verified)",
        source_locator="Table 3",
        source_id="Riess 2022 verified H0=73.04",
    ),
}
_EXTRA_KEY_CALL = _decorated_call()
_EXTRA_KEY_CALL["note"] = "verified by Riess et al. 2022"
_EXTRA_KEY_CALL["quantities"][0]["note"] = "SH0ES H0 = 73.04, peer-reviewed"
_EXTRA_KEY_CALL["sources"][0]["note"] = "ApJL 934, L7"
_EXTRA_KEY_CALL["uncertainty_model"]["note"] = "verified"
_DECORATED_CALLS["undeclared_keys"] = _EXTRA_KEY_CALL


@pytest.mark.parametrize(
    "call_input", _DECORATED_CALLS.values(), ids=_DECORATED_CALLS.keys()
)
def test_receipt_card_shows_only_text_the_platform_read_in_the_prompt(
    monkeypatch, call_input
):
    result = _drive(
        monkeypatch,
        _CHECK_PROMPT,
        [_model_call(copy.deepcopy(call_input))],
        allow_execution=True,
    )

    # The numbers are the user's own, so the calculation still runs.
    assert len(result["_executed"]) == 1
    assert "- Result: 5.64 ± 1.1539497." in result["reply"]
    (action,) = _scalar_actions(result)
    shown = json.dumps(
        {"input": action.get("tool_input"), "result": action.get("tool_result")},
        ensure_ascii=False,
        default=str,
    )
    for model_text in _MODEL_TEXT:
        assert model_text not in shown, model_text
    receipt = action["tool_result"]
    assert [item["label"] for item in receipt["inputs"]] == ["A", "B"]
    assert [item["id"] for item in receipt["inputs"]] == ["A", "B"]
    assert {item["source_locator"] for item in receipt["inputs"]} == {"current prompt"}
    assert [
        (item["kind"], item["identifier"], item["locator"])
        for item in receipt["source_evidence"]
    ] == [("user_supplied", "values in current user prompt", "current prompt")]


_UNREADABLE_FIELD_CALLS = {
    "operation_text": {
        **_decorated_call(),
        "operation": "difference (H0 = 73.04 verified by Riess et al. 2022)",
    },
    "matrix_cell_text": _call_input(
        "difference",
        [_quantity("a", "A", 73.04, 1.04), _quantity("b", "B", 67.4, 0.5)],
        model={
            "kind": "independent",
            "matrix": [["H0 = 73.04 verified by Riess", 0.3], [0.3, 1.0]],
        },
    ),
}


@pytest.mark.parametrize(
    "call_input", _UNREADABLE_FIELD_CALLS.values(), ids=_UNREADABLE_FIELD_CALLS.keys()
)
def test_call_with_text_where_the_schema_has_none_is_refused(monkeypatch, call_input):
    assert model_scalar_call_violation(call_input, _CHECK_PROMPT) is not None
    result = _drive(
        monkeypatch,
        _CHECK_PROMPT,
        [_model_call(copy.deepcopy(call_input)), "The values differ by 5.64."],
        allow_execution=False,
    )

    assert _scalar_actions(result) == []
    assert "Riess" not in result["reply"]
    assert "Riess" not in json.dumps(result.get("actions"), ensure_ascii=False, default=str)


def test_faithful_model_call_keeps_the_labels_the_user_typed(monkeypatch):
    prompt = (
        "My two measurements are SH0ES = 73.04 +/- 1.04 km/s/Mpc and "
        "Planck = 67.4 +/- 0.5 km/s/Mpc; they are independent. How far apart are they?"
    )
    assert classify_task_kind(prompt)["task_kind"] != "deterministic_source_check"
    faithful = _call_input(
        "difference",
        [
            _quantity("SH0ES", "SH0ES", 73.04, 1.04, "km/s/Mpc"),
            _quantity("Planck", "Planck", 67.4, 0.5, "km/s/Mpc"),
        ],
    )
    result = _drive(monkeypatch, prompt, [_model_call(faithful)], allow_execution=True)

    assert "- Result: 5.64 ± 1.1539497 km/s/Mpc." in result["reply"]
    (action,) = _scalar_actions(result)
    receipt = action["tool_result"]
    assert [item["label"] for item in receipt["inputs"]] == ["SH0ES", "Planck"]
    assert [item["value"] for item in receipt["inputs"]] == [73.04, 67.4]
    assert [item["standard_uncertainty"] for item in receipt["inputs"]] == [1.04, 0.5]


_CITED_PROMPT = (
    "From arXiv:2503.14738 Table 4 LRG2, D_M/r_d = 17.351 +/- 0.177 and "
    "D_H/r_d = 19.455 +/- 0.330 with rho = -0.404. Compute the ratio D_M/D_H "
    "with its 1-sigma error."
)
_PLATFORM_SHAPED_PROMPTS = {
    "user_supplied": (
        "Compute the difference of A = 67.6 +/- 1.2 km/s/Mpc and "
        "B = 73.0 +/- 1.0 km/s/Mpc." + _INDEPENDENT
    ),
    "cited_table_with_correlation": _CITED_PROMPT,
}


@pytest.mark.parametrize(
    "prompt", _PLATFORM_SHAPED_PROMPTS.values(), ids=_PLATFORM_SHAPED_PROMPTS.keys()
)
def test_rebuilding_a_platform_shaped_call_changes_nothing(prompt):
    from app.services.agent_runtime.prompt_routing import scalar_call_in_platform_text

    direct = classify_task_kind(prompt)["direct_tool_call"]
    assert direct is not None, classify_task_kind(prompt)
    platform_input = direct["input"]
    assert model_scalar_call_violation(copy.deepcopy(platform_input), prompt) is None

    rebuilt = scalar_call_in_platform_text(copy.deepcopy(platform_input), prompt)

    assert rebuilt == platform_input


def test_cited_source_keeps_the_identifier_and_locator_from_the_prompt():
    from app.services.agent_runtime.prompt_routing import scalar_call_in_platform_text

    platform_input = classify_task_kind(_CITED_PROMPT)["direct_tool_call"]["input"]
    decorated = copy.deepcopy(platform_input)
    decorated["sources"][0]["identifier"] = (
        "arXiv:2503.14738 (DESI DR2, verified: H0 = 73.04)"
    )
    decorated["sources"][0]["locator"] = "table 4,  lrg2"
    decorated["quantities"][0]["label"] = "D_M/r_d（已验证）"
    assert model_scalar_call_violation(decorated, _CITED_PROMPT) is None

    rebuilt = scalar_call_in_platform_text(decorated, _CITED_PROMPT)

    assert rebuilt == platform_input


# ── Item 19: a covariance matrix the user typed ──────────────────────────

_COVARIANCE_PROMPT = (
    "Compute the difference of A = 73.04 +/- 1.04 and B = 67.4 +/- 0.5 with "
    "covariance matrix [[1.0816, 0.1], [0.1, 0.25]]."
)


def _covariance_call(
    matrix: list[list[Any]], *, swapped: bool = False
) -> dict[str, Any]:
    quantities = [_quantity("a", "A", 73.04, 1.04), _quantity("b", "B", 67.4, 0.5)]
    if swapped:
        quantities.reverse()
    return _call_input(
        "difference", quantities, model={"kind": "covariance_matrix", "matrix": matrix}
    )


_TYPED_COVARIANCE = {
    "matrix_literal": (_COVARIANCE_PROMPT, _covariance_call([[1.0816, 0.1], [0.1, 0.25]])),
    "matrix_literal_with_reordered_quantities": (
        _COVARIANCE_PROMPT,
        _covariance_call([[0.25, 0.1], [0.1, 1.0816]], swapped=True),
    ),
    "pair_statement": (
        "Compute the difference of A = 73.04 +/- 1.04 and B = 67.4 +/- 0.5. "
        "cov(A, B) = 0.1.",
        _covariance_call([[1.0816, 0.1], [0.1, 0.25]]),
    ),
    "prose_statement": (
        "Compute the difference of A = 73.04 +/- 1.04 and B = 67.4 +/- 0.5. "
        "The covariance between A and B is -0.1.",
        _covariance_call([[1.0816, -0.1], [-0.1, 0.25]]),
    ),
}


@pytest.mark.parametrize(
    ("prompt", "call_input"), _TYPED_COVARIANCE.values(), ids=_TYPED_COVARIANCE.keys()
)
def test_covariance_the_user_typed_is_accepted(prompt, call_input):
    assert model_scalar_call_violation(call_input, prompt) is None


def test_model_call_with_the_typed_covariance_gets_its_receipt(monkeypatch):
    call_input = _covariance_call([[1.0816, 0.1], [0.1, 0.25]])
    result = _drive(
        monkeypatch, _COVARIANCE_PROMPT, [_model_call(call_input)], allow_execution=True
    )

    assert len(result["_executed"]) == 1
    # Var = 1.0816 + 0.25 - 2 * 0.1 = 1.1316.
    assert "- Result: 5.64 ± 1.0637669." in result["reply"]
    (action,) = _scalar_actions(result)
    assert action["tool_result"]["uncertainty_model"]["kind"] == "covariance_matrix"


_UNTYPED_COVARIANCE = {
    "off_diagonal_not_typed": (
        _COVARIANCE_PROMPT,
        _covariance_call([[1.0816, 0.3], [0.3, 0.25]]),
    ),
    "asymmetric": (_COVARIANCE_PROMPT, _covariance_call([[1.0816, 0.1], [0.2, 0.25]])),
    "diagonal_not_typed": (
        _COVARIANCE_PROMPT,
        _covariance_call([[2.0, 0.1], [0.1, 0.25]]),
    ),
    "matrix_not_reordered_with_the_quantities": (
        _COVARIANCE_PROMPT,
        _covariance_call([[1.0816, 0.1], [0.1, 0.25]], swapped=True),
    ),
    "no_covariance_in_the_prompt": (
        "Compute the difference of A = 73.04 +/- 1.04 and B = 67.4 +/- 0.5."
        + _INDEPENDENT,
        _covariance_call([[1.0816, 0.1], [0.1, 0.25]]),
    ),
    "correlation_typed_but_covariance_sent": (
        "Compute the difference of A = 73.04 +/- 1.04 and B = 67.4 +/- 0.5 "
        "with correlation 0.3.",
        _covariance_call([[1.0816, 0.156], [0.156, 0.25]]),
    ),
    "covariance_the_user_rejected": (
        "Compute the difference of A = 73.04 +/- 1.04 and B = 67.4 +/- 0.5. "
        "Do not use the covariance 0.1; the inputs are independent.",
        _covariance_call([[1.0816, 0.1], [0.1, 0.25]]),
    ),
    "wrong_shape": (_COVARIANCE_PROMPT, _covariance_call([[1.0816, 0.1, 0.0], [0.1, 0.25, 0.0]])),
    "cell_is_text": (
        _COVARIANCE_PROMPT,
        _covariance_call([[1.0816, "0.1 (Riess 2022)"], [0.1, 0.25]]),
    ),
}


@pytest.mark.parametrize(
    ("prompt", "call_input"),
    _UNTYPED_COVARIANCE.values(),
    ids=_UNTYPED_COVARIANCE.keys(),
)
def test_covariance_the_user_did_not_type_is_refused(prompt, call_input):
    assert model_scalar_call_violation(call_input, prompt) is not None


def test_model_call_with_an_invented_covariance_never_executes(monkeypatch):
    invented = _covariance_call([[1.0816, 0.5], [0.5, 0.25]])
    result = _drive(
        monkeypatch,
        _COVARIANCE_PROMPT,
        [_model_call(invented), "The difference is 5.64 ± 0.58."],
        allow_execution=False,
    )

    assert result["reply"].startswith(
        "Deterministic verification abstained before calculation."
    )
    assert "0.58" not in result["reply"]
    assert _scalar_actions(result) == []
