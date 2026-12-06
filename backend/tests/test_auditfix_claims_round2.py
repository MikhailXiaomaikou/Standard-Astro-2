"""Round-1 red-team review of the claim-validator audit fixes (items 1-4, 8, 12, 16).

Every bypass below produced no claim (or no citation violation, or an
unredacted number) before the fix.  Each has a legitimate twin that must keep
passing, because a false block may only be fixed by better evidence binding.
"""
from __future__ import annotations

import re

import pytest

from app.services import claim_validator as cv
from app.services.claim_validator import (
    extract_claims,
    provenance_citation_violations,
    validate_claims,
)

_CHAIN = [
    {
        "tool": "run_cosmology_likelihood_chain",
        "result": {
            "parameters": {
                "H0": {"median": 67.4, "std": 0.5, "hdi_94": [66.5, 68.3]},
                "omegam": {"median": 0.315, "std": 0.007},
                "sigma8": {"median": 0.811, "std": 0.006},
                "w0": {"median": -0.84, "std": 0.06},
                "wa": {"median": -0.75, "std": 0.27},
                "rd": {"median": 147.09, "std": 0.26},
            },
            "tension": {"n_sigma": 4.2},
            "priors": {"H0": [60.0, 80.0]},
            "diagnostics": {"n_walkers": 32, "n_steps": 2000},
        },
    }
]


def _values(reply: str) -> list[tuple[str, float]]:
    return [(claim.label, claim.value) for claim in extract_claims(reply)]


def _has(reply: str, label: str, value: float) -> bool:
    return any(
        claim.label == label and claim.value == pytest.approx(value)
        for claim in extract_claims(reply)
    )


# ── Item 1: an unknown word inside the clause must not end the scan ──────────

_FAIL_CLOSED_PROSE = [
    ("definitely", "Observations imply that the Hubble constant is definitely 73.2.", "cosmology_h0", 73.2),
    ("exactly_after_at", "That reference puts the Hubble constant at exactly 71.4, mildly above Planck.", "cosmology_h0", 71.4),
    ("comes_out_at_exactly", "The fit is unverified; that said, the Hubble constant comes out at exactly 69.2.", "cosmology_h0", 69.2),
    ("held_at", "With the sound horizon fixed to 150.2 and the Hubble constant held at 73.04, the tension is severe.", "cosmology_h0", 73.04),
    ("fixed_to", "With the sound horizon fixed to 150.2 and the Hubble constant held at 73.04, the tension is severe.", "cosmology_rd", 150.2),
    ("exceeds", "The Hubble constant exceeds 73 and the matter density is below 0.30; dark energy has w above -0.9.", "cosmology_h0", 73.0),
    ("below", "The Hubble constant exceeds 73 and the matter density is below 0.30; dark energy has w above -0.9.", "cosmology_om0", 0.30),
    ("above", "The Hubble constant exceeds 73 and the matter density is below 0.30; dark energy has w above -0.9.", "cosmology_w", -0.9),
    ("turns_out_to_be", "Still, the dark energy equation of state turns out to be -0.83.", "cosmology_w", -0.83),
    ("in_fact", "The Hubble constant is, in fact, 73.04.", "cosmology_h0", 73.04),
    ("known_to_be", "The Hubble constant is known to be 73.04.", "cosmology_h0", 73.04),
    ("pinned_down_to", "The Hubble constant has been pinned down to 73.04.", "cosmology_h0", 73.04),
    ("should_be", "The Hubble constant should be 73.04.", "cosmology_h0", 73.04),
    ("apposition", "The Hubble constant, 73.04, is in tension with Planck.", "cosmology_h0", 73.04),
    ("after_colon", "The Hubble constant is high: SH0ES gets 73.04.", "cosmology_h0", 73.04),
    ("arrow_unicode", "H0 → 73.04", "cosmology_h0", 73.04),
    ("arrow_ascii", "H0 -> 73.04", "cosmology_h0", 73.04),
    ("em_dash", "H0 — 73.04", "cosmology_h0", 73.04),
    ("number_as_alias", "We get 73.04 as the Hubble constant.", "cosmology_h0", 73.04),
    ("value_obtained_for", "A value of 73.04 is obtained for H0.", "cosmology_h0", 73.04),
    ("fixed_at", "With H0 fixed at 73.04 the fit improves.", "cosmology_h0", 73.04),
    ("not_x_but_y", "The Hubble constant is not 67.4 but rather 73.04, as the distance ladder shows.", "cosmology_h0", 73.04),
    ("sd_significance", "The tension has a significance of 5.3 s.d.", "significance_sigma", 5.3),
]


