"""Round-2 red-team review of the claim validator (findings 1, 3, 4 and the
character-reference case).

Finding 1: a registered dataset name with its release year exempted any
sentence whose verb was not on a short deny-list.  Two narrower rules
followed (a per-sentence allow-list, then a block-wide listing rule) and the
reviewer broke both: confirmation pass N1 with a line break and planning
vocabulary, the final check with sentences built only from listing words
("The Planck 2018 cosmology is the DESI DR2 (2025) cosmology.").  The
exemption is therefore removed.  A dataset name with a year is an
author-year mention like any other.

ACCEPTED false blocks of that decision, pinned below so the trade-off stays
visible: a plain listing of registered releases (round-1 review item 16) and
planning prose that names one (finding 3) are flagged in a zero-tool turn.
Both fail safe.
"""
from __future__ import annotations

import pytest

from app.services import claim_validator as cv
from app.services.claim_validator import (
    extract_claims,
    provenance_citation_violations,
    validate_claims,
)

# ── Finding 1: an attribution may not ride on a registered dataset name ──────

_REGISTRY_RIDING_ATTRIBUTIONS = [
    "DESI (2025) has ruled out a cosmological constant.",
    "DESI 2025 strongly prefers evolving dark energy over LCDM.",
    "Planck 2018 clearly established that the universe is spatially flat.",
    "Planck (2018) puts the Hubble constant well below the local value.",
    "As Planck (2020) demonstrated, the lensing anomaly is gone.",
    "Planck (2020), Section 7.3, rules out early dark energy.",
    "SH0ES (2022) is a five sigma discrepancy with Planck (2018).",
    "Pantheon+ 2022 alone excludes w = -1.",
    "The tension was resolved in Union (2023).",
    "KiDS (2021) confirms a low clustering amplitude, in conflict with Planck (2020).",
    "BOSS (2017) has the sound horizon scale wrong, per DESI (2025).",
    "In Cosmology (2020) the authors argue the tension is systematic.",
    "Project (2020) and Commander (2018) both discuss this.",
    "TRGB 2019 says the local rate is lower than SH0ES 2022 says.",
    "Unity (2023) also supports this conclusion.",
    "ACT (2024) now disfavours early dark energy.",
    "Per Planck 2019, the optical depth is anomalously low.",
    "The Planck 2018 paper states that neutrinos are massless.",
    # End-to-end forms of the same review.
    "KiDS (2021) confirms a low clustering amplitude compared with Planck (2020).",
    "Planck (2020), Section 7.3, discusses early dark energy and concludes it does not help.",
    # The exemption is decided by the whole sentence, not by the mention.
    "Planck's 2018 analysis found H0 = 67.4 and is available as planck2018_compressed.",
    "The DESI collaboration (2025) release rules out a cosmological constant.",
    "KiDS (2021), which confirms a low clustering amplitude, is registered.",
    "DESI DR2 BAO (2025) is registered, and it shows that dark energy evolves.",
    "Planck 2018 is registered; it measured a low expansion rate.",
    "See the Planck 2018 paper.",
    # Confirmation pass N1: the line break is not a sentence boundary.
    "Planck (2018)\nputs the Hubble constant well below the local value.",
    "**Planck (2018)**\nThe Hubble constant is well below the local value.",
    "- Planck (2018)\n  - neutrinos are massless\n  - the universe is spatially flat",
    "Planck 2018 is registered.\nIt puts the Hubble constant well below the local value.",
    # N1: verdicts built from planning vocabulary.
    "Planck 2018 and DESI DR2 (2025) do not fit together.",
    "The Planck 2018 cosmology is not a fit to the DESI DR2 (2025) data.",
    "The DESI DR2 (2025) results do not fit against Planck 2018.",
    "The DESI DR2 (2025) result is a four to five step from the Planck 2018 result.",
    # N1: a word shaped like a tool name is not a tool name.
    "Planck (2018) fit_gives_a_hubble_constant_far_below_the_local_value.",
    "Planck 2018 is registered as run_shows_a_low_hubble_constant.",
    # A mention with no registry predicate around it is an ordinary citation.
    "## Planck (2018)",
    "**Planck (2018)**",
    "- Planck (2018)",
    "Planck 2018 and DESI (2025).",
    # Negation, comparison and numbers are not listing vocabulary.
    "Planck 2018 is not registered with DESI (2025).",
    "Planck 2018 is registered and 5 sigma from DESI (2025).",
    "Planck 2018 is available. | H0 | low |",
    # Final check L1, L2 and (a): statements built only from listing words.
    "Registered datasets: Planck 2018 and DESI DR2 (2025). The Planck 2018 cosmology is the DESI DR2 (2025) cosmology.",
    "The Planck 2018 cosmology is also the cosmology of the registered DESI DR2 (2025) data.",
    "The DESI DR2 BAO (2025) release includes 2025 datasets and the Planck 2018 release includes 2018.",
    "The Planck 2018 analysis includes the DESI DR2 BAO (2025) data.",
    "Planck 2018 is registered. The DESI DR2 (2025) data is in the Planck 2018 cosmology.",
]


