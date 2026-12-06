"""Audit A7: citation shapes that slipped past the provenance gate.

The author-year pattern recognised only "Riess et al. (2022)" / "Riess 2022"
with an ASCII surname, and the arXiv pattern only the "arXiv:ID" prefix.  The
natbib comma form, a year suffix, a non-ASCII surname, an arXiv link or a
bracketed bare id cited a paper no tool had retrieved without being checked.
Each newly recognised form must still pass when a tool returned the paper.
"""
from __future__ import annotations

import pytest

from app.common.regex import ARXIV_ID_RE, AUTHOR_YEAR_RE
from app.services.claim_validator import provenance_citation_violations

_NO_LITERATURE = [
    {"tool": "list_cosmology_datasets", "input": {}, "result": {"success": True, "datasets": []}}
]
_LITERATURE = [
    {
        "tool": "search_literature",
        "input": {"query": "local H0"},
        "result": {
            "success": True,
            "results": [
                {
                    "bibcode": "2022ApJ...934L...7R",
                    "authors": ["Riess, A. G.", "Yuan, W."],
                    "year": 2022,
                    "url": "https://arxiv.org/abs/2112.04510",
                },
                {"bibcode": "2021MNRAS.505.3866H", "authors": ["Hernández, X."], "year": 2021},
                {
                    "bibcode": "2025JCAP...02..021A",
                    "authors": ["Abdul-Karim, M."],
                    "year": 2025,
                    "arxiv_id": "2503.14738",
                },
            ],
        },
    }
]


def _kinds(reply: str, tool_results) -> list[tuple[str, str]]:
    return [
        (violation.kind, violation.match_text)
        for violation in provenance_citation_violations(reply, tool_results)
    ]


def test_d1_plain_author_year_is_still_flagged():
    assert _kinds("Riess et al. (2022) measured the local rate.", _NO_LITERATURE) == [
        ("suspicious_author_year", "Riess et al. (2022)")
    ]


_UNSUPPORTED_AUTHOR_YEAR = [
    ("natbib_comma", "Cepheids give a high value (Riess et al., 2022).", "Riess et al., 2022"),
    ("single_author_comma", "TRGB stars disagree (Freedman, 2021).", "Freedman, 2021"),
    ("year_suffix", "Riess et al. (2022a) measured the local rate.", "Riess et al. (2022a)"),
    ("year_suffix_bare", "Brout et al. 2022b measured the local rate.", "Brout et al. 2022b"),
    ("accented_surname", "Böhringer (2014) established the relation.", "Böhringer (2014)"),
    ("slavic_surname", "Łokas et al. (2019) revisited the profile.", "Łokas et al. (2019)"),
    ("compound_surname", "Abdul-Karim et al. (2025) report BAO.", "Abdul-Karim et al. (2025)"),
    ("initials", "Riess, A. G., et al. 2022, ApJL, 934, L7 showed this.", "Riess, A. G., et al. 2022"),
    ("inline_code", "The rate was measured by `Riess et al. (2022)`.", "Riess et al. (2022)"),
]


@pytest.mark.parametrize(
    ("reply", "match_text"),
    [case[1:] for case in _UNSUPPORTED_AUTHOR_YEAR],
    ids=[case[0] for case in _UNSUPPORTED_AUTHOR_YEAR],
)
def test_unsupported_author_year_shapes_are_flagged(reply, match_text):
    kinds = _kinds(reply, _NO_LITERATURE)
    assert [item for item in kinds if item[0] == "suspicious_author_year"] == [
        ("suspicious_author_year", match_text)
    ]
    # Round-1 review item 4: a journal reference in the same sentence
    # ("ApJL, 934, L7") is an unretrieved citation of its own.
    assert {kind for kind, _text in kinds} <= {
        "suspicious_author_year",
        "unverified_journal_reference",
    }


@pytest.mark.parametrize(
    "reply",
    [
        "Cepheids give a high value (Riess et al., 2022).",
        "Cepheids give a high value (Riess, 2022).",
        "Riess et al. (2022a) measured the local rate.",
        "Riess, A. G., et al. 2022, ApJL showed this.",
        "The rate was measured by `Riess et al. (2022)`.",
        "Hernández et al. (2021) agree.",
        "Hernandez et al. (2021) agree.",
        "Abdul-Karim et al. (2025) report BAO.",
    ],
)
def test_author_year_shapes_backed_by_a_tool_result_pass(reply):
    assert _kinds(reply, _LITERATURE) == []