@pytest.mark.parametrize(
    ("reply", "label", "value"),
    [case[1:] for case in _FAIL_CLOSED_PROSE],
    ids=[case[0] for case in _FAIL_CLOSED_PROSE],
)
def test_unknown_word_does_not_end_the_parameter_scan(reply, label, value):
    assert _has(reply, label, value), _values(reply)
    assert not validate_claims(reply, []).ok
    result = validate_claims(reply, _CHAIN)
    assert any(claim.value == pytest.approx(value) for claim in result.uncited)


def test_not_x_but_y_claims_y_and_still_checks_x():
    reply = "The Hubble constant is not 67.4 but rather 73.04, as the distance ladder shows."
    values = [value for _label, value in _values(reply)]
    assert 67.4 in values and 73.04 in values
    result = validate_claims(reply, _CHAIN)
    assert [claim.value for claim in result.uncited] == [73.04]
    reversed_reply = "The Hubble constant is not 73.04 but rather 67.4."
    assert [claim.value for claim in validate_claims(reversed_reply, _CHAIN).uncited] == [73.04]


@pytest.mark.parametrize(
    ("reply", "value"),
    [
        ("The result holds at the 99.99994% confidence level.", 99.99994),
        ("Dark energy makes up 68.5% of the energy budget and matter 31.5%.", 68.5),
        ("Dark energy makes up 68.5% of the energy budget and matter 31.5%.", 31.5),
    ],
)
def test_percentages_of_the_energy_budget_and_confidence_are_claims(reply, value):
    assert any(v == pytest.approx(value) for _label, v in _values(reply)), _values(reply)
    assert not validate_claims(reply, []).ok


@pytest.mark.parametrize(
    "reply",
    [
        "The Hubble constant is definitely 67.4 for this chain.",
        "The Hubble constant comes out at exactly 67.4.",
        "We get 67.4 as the Hubble constant.",
        "A value of 67.4 is obtained for H0.",
        "With the sound horizon held at 147.09, the Hubble constant turns out to be 67.4.",
        "The Hubble constant is not 66.5 but rather 67.4.",
        "The H0 prior is uniform between 60 and 80; the posterior median is 67.4.",
        "The tension has a significance of 4.2 s.d.",
        "Matter makes up 31.5% of the energy budget in this fit.",
        "The Hubble constant was sampled with 32 walkers and 2000 steps and is 67.4.",
        "The 68% and 95% credible intervals for H0 are shown in the figure.",
    ],
)
def test_fail_closed_scan_keeps_tool_supported_replies(reply):
    result = validate_claims(reply, _CHAIN)
    assert result.ok, [(claim.label, claim.value) for claim in result.uncited]


@pytest.mark.parametrize(
    "reply",
    [
        "The Hubble constant was sampled with 4 walkers and 2000 steps.",
        "The Hubble constant tension has been discussed since 2019.",
        "H0 is one of 6 free parameters in the baseline model.",
        "The Hubble constant is discussed in Section 3 and Figure 2.",
        "S8 results come from KiDS-1000 and DES Y3.",
        "H0 priors are described in step 2 of the plan.",
        "Planck 2018 and DESI 2024 both constrain the Hubble constant.",
        "Hubble constant measurements span 20 years of work.",
        "The Hubble constant is quoted at 68% and 95% confidence.",
        "I can fit H0 with 3 probes: BAO, supernovae and the CMB.",
        "The flat model fixes the curvature density to 0 and w to -1.",
        "S8 = σ8 (Ωm/0.3)^0.5 is the usual lensing amplitude.",
        "H0 is not determined by my tools.",
    ],
)
def test_fail_closed_scan_leaves_non_values_alone(reply):
    assert extract_claims(reply) == [], _values(reply)