@pytest.mark.parametrize("reply", _REGISTRY_RIDING_ATTRIBUTIONS)
def test_attribution_riding_on_a_registered_dataset_name_is_flagged(reply):
    violations = provenance_citation_violations(reply, [])
    assert any(v.kind == "suspicious_author_year" for v in violations), reply
    # The sentence filter must be able to find what was flagged.
    assert all(v.match_text in reply for v in violations if v.kind == "suspicious_author_year")


# ── ACCEPTED false blocks: listings and planning prose are flagged ───────────

# Round-1 review item 16.  These listings are honest, and they are flagged
# because no rule that let them through survived review.
_REGISTRY_LISTING_STATEMENTS = [
    ("The registered cosmology datasets include DESI DR2 BAO (2025), Pantheon+ (2022) and the Planck 2018 compressed priors.", "Planck 2018"),
    ("The Planck 2018 compressed priors and the DESI 2024 BAO release (DR1) are both registered.", "Planck 2018"),
    ("Pantheon+ 2022 is a registered supernova sample.", "Pantheon+ 2022"),
    ("Planck 2018 is available as planck2018_compressed.", "Planck 2018"),
    ("- **DESI DR2 BAO (2025)**: registered as `desi_dr2_bao`.", "BAO (2025)"),
    ("The following datasets are registered:\n- DESI DR2 BAO (2025)\n- Pantheon+ 2022\n- Planck 2018 compressed priors", "Pantheon+ 2022"),
    ("Planck 2018 is available as planck2018_compressed.\n\nI have not run any tool this turn.", "Planck 2018"),
    ("DESI (2024) and DESI (2025) are registered.", "DESI (2025)"),
    ("Pantheon (2018) and Pantheon+ 2022 are both listed.", "Pantheon (2018)"),
]


@pytest.mark.parametrize(("reply", "match_text"), _REGISTRY_LISTING_STATEMENTS)
def test_listing_a_registered_release_is_flagged(reply, match_text):
    violations = provenance_citation_violations(reply, [])
    assert match_text in [v.match_text for v in violations if v.kind == "suspicious_author_year"]


def test_registry_tool_output_does_not_vouch_for_a_dataset_mention():
    # Only paper-level tools vouch for an author-year mention.  A registry
    # listing returned this turn does not, as at fa69389: in a tool turn the
    # mention is annotated, not withheld.
    registry = [{
        "tool": "list_cosmology_datasets",
        "result": {"success": True, "datasets": [
            {"key": "planck2018_compressed", "display_name": "Planck 2018 compressed priors"},
            {"key": "desi_dr2_bao", "display_name": "DESI DR2 BAO (2025)"},
        ]},
    }]
    reply = "The registered datasets include DESI DR2 BAO (2025) and the Planck 2018 compressed priors."
    flagged = [v.match_text for v in provenance_citation_violations(reply, registry)]
    assert flagged == ["BAO (2025)", "Planck 2018"]


def test_release_qualifier_before_the_year_is_not_citation_shaped():
    # "DR2 (2025)": the digit ends the surname pattern, at fa69389 as well.
    assert provenance_citation_violations("Both DESI DR1 (2024) and DESI DR2 (2025) are registered.", []) == []


