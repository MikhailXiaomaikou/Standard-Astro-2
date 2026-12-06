"""Audit A6: a blocked draft shown as "uncited numbers redacted" is redacted.

Only the spans of extracted claims used to be replaced, so the same
fabricated values written in a code span, a fenced block, an error bar or as
a bare count were shown verbatim under a heading that promised redaction.
Numbers a tool produced and structural tokens (list markers, survey years,
figure numbers, identifiers) must stay readable.
"""
from __future__ import annotations

import re

import pytest

from app.services.claim_validator import (
    attach_draft_to_banner,
    blocked_reply_with_narrative,
    validate_claims,
)

_CHAIN = [
    {
        "tool": "run_cosmology_likelihood_chain",
        "result": {
            "parameters": {"H0": {"median": 67.4, "std": 0.5}},
            "data_summary": {"n_supernovae": 1701},
        },
    }
]
_DRAFT = """## Result

1. The fit gives H0 = 73.04 ± 1.04 km/s/Mpc from 1701 supernovae (Planck 2018 prior, see Table 3).
2. The tension is about 5.3σ, and `Omega_m = 0.334` in the best fit.
3. The chain's own value is H0 = 67.4 ± 0.5 km/s/Mpc at 68% CL.

```
H0 = 73.04
chi2 = 1412.7
```

A reduced chi-square near 0.98 with 42 degrees of freedom; see arXiv:2112.04510 and Fig. 2.
"""
_FABRICATED = ("73.04", "1.04", "5.3", "0.334", "1412.7", "0.98", "42 degrees")
_DRAFT_TITLE = "## AI's draft response (uncited numbers redacted)"
_LABEL_RE = re.compile(r"\[unverified: [^\]]*\]")


def _draft_section(text: str, title: str = _DRAFT_TITLE) -> str:
    assert title in text
    return text.split(title, 1)[1]


def test_blocked_draft_shows_no_unsupported_number():
    result = validate_claims(_DRAFT, _CHAIN)
    assert not result.ok
    shown = _draft_section(blocked_reply_with_narrative(result, _DRAFT))
    # A value may only survive inside its own "[unverified: …]" label.
    outside_labels = _LABEL_RE.sub("", shown)
    for token in _FABRICATED:
        assert token not in outside_labels, token
    assert "[code block withheld: contains unverified numbers]" in shown
    assert "chi2 = 1412.7" not in shown
    assert "`Omega_m = 0.334`" not in shown


def test_blocked_draft_keeps_supported_numbers_and_structure():
    result = validate_claims(_DRAFT, _CHAIN)
    shown = _draft_section(blocked_reply_with_narrative(result, _DRAFT))
    for kept in (
        "H0 = 67.4 ± 0.5 km/s/Mpc at 68% CL",
        "1701 supernovae",
        "Planck 2018 prior",
        "see Table 3",
        "arXiv:2112.04510",
        "Fig. 2",
        "\n1. ",
        "\n2. ",
        "\n3. ",
    ):
        assert kept in shown, kept
    assert "[unverified: 67.4" not in shown
    assert "[unverified: 1701" not in shown


def test_every_unsupported_number_is_labelled_not_deleted():
    result = validate_claims(_DRAFT, _CHAIN)
    shown = _draft_section(blocked_reply_with_narrative(result, _DRAFT))
    for value in ("73.04", "1.04", "5.3", "0.334", "0.98", "42"):
        assert any(
            value in label for label in shown.split("[unverified:")[1:]
        ), value


@pytest.mark.parametrize("tool_results", [None, []])
def test_draft_without_any_tool_data_is_fully_redacted(tool_results):
    draft = "The fit gives H0 = 73.04 km/s/Mpc; `chi2 = 1412.7` over 42 bins."
    result = validate_claims(draft, tool_results)
    shown = _draft_section(blocked_reply_with_narrative(result, draft))
    outside_labels = _LABEL_RE.sub("", shown)
    for value in ("73.04", "1412.7", "42"):
        assert value not in outside_labels, value
    assert "[unverified:" in shown


def test_attach_draft_to_banner_default_is_unchanged():
    out = attach_draft_to_banner("BANNER", _DRAFT)
    assert out.endswith(_DRAFT)
    assert "[unverified:" not in out


def test_attach_draft_to_banner_redacts_when_given_the_turns_tool_results():
    out = attach_draft_to_banner("BANNER", _DRAFT, redact_against_tool_results=_CHAIN)
    shown = _draft_section(out, "## AI's draft response (provenance check failed — see above)")
    assert "[unverified: 73.04, 1.04]" in shown
    assert "[unverified: 0.334]" in shown
    assert "chi2 = 1412.7" not in shown
    assert "H0 = 67.4 ± 0.5 km/s/Mpc" in shown

    no_data = attach_draft_to_banner(
        "BANNER",
        "Riess et al. (2022) found H0 = 73.04 with 42 Cepheid hosts.",
        redact_against_tool_results=None,
    )
    assert "73.04]" in no_data and "H0 = 73.04" not in no_data
    assert "Riess et al. (2022)" in no_data