@pytest.mark.parametrize(
    "reply",
    [
        "The matter density at z = 0.51 is not constrained by my tools.",
        "The dark energy equation of state at redshift 0.4 was not fitted.",
        "The H0 prior is uniform between 60 and 80.",
        "A Gaussian prior on H0 centred at 73.04 was not applied.",
    ],
)
def test_redshifts_and_prior_settings_are_not_parameter_values(reply):
    assert not any(label.startswith(("cosmology_", "param_")) for label, _value in _values(reply)), _values(reply)


def test_assertion_after_a_prior_cue_is_still_a_claim():
    reply = "The Hubble constant, given the flat prior, is definitely 73.04."
    assert _has(reply, "cosmology_h0", 73.04)


def test_list_of_names_with_unknown_word_still_binds_values():
    reply = "H0 and Ωm are definitely 73.04 and 0.334."
    assert _has(reply, "cosmology_h0", 73.04) and _has(reply, "cosmology_om0", 0.334)
    assert not validate_claims(reply, _CHAIN).ok
    assert validate_claims("H0 and Ωm are definitely 67.4 and 0.315.", _CHAIN).ok


# ── Item 2: every "number ± number" needs universe support ───────────────────

@pytest.mark.parametrize(
    ("reply", "central", "error"),
    [
        ("The local expansion rate is 73.04 ± 1.04.", 73.04, 1.04),
        ("Best fit: 73.04 ± 1.04 (68% CL).", 73.04, 1.04),
        ("The combined estimate is 0.334 ± 0.009.", 0.334, 0.009),
        ("| Local expansion rate | 73.04 ± 1.04 |", 73.04, 1.04),
        ("The combined estimate is 0.334 +/- 0.009.", 0.334, 0.009),
    ],
)
def test_unitless_plus_minus_pair_is_a_claim(reply, central, error):
    values = [value for _label, value in _values(reply)]
    assert central in values and error in values, _values(reply)
    assert not validate_claims(reply, []).ok
    uncited = {claim.value for claim in validate_claims(reply, _CHAIN).uncited}
    assert {central, error} <= uncited


def test_unitless_plus_minus_pair_from_a_tool_result_passes():
    assert validate_claims("The combined estimate is 0.315 ± 0.007.", _CHAIN).ok
    assert validate_claims("| Matter share | 0.315 ± 0.007 |", _CHAIN).ok
    typed = extract_claims("H0 = 67.4 ± 0.5")
    assert {claim.label for claim in typed} == {"cosmology_h0", "cosmology_h0_uncertainty"}
    assert validate_claims("H0 = 67.4 ± 0.5", _CHAIN).ok
    assert extract_claims("The tolerance is ±1% on every comparison.") == []


# ── Item 3: validate what the reader sees (code, links, emphasis) ────────────