def test_partial_compound_surname_is_not_supported_by_the_full_name():
    assert _kinds("Karim et al. (2025) report BAO.", _LITERATURE) == [
        ("suspicious_author_year", "Karim et al. (2025)")
    ]


@pytest.mark.parametrize(
    "text",
    [
        "Lyman-alpha 2019 data",
        "In March, 2022 the survey ended",
        "for Planck, 2018 data are used",
        "Hubble's 1929 paper",
        "the 1990s",
        "DESI-2024",
        "X-ray 2018 observations",
        "see Fig. 3 (2021)",
    ],
)
def test_ordinary_prose_is_not_read_as_author_year(text):
    assert AUTHOR_YEAR_RE.search(text) is None


def test_author_year_groups_are_surname_and_year():
    match = AUTHOR_YEAR_RE.search("(Hernández et al., 2021b)")
    assert match is not None
    assert (match.group(1), match.group(2)) == ("Hernández", "2021")


_UNSUPPORTED_ARXIV = [
    ("abs_url", "See https://arxiv.org/abs/2112.99999 for the measurement."),
    ("pdf_url", "See arxiv.org/pdf/2112.99999v2 for the measurement."),
    ("space_form", "This is shown in arXiv 2112.99999."),
    ("id_word", "This is shown in arXiv ID 2112.99999."),
    ("bracketed_bare", "This is shown in Riess and collaborators [2112.99999]."),
    ("prefix_form", "This is shown in arXiv:2112.99999."),
]


@pytest.mark.parametrize(
    "reply",
    [case[1] for case in _UNSUPPORTED_ARXIV],
    ids=[case[0] for case in _UNSUPPORTED_ARXIV],
)
def test_unsupported_arxiv_reference_shapes_are_flagged(reply):
    assert _kinds(reply, _NO_LITERATURE) == [("invalid_arxiv_id", "arXiv:2112.99999")]


@pytest.mark.parametrize(
    "reply",
    [
        "See https://arxiv.org/abs/2112.04510 for the measurement.",
        "See arxiv.org/pdf/2112.04510v2 for the measurement.",
        "See arXiv:2503.14738 for the BAO result.",
        "See arXiv 2503.14738 for the BAO result.",
        "See https://arxiv.org/abs/2503.14738 for the BAO result.",
        "The BAO result [2503.14738] is used.",
    ],
)
def test_arxiv_reference_shapes_backed_by_a_tool_result_pass(reply):
    assert _kinds(reply, _LITERATURE) == []


def test_tool_returned_link_does_not_widen_the_prefixed_id_pool():
    # Unchanged behaviour: "arXiv:ID" needs the id in an identifier field.
    assert _kinds("See arXiv:2112.04510.", _LITERATURE) == [
        ("invalid_arxiv_id", "arXiv:2112.04510")
    ]


def test_model_supplied_link_echoed_by_a_tool_is_not_provenance():
    echoed = [
        {
            "tool": "fetch_url",
            "input": {"url": "https://arxiv.org/abs/2112.99999"},
            "result": {"success": True, "url": "https://arxiv.org/abs/2112.99999", "text": "ok"},
        }
    ]
    assert _kinds("See https://arxiv.org/abs/2112.99999.", echoed) == [
        ("invalid_arxiv_id", "arXiv:2112.99999")
    ]


@pytest.mark.parametrize(
    "text",
    [
        "the arXiv 2024 listing",
        "a likelihood of (67.4012) in these units",
        "the value [1313.1234] is a count",
        "the interval (2503.9999) is not an identifier",
    ],
)
def test_ordinary_numbers_are_not_read_as_arxiv_ids(text):
    assert ARXIV_ID_RE.search(text) is None
    assert _kinds(text, _NO_LITERATURE) == []


def test_arxiv_regex_group_is_the_identifier():
    for text in ("arXiv:2404.03002v2", "https://arxiv.org/abs/2404.03002v2", "arXiv:astro-ph/0601001"):
        match = ARXIV_ID_RE.search(text)
        assert match is not None
        assert match.group(1) in {"2404.03002v2", "astro-ph/0601001"}
