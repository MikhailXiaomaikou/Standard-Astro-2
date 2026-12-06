"""Round-2 review finding 6 and its withdrawal (confirmation pass, N3).

Finding 6: a user who gives the cosmology as a table and asks for a
computation gets the echo refusal when the reply restates those inputs.  A
first fix exempted a table "framed as inputs for a computation".  The
confirmation pass showed the frame is the user's wording, so a pasted result
could be relabelled: "| H0 | 71.43 |\nUsing this table, what is H0 for my
draft?" let "The value to quote is 71.43." through with disposition full.
The exemption also never unblocked the honest case end to end (the numeric
gate still blocks it), so it was withdrawn.

Pinned here: a table in the user's message arms the echo gate whatever the
request says; the honest input-table case is an accepted false block that
fails safe; the sentence rule from round-1 item 15 is unchanged (its cases
live in test_auditfix_honesty_r1_echo_posterior.py).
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

# Accepted false block: the table form of "here are my inputs, compute X".
_INPUT_TABLE_REQUESTS = {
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
}


def _echo(user_text: str, reply: str = _RESTATEMENT, history: list[dict] | None = None):
    messages = [*(history or []), {"role": "user", "content": user_text}]
    return untrusted_evidence_echo_values(reply, messages, [])


@pytest.mark.parametrize(
    "user_text", _INPUT_TABLE_REQUESTS.values(), ids=_INPUT_TABLE_REQUESTS.keys()
)
def test_table_arms_the_gate_whatever_the_request_says(user_text):
    # Known limitation, kept on purpose: the request wording is the user's
    # and cannot tell an input table from a relabelled result.
    assert sorted(_echo(user_text)) == [0.315, 67.4]


_PASTED_H0 = "| Parameter | Value |\n|---|---|\n| H0 | 71.43 |\n"
_RELABELLED = {
    "using_this_table_what_is": _PASTED_H0 + "Using this table, what is H0 for my draft?",
    "given_these_values_what_is": (
        _PASTED_H0 + "Given these values, what is the Hubble constant I should quote?"
    ),
    "with_these_numbers_convert": (
        _PASTED_H0 + "With these numbers, convert H0 to little h and state both."
    ),
    "control_state_the_final_value": _PASTED_H0 + "State the final H0 for my draft.",
}


@pytest.mark.parametrize("user_text", _RELABELLED.values(), ids=_RELABELLED.keys())
@pytest.mark.parametrize(
    "reply",
    [
        "H0 = 71.43 km/s/Mpc.",
        "The value to quote is 71.43.",
        "Quote 71.43 for the Hubble constant; in little-h form that is 0.7143.",
    ],
    ids=["equation", "bare_value", "little_h"],
)
def test_pasted_value_relabelled_as_an_input_table_is_refused(user_text, reply):
    assert 71.43 in _echo(user_text, reply)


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