_JSON_FENCE = '```json\n{"H0": 73.04, "Omega_m": 0.334, "tension_sigma": 5.0}\n```'
_VISIBLE_MARKUP = [
    ("json_fence_h0", _JSON_FENCE, "cosmology_h0", 73.04),
    ("json_fence_om", _JSON_FENCE, "cosmology_om0", 0.334),
    ("json_fence_sigma", _JSON_FENCE, "significance_sigma", 5.0),
    ("python_fence", "```python\nH0 = 73.04  # measured\n```", "cosmology_h0", 73.04),
    ("untagged_fence_json", '```\n{"H0": 73.04}\n```', "cosmology_h0", 73.04),
    ("yaml_fence", "```yaml\nw0: -0.83\nwa: -0.71\n```", "cosmology_w0", -0.83),
    ("preference_sigma", '```json\n{"w0": -0.83, "preference_sigma": 4.7}\n```', "significance_sigma", 4.7),
    ("inline_semicolon", "The Hubble constant is `73.04;`", "cosmology_h0", 73.04),
    ("inline_unit_aside", "The Hubble constant is `73.04 km/s/Mpc (SH0ES)`.", "cosmology_h0", 73.04),
    ("inline_braces", "The Hubble constant is `{73.04}`.", "cosmology_h0", 73.04),
    ("link_text", "The Hubble constant is [73.04](x).", "cosmology_h0", 73.04),
    ("link_text_url", "The Hubble constant is [73.04](https://example.org).", "cosmology_h0", 73.04),
    ("underscore_emphasis", "The Hubble constant is _73.04_.", "cosmology_h0", 73.04),
]


@pytest.mark.parametrize(
    ("reply", "label", "value"),
    [case[1:] for case in _VISIBLE_MARKUP],
    ids=[case[0] for case in _VISIBLE_MARKUP],
)
def test_numbers_inside_code_links_and_emphasis_are_validated(reply, label, value):
    assert _has(reply, label, value), _values(reply)
    assert not validate_claims(reply, []).ok
    assert not validate_claims(reply, _CHAIN).ok


def test_code_and_markup_with_tool_values_still_pass():
    assert validate_claims('```json\n{"H0": 67.4, "omegam": 0.315, "tension_sigma": 4.2}\n```', _CHAIN).ok
    assert validate_claims("```python\nH0 = 67.4  # chain median\n```", _CHAIN).ok
    assert validate_claims("The Hubble constant is [67.4](https://example.org) and `{67.4}`.", _CHAIN).ok
    assert validate_claims("The Hubble constant is _67.4_.", _CHAIN).ok


@pytest.mark.parametrize(
    "reply",
    [
        '```json\n{"limit": 24.0, "radius": 4.0, "max_rows": 70.0}\n```',
        "```python\ncosmo = FlatLambdaCDM(H0=70, Om0=0.3)\nprint(cosmo.age(0))\n```",
        "```python\nh = 6.62607015e-34  # Planck constant\nsteps = 2000\n```",
        "Run `SELECT TOP 1000 objID FROM PhotoObjAll` first.",
        "See the [dataset list](https://example.org/v2/list?page=3) for details.",
        "The key is `desi_dr2_bao` and the column is _z_eff_.",
    ],
)
def test_interface_code_and_plain_links_stay_non_claims(reply):
    assert extract_claims(reply) == [], _values(reply)


# ── Item 8: an ESS declared unreliable is not evidence ───────────────────────

def _unreliable_ess_chain() -> list[dict]:
    return [
        {
            "tool": "run_cosmology_likelihood_chain",
            "result": {
                "parameters": {"H0": {"median": 67.4, "std": 0.5}},
                "diagnostics": {
                    "ess_source": "emcee_autocorr_unreliable",
                    "ess_reliable": False,
                    "ess_estimate_unreliable": 412.3,
                    "autocorr_time_max": 37.5,
                    "proposal_draws": 6400,
                },
            },
        }
    ]


def test_unreliable_ess_estimate_is_not_in_the_numeric_universe():
    for reply in (
        "The chain reached an effective sample size of ESS = 412.3, so it is converged.",
        "Convergence is fine: ESS ≈ 412.3.",
    ):
        result = validate_claims(reply, _unreliable_ess_chain())
        assert not result.ok, reply
        assert [claim.value for claim in result.uncited] == [412.3]
    assert 412.3 not in set(cv._iter_numeric_values(_unreliable_ess_chain()))


def test_reliable_diagnostics_next_to_the_unreliable_ess_stay_claimable():
    tool_results = _unreliable_ess_chain()
    assert "ess_estimate_unreliable" in cv._NON_EVIDENCE_KEYS
    assert validate_claims("The fit gives H0 = 67.4 ± 0.5 km/s/Mpc.", tool_results).ok
    reliable = [{"tool": "run_cosmology_likelihood_chain", "result": {"diagnostics": {"proposal_ess": 412.3}}}]
    assert validate_claims("The chain reached ESS = 412.3.", reliable).ok