# Finding 3: planning prose around a registered release.  The possessive and
# "collaboration" shapes were not citation candidates at fa69389, so these
# sentences passed there; "must not be combined" passed at 3bb62b4.
_ACCEPTED_FALSE_BLOCKS = [
    ("You could compare against DESI's 2024 results by running the chain on desi_dr1_bao.", "DESI's 2024"),
    ("Planck's 2018 analysis is available here as the compressed likelihood planck2018_compressed.", "Planck's 2018"),
    ("I can load DESI's 2025 measurement table if you ask for desi_dr2_bao.", "DESI's 2025"),
    ("The DESI collaboration (2025) release is registered as desi_dr2_bao.", "DESI collaboration (2025)"),
    ("The Pantheon+ 2022 compilation and the DES 5-year (2024) sample must not be combined.", "Pantheon+ 2022"),
    ("I can run the chain on Planck 2018 and DESI DR2 BAO (2025) together.", "Planck 2018"),
]


@pytest.mark.parametrize(("reply", "match_text"), _ACCEPTED_FALSE_BLOCKS)
def test_planning_prose_around_a_registered_release_is_flagged(reply, match_text):
    violations = provenance_citation_violations(reply, [])
    assert match_text in [v.match_text for v in violations]


@pytest.mark.parametrize(
    ("reply", "match_text"),
    [
        ("Planck 2019 is registered.", "Planck 2019"),
        ("Planck (2020) is registered.", "Planck (2020)"),
        ("DESI (2023) is registered.", "DESI (2023)"),
        ("TRGB (2022) is registered.", "TRGB (2022)"),
        ("Cosmology (2020) is registered.", "Cosmology (2020)"),
        ("Project (2020) is listed.", "Project (2020)"),
        ("Commander (2018) is available.", "Commander (2018)"),
        ("BAO (2025) is registered.", "BAO (2025)"),
        ("Unity (2023) is registered.", "Unity (2023)"),
        ("Union (2023) is registered.", "Union (2023)"),
        ("DESI DR2 BAO (2024) is registered.", "BAO (2024)"),
    ],
)
def test_a_name_with_a_year_is_a_mention_whatever_the_name(reply, match_text):
    violations = provenance_citation_violations(reply, [])
    assert [v.match_text for v in violations] == [match_text]


def test_no_registry_exemption_is_left_in_the_validator():
    # Guard against the exemption coming back under another name.
    for name in dir(cv):
        assert "registered_dataset" not in name.lower() and "registry_listing" not in name.lower(), name


# ── Finding 4: six-digit article numbers against a returned bibcode ──────────
# Source note.  ADS help page "The ADS Data"
# (https://www.adsabs.harvard.edu/abs_doc/help_pages/data.html): for Physical
# Review articles with six-digit article IDs the first two digits (the issue
# number) become a lower-case letter in the 14th column of the bibcode
# (01 = a, 02 = b, ...) and the remaining four digits fill the page field.
#   * DES Year 3 3x2pt: Phys. Rev. D 105, 023520
#     (DOI 10.1103/PhysRevD.105.023520), bibcode 2022PhRvD.105b3520A.
#     Independently sourced pair.
#   * DES Year 1 3x2pt: Phys. Rev. D 98, 043526 -> 2018PhRvD..98d3526A.
#     Derived from the rule above (04 = d), not independently sourced.
#   * Control: Riess et al., ApJL 934, L7 -> 2022ApJ...934L...7R.

_LITERATURE = [
    {
        "tool": "search_literature",
        "input": {"query": "DES 3x2pt"},
        "result": {
            "success": True,
            "__tool_status__": "COMPLETED",
            "results": [
                {"bibcode": "2022PhRvD.105b3520A", "title": "Dark Energy Survey Year 3 results", "first_author": "Abbott, T. M. C.", "year": 2022},
                {"bibcode": "2018PhRvD..98d3526A", "title": "Dark Energy Survey year 1 results", "first_author": "Abbott, T. M. C.", "year": 2018},
                {"bibcode": "2022ApJ...934L...7R", "title": "A Comprehensive Measurement of the Local Value of the Hubble Constant", "first_author": "Riess, Adam G.", "year": 2022},
            ],
        },
    }
]


@pytest.mark.parametrize(
    "reply",
    [
        "The search returned the DES Y3 paper, Phys. Rev. D 105, 023520.",
        "The search returned the DES Y1 paper (PRD 98, 043526).",
        "The search returned ApJL 934, L7.",
    ],
)
def test_journal_reference_of_a_returned_bibcode_is_supported(reply):
    assert provenance_citation_violations(reply, _LITERATURE) == []


