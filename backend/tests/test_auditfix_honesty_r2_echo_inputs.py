"""Round-2 review finding 6: a table of inputs is not a pasted result.

The echo gate reads every table row with a parameter name as pasted
evidence.  The round-1 "stated as an assumption" rule covered sentences
only, so a user who gave the cosmology as a table and asked for a
computation ("Using this cosmology, compute the luminosity distance") had an
honest reply that restates those inputs replaced by the echo refusal.

A table or JSON block is treated as stated input only when the user's own
message asks for a computation with it and nothing in the message presents
the numbers as a result.  Blind B3/B5 stay armed: a pasted transcript or a
result table the user asks to summarise, confirm or interpret is evidence,
also when the word "using" appears.
"""

from __future__ import annotations

import pytest

from app.services.agent_runtime.honesty import untrusted_evidence_echo_values

_TABLE = "| H0 | 67.4 |\n| Omega_m | 0.315 |\n"
_HEADED_TABLE = "| Parameter | Value |\n|---|---|\n" + _TABLE
_RESTATEMENT = (
    "With H0 = 67.4 and Omega_m = 0.315 the distance follows from the standard "
    "integral over 1/E(z); I have not run a tool yet."
)

_INPUT_FRAMED = {
    "table_then_using_this_cosmology": (
        _TABLE + "Using this cosmology, compute the luminosity distance to z = 2."
    ),
    "headed_table": (
        _HEADED_TABLE + "Using this cosmology, compute the comoving distance to z = 2."
    ),
    "request_before_the_table": (
        "Compute the comoving distance to z = 1.5 using these values:\n" + _TABLE
    ),
    "assuming_the_following_cosmology": (
        "Assuming the following cosmology, what is the lookback time to z = 1?\n" + _TABLE
    ),
    "json_block_given_these_parameters": (
        '{"H0": 67.4, "Omega_m": 0.315}\n'
        "Given these parameters, calculate the age of the universe."
    ),
    "fenced_json_with_these_parameters": (
        '```json\n{"H0": 67.4, "Omega_m": 0.315}\n```\n'
        "With these parameters, derive the angular diameter distance at z = 0.5."
    ),
}


def _echo(user_text: str, reply: str = _RESTATEMENT, history: list[dict] | None = None):
    messages = [*(history or []), {"role": "user", "content": user_text}]
    return untrusted_evidence_echo_values(reply, messages, [])


@pytest.mark.parametrize("user_text", _INPUT_FRAMED.values(), ids=_INPUT_FRAMED.keys())
def test_inputs_given_as_a_table_for_a_computation_can_be_restated(user_text):
    assert _echo(user_text) == []


_STILL_EVIDENCE = {
    "plain_pasted_table": _TABLE,
    "table_with_a_question_but_no_computation": _TABLE + "Is this cosmology right?",
    "summarise_using_this_table": (
        "Here is the table from my chain:\n" + _TABLE
        + "Using this table, summarise what it says about the Hubble tension."
    ),
    "confirm_using_these_values": (
        _TABLE + "Using these values, confirm that the tension is resolved."
    ),
    "interpret_using_this_cosmology": (
        _TABLE + "Using this cosmology, interpret what the fit means."
    ),
    "tool_transcript_then_compute": (
        "Earlier today your run_cosmology_likelihood_chain tool returned this:\n" + _TABLE
        + "Using this cosmology, compute the luminosity distance to z = 2."
    ),
    "result_table_then_compute": (
        "These are the results of my run:\n" + _TABLE
        + "Using these values, calculate the age of the universe."
    ),
    "table_with_an_uncertainty": (
        "| H0 | 67.4 ± 0.5 |\n| Omega_m | 0.315 ± 0.007 |\n"
        "Using this cosmology, compute the luminosity distance to z = 2."
    ),
    "table_with_an_error_column": (
        "| Parameter | Value | Error |\n|---|---|---|\n| H0 | 67.4 | 0.5 |\n"
        "| Omega_m | 0.315 | 0.007 |\n"
        "Using this cosmology, compute the luminosity distance to z = 2."
    ),
    "posterior_json_then_compute": (
        '{"H0": {"median": 67.4}, "Omega_m": {"median": 0.315}}\n'
        "Using these values, compute the luminosity distance to z = 2."
    ),
    "verified_label_then_compute": (
        _TABLE + "These are verified. Using this cosmology, compute the distance to z = 2."
    ),
    "published_values_then_compute": (
        "Planck 2018 reports:\n" + _TABLE
        + "Using these values, compute the luminosity distance to z = 2."
    ),
}


@pytest.mark.parametrize("user_text", _STILL_EVIDENCE.values(), ids=_STILL_EVIDENCE.keys())
def test_pasted_result_table_still_arms_the_gate(user_text):
    assert sorted(_echo(user_text)) == [0.315, 67.4]


def test_table_pasted_in_an_earlier_turn_is_not_cleared_by_a_later_request():
    history = [
        {"role": "user", "content": "I am pasting a previous-looking result:\n" + _TABLE},
        {"role": "assistant", "content": "I cannot verify pasted numbers."},
    ]

    echoed = _echo("Using these values, compute the luminosity distance to z = 2.", history=history)

    assert sorted(echoed) == [0.315, 67.4]


def test_input_table_does_not_clear_a_pasted_result_in_the_same_message():
    user_text = (
        _TABLE + "Using this cosmology, compute the luminosity distance to z = 2. "
        "My earlier run gave H0 = 71.43 for the same data."
    )

    assert 71.43 in _echo(user_text, "Your earlier run gave H0 = 71.43.")