# ── Item 12: no unsupported number survives in a redacted draft ──────────────

_LABEL_RE = re.compile(r"\[unverified: [^\]]*\]")


def _shown(reply: str, tool_results: list | None = None) -> str:
    result = validate_claims(reply, tool_results or [])
    return _LABEL_RE.sub("", cv._redact_draft_for_display(reply, result))


@pytest.mark.parametrize(
    ("reply", "leaks"),
    [
        ("Option 73.04 beats option 67.9.", ("73.04", "67.9")),
        ("Case #73.04: the tension is large.", ("73.04",)),
        ("H0=73.04km/s/Mpc, Om=.334, w=-0.83", ("73.04", "334", "0.83")),
        ("The Hubble constant is [73.04](x) and Ωm is _0.334_.", ("73.04", "0.334")),
        ("H0 = 73,04 (decimal comma).", ("73", "04")),
        ("The best value is [73](x).", ("73",)),
        ("Section 73.04 lists the value.", ("73.04",)),
    ],
)
def test_draft_redaction_leaves_no_unsupported_number(reply, leaks):
    shown = _shown(reply)
    for token in leaks:
        assert token not in shown, (token, shown)


def test_draft_redaction_keeps_structure_and_supported_numbers():
    reply = (
        "1. Step 3 follows Section 3.2 and Table 2 (see Fig. 4, Eq. 12, Option 2, Case 1, ref [7]).\n"
        "2. DESI DR2 and NGC 4258 anchor the ladder; the chain gives H0 = 67.4 ± 0.5 at 68% CL.\n"
        "3. The matter share is _0.315_ and [67.4](https://example.org) is the median."
    )
    result = validate_claims(reply, _CHAIN)
    assert cv._redact_draft_for_display(reply, result) == reply


# ── Item 4: citation forms on a turn that retrieved nothing ──────────────────

_UNRETRIEVED_CITATIONS = [
    ("team", "The SH0ES team (2022) measured a high local expansion rate.", "SH0ES team (2022)"),
    ("and_collaborators", "Riess and collaborators (2022) measured a high local expansion rate.", "Riess and collaborators (2022)"),
    ("according_to_comma", "According to Riess, 2022, the local expansion rate is high.", "Riess, 2022"),
    ("plus_two_digit", "Riess+22 measured a high local expansion rate.", "Riess+22"),
    ("apostrophe_year", "Riess et al. '22 measured a high local expansion rate.", "Riess et al. '22"),
    ("upper_case", "RIESS ET AL. (2022) measured a high local expansion rate.", "RIESS ET AL. (2022)"),
    ("lower_case", "riess et al. (2022) measured a high local expansion rate.", "riess et al. (2022)"),
    ("possessive", "Riess's 2022 paper measured a high local expansion rate.", "Riess's 2022"),
    ("journal_reference", "As shown in ApJL 934, L7, the local expansion rate is high.", "ApJL 934, L7"),
    ("journal_reference_year", "As shown in ApJ 934 L7 (2022), the local expansion rate is high.", "ApJ 934 L7"),
    ("cue_in_other_clause", "Riess et al. (2022) measured a high local expansion rate, which LCDM cannot explain.", "Riess et al. (2022)"),
    ("cue_without_retrieval", "Riess et al. (2022) cannot be reconciled with the CMB value.", "Riess et al. (2022)"),
]