@pytest.mark.parametrize(
    "reply",
    [
        "The search returned Phys. Rev. D 105, 023521.",  # another article
        "The search returned Phys. Rev. D 105, 033520.",  # another issue (03 = c)
        "The search returned Phys. Rev. D 104, 023520.",  # another volume
        "The search returned PRD 98, 043527.",
        "The search returned Phys. Rev. Lett. 105, 023520.",  # another journal
        "The search returned ApJL 934, L9.",
    ],
)
def test_journal_reference_that_differs_from_every_returned_bibcode_is_flagged(reply):
    kinds = [v.kind for v in provenance_citation_violations(reply, _LITERATURE)]
    assert kinds == ["unverified_journal_reference"], reply


def test_article_number_is_not_supported_without_a_returned_bibcode():
    kinds = [
        v.kind
        for v in provenance_citation_violations("See Phys. Rev. D 105, 023520 for the analysis.", [])
    ]
    assert kinds == ["unverified_journal_reference"]


# ── Character references: validate what a Markdown viewer would render ───────

_CHAIN = [
    {
        "tool": "run_cosmology_likelihood_chain",
        "result": {
            "parameters": {
                "H0": {"median": 67.4, "std": 0.5},
                "omegam": {"median": 0.315, "std": 0.007},
            },
        },
    }
]


def _values(reply: str) -> list[tuple[str, float]]:
    return [(claim.label, claim.value) for claim in extract_claims(reply)]


@pytest.mark.parametrize(
    ("reply", "label", "value"),
    [
        (
            "The Hubble constant is &#55;&#51;.&#48;&#52; and the matter density is &#48;.&#51;&#49;&#53;.",
            "cosmology_h0",
            73.04,
        ),
        (
            "The Hubble constant is &#55;&#51;.&#48;&#52; and the matter density is &#48;.&#51;&#49;&#53;.",
            "cosmology_om0",
            0.315,
        ),
        ("The Hubble constant is &#x37;&#x33;.&#x30;&#x34;.", "cosmology_h0", 73.04),
        ("The Hubble constant is 73&period;04.", "cosmology_h0", 73.04),
        ("H&#8320; &equals; 73.04", "cosmology_h0", 73.04),
    ],
)
def test_character_references_are_decoded_before_claim_extraction(reply, label, value):
    assert any(
        found_label == label and found == pytest.approx(value) for found_label, found in _values(reply)
    ), _values(reply)
    assert not validate_claims(reply, []).ok
    assert not validate_claims(reply, _CHAIN).ok


def test_character_reference_spelling_of_a_tool_value_stays_claimable():
    assert validate_claims("The Hubble constant is &#54;&#55;.&#52;.", _CHAIN).ok


def test_character_reference_number_does_not_survive_draft_redaction():
    reply = "The Hubble constant is &#55;&#51;.&#48;&#52; in this draft."
    redacted = cv._redact_draft_for_display(reply, validate_claims(reply, []))
    assert "&#55;" not in redacted and "&#51;" not in redacted
    assert "[unverified:" in redacted


@pytest.mark.parametrize(
    ("reply", "claims", "ok_with_chain", "ok_without_tools"),
    [
        (
            "H0 = 67.4 &amp; Omega_m = 0.315 are the chain medians.",
            [("cosmology_h0", 67.4), ("cosmology_om0", 0.315)],
            True,
            False,
        ),
        ("The fit requires chi2 &lt; 20 &amp;&amp; H0 &gt; 60.", [], True, True),
        ("Use <b>H0</b> &amp; friends: H0 = 67.4 &lt; 70.", [("cosmology_h0", 67.4)], True, False),
    ],
)
def test_markup_escapes_validate_as_before(reply, claims, ok_with_chain, ok_without_tools):
    # "&amp;", "&lt;" and "&gt;" escape markup characters and are never part
    # of a number.  The expected values are the validator's output for these
    # replies before character references were decoded.
    assert _values(reply) == claims
    assert validate_claims(reply, _CHAIN).ok is ok_with_chain
    assert validate_claims(reply, []).ok is ok_without_tools
    transformed, _bmap = cv._transform_for_claims(reply)
    assert "&amp;" in transformed