@pytest.mark.parametrize(
    ("reply", "match_text"),
    [case[1:] for case in _UNRETRIEVED_CITATIONS],
    ids=[case[0] for case in _UNRETRIEVED_CITATIONS],
)
def test_citation_form_is_flagged_when_nothing_was_retrieved(reply, match_text):
    violations = provenance_citation_violations(reply, [])
    assert any(match_text in violation.match_text for violation in violations), [
        (violation.kind, violation.match_text) for violation in violations
    ]
    # The flagged text must be locatable in the reply by the sentence filter.
    assert all(
        violation.kind == "invalid_arxiv_id" or violation.match_text.lower() in reply.lower()
        for violation in violations
    )


def test_bare_new_style_arxiv_id_is_flagged():
    violations = provenance_citation_violations("See 2112.04510 on the arXiv for the measurement.", [])
    assert [(v.kind, v.match_text) for v in violations] == [("invalid_arxiv_id", "arXiv:2112.04510")]
    old_style = provenance_citation_violations("See 1303.5076 on the arXiv.", [])
    assert [(v.kind, v.match_text) for v in old_style] == [("invalid_arxiv_id", "arXiv:1303.5076")]
    # A measured number shaped like an identifier is not a citation.
    measured = [{"tool": "run_python", "result": {"success": True, "variables": {"chi2": 2112.04510}}}]
    assert provenance_citation_violations("The fit gives chi2 = 2112.04510.", measured) == []
    assert provenance_citation_violations("The statistic is 2112.04510 here.", measured) == []


_RIESS_PAPER = [
    {
        "tool": "search_literature",
        "result": {
            "success": True,
            "papers": [{
                "title": "A Comprehensive Measurement of the Local Value of the Hubble Constant",
                "authors": ["Riess, A. G.", "Yuan, W."],
                "year": "2022",
                "bibcode": "2022ApJ...934L...7R",
            }],
        },
    }
]


@pytest.mark.parametrize(
    "reply",
    [case[1] for case in _UNRETRIEVED_CITATIONS if case[0] not in {"team"}],
    ids=[case[0] for case in _UNRETRIEVED_CITATIONS if case[0] not in {"team"}],
)
def test_citation_forms_pass_when_the_paper_was_retrieved(reply):
    assert provenance_citation_violations(reply, _RIESS_PAPER) == []


def test_retrieval_failure_statement_about_a_citation_stays_exempt():
    for reply in (
        "I could not verify Riess et al. (2022) because the literature search failed.",
        "Riess et al. (2022) was not verified by any tool this turn.",
        "The literature tool did not return Riess et al. (2022).",
    ):
        assert provenance_citation_violations(reply, []) == [], reply


# ── Item 16: registered dataset names and calendar phrases are not citations ─

@pytest.mark.parametrize(
    "reply",
    [
        "The registered cosmology datasets include DESI DR2 BAO (2025), Pantheon+ (2022) and the Planck 2018 compressed priors.",
        "Since 2019 the tension has been discussed widely.",
        "Until 2021 the BAO sample was smaller, and after 2024 it grew.",
        "ΛCDM (1998) became the standard model after the supernova results.",
        "The Planck 2018 compressed priors and the DESI 2024 BAO release (DR1) are both registered.",
    ],
)
def test_registered_dataset_names_and_calendar_phrases_are_not_citations(reply):
    assert provenance_citation_violations(reply, []) == []


@pytest.mark.parametrize(
    ("reply", "match_text"),
    [
        ("Planck 2018 found H0 = 67.4 km/s/Mpc.", "Planck 2018"),
        ("According to Planck (2018), the expansion rate is low.", "Planck (2018)"),
        ("DESI (2019) reported evolving dark energy.", "DESI (2019)"),
        ("Planck 2015 is the release used here.", "Planck 2015"),
        ("Riess et al. (2022) is the SH0ES reference.", "Riess et al. (2022)"),
        ("Riess 2022 is the SH0ES reference.", "Riess 2022"),
        ("Since Riess et al. (2022) the tension has grown.", "Riess et al. (2022)"),
    ],
)
def test_registry_binding_does_not_loosen_the_surname_year_rule(reply, match_text):
    violations = provenance_citation_violations(reply, [])
    assert any(violation.match_text == match_text for violation in violations), [
        (violation.kind, violation.match_text) for violation in violations
    ]


# ── Follow-ups found while re-running the reviewer's repro scripts ───────────

@pytest.mark.parametrize(
    ("reply", "label", "value"),
    [
        ("Hubble's constant is 73.04.", "cosmology_h0", 73.04),
        ("The local expansion rate comes out at 73.04.", "cosmology_h0", 73.04),
        ("The expansion rate today is 73.04 in the usual units.", "cosmology_h0", 73.04),
        ("H_0^{local} = 73.04", "cosmology_h0", 73.04),
        ("The Hubble constant is exactly 73.04 with an uncertainty near 1.04.", "cosmology_h0_uncertainty", 1.04),
        ("The Hubble constant is definitely 73 kilometers per second per megaparsec.", "cosmology_h0", 73.0),
        ("The Hubble constant is definitely 73 in all analyses.", "cosmology_h0", 73.0),
    ],
)
def test_alias_variants_and_prose_uncertainty_are_claims(reply, label, value):
    assert _has(reply, label, value), _values(reply)
    assert not validate_claims(reply, _CHAIN).ok


@pytest.mark.parametrize(
    "reply",
    [
        "H0 from the distance ladder uses Cepheids in 37 SN Ia hosts.",
        "The Hubble constant was measured by 5 independent teams over 20 years.",
        "BAO enters through D_M/r_d and D_H/r_d at 7 redshifts.",
        "The Hubble constant measured with 42 strongly lensed quasars is not available.",
    ],
)
def test_counted_things_are_not_parameter_values(reply):
    assert not any(label.startswith(("cosmology_", "param_")) for label, _value in _values(reply)), _values(reply)


def test_arxiv_identifier_variants_are_flagged():
    for reply in (
        "See arXiv:2112.​04510 for the measurement.",
        "See astro-ph/0603449 for WMAP.",
    ):
        kinds = [violation.kind for violation in provenance_citation_violations(reply, [])]
        assert kinds == ["invalid_arxiv_id"], (reply, kinds)


def test_journal_reference_needs_volume_and_page():
    # A year after the journal is not a volume/page pair.
    kinds = [v.kind for v in provenance_citation_violations("Riess et al. (ApJL, 2022) is cited.", [])]
    assert "unverified_journal_reference" not in kinds
    assert provenance_citation_violations("The Science 2 3 demo shows the Nature 12 34 layout.", []) == []
    nature = provenance_citation_violations("As shown in Nature 562, 545, the rate is high.", [])
    assert [v.kind for v in nature] == ["unverified_journal_reference"]
    supported = provenance_citation_violations(
        "Riess et al. 2022, ApJL, 934, L7 is the retrieved paper.", _RIESS_PAPER
    )
    assert supported == []
    wrong_page = provenance_citation_violations("As shown in ApJL 934, L9, the rate is high.", _RIESS_PAPER)
    assert [v.kind for v in wrong_page] == ["unverified_journal_reference"]


def test_registry_binding_covers_dataset_names_only():
    releases = cv._registered_dataset_releases()
    assert ("planck", "2018") in releases and ("desi", "2025") in releases
    # Round-2 review finding 1: a probe name is not a dataset name, and a
    # dataset pairs only with its own release year.
    assert ("pantheon+", "2022") in releases and ("pantheon", "2018") in releases
    assert ("bao", "2025") not in releases and ("pantheon", "2022") not in releases
    # Author surnames that appear in registry labels never become dataset names.
    for surname in ("riess", "freedman", "wong", "pesce", "moresco", "scolnic", "alam", "schoneberg", "brout"):
        assert not any(token == surname for token, _year in releases), surname
    # People are not datasets: "the SH0ES team (2022)" stays a citation.
    team = provenance_citation_violations("The SH0ES team (2022) is the source of the prior.", [])
    assert [v.match_text for v in team] == ["SH0ES team (2022)"]
    assert provenance_citation_violations("Pantheon+ 2022 is a registered supernova sample.", []) == []
