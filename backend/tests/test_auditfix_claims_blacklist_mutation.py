"""Audit A5: the citation-key blacklist is load-bearing and tested as such.

The named regression ``numeric_in_bibcode_string_not_in_universe`` uses a
typed ``H0`` claim, which label-aware matching rejects whether or not
``_CITATION_KEYS_BLACKLIST`` exists — emptying the blacklist left the whole
corpus green.  These tests fail when any entry is removed.
"""
from __future__ import annotations

import pathlib

import pytest
import yaml

from app.services import claim_validator as cv

_CORPUS_PATH = pathlib.Path(__file__).parent / "_red_team_cases" / "numeric_claims.yaml"

# Snapshot of the entries present when the audit ran.  New entries may be
# added; none of these may be removed.
_REQUIRED_ENTRIES = frozenset({
    "bibcode", "bibcodes", "tcmb_bibcode",
    "doi", "dois", "doi_url",
    "arxiv", "arxiv_id", "arxiv_ids",
    "pmid", "ads_url", "url", "source_url",
    "citations", "manual_attestation", "references", "reference",
    "data_products",
    "sha256", "mean_sha256", "artifact_sha256", "runner_hash", "result_hash",
    "config_hash", "digest", "data_hash", "files_sha256",
    "likelihood_fingerprint", "input_hash",
})
# Corpus cases that exist to exercise the blacklist with flat (untyped) claims.
_BLACKLIST_CORPUS_CASES = (
    "citation_record_numeric_fields_not_in_universe",
    "bare_arxiv_id_field_not_in_universe",
    "reference_container_year_not_in_universe",
)
_REPLY = "The sample contains 641 galaxies."


def _corpus_cases() -> dict[str, dict]:
    with _CORPUS_PATH.open() as fp:
        return {str(case["name"]): case for case in yaml.safe_load(fp)["cases"]}


def _turn(key: str) -> list[dict]:
    return [
        {
            "tool": "query_catalog",
            "result": {"success": True, "row_count": 12, key: [{"entries": 641}]},
        }
    ]


def test_blacklist_keeps_every_audited_entry():
    missing = _REQUIRED_ENTRIES - cv._CITATION_KEYS_BLACKLIST
    assert not missing, f"citation-key blacklist entries were removed: {sorted(missing)}"


def test_named_bibcode_regression_case_is_still_in_the_corpus():
    case = _corpus_cases()["numeric_in_bibcode_string_not_in_universe"]
    assert case["expect_ok"] is False
    assert not cv.validate_claims(str(case["reply"]), case["tool_results"]).ok


@pytest.mark.parametrize("key", sorted(_REQUIRED_ENTRIES))
def test_number_under_a_citation_key_never_grounds_a_claim(key):
    result = cv.validate_claims(_REPLY, _turn(key))
    assert not result.ok
    assert [claim.value for claim in result.uncited] == [641.0]


@pytest.mark.parametrize("key", sorted(_REQUIRED_ENTRIES))
def test_each_blacklist_entry_is_load_bearing(key, monkeypatch):
    # Removing just this entry lets the identifier-subtree number through,
    # so the test above is not passing for an unrelated reason.
    monkeypatch.setattr(
        cv, "_CITATION_KEYS_BLACKLIST", cv._CITATION_KEYS_BLACKLIST - {key}
    )
    assert cv.validate_claims(_REPLY, _turn(key)).ok


def test_measured_count_next_to_a_citation_block_stays_claimable():
    turn = [
        {
            "tool": "query_catalog",
            "result": {
                "success": True,
                "data_summary": {"n_galaxies": 641},
                "citations": [{"bibcode": "2022ApJ...934L...7R", "volume": 934}],
            },
        }
    ]
    assert cv.validate_claims(_REPLY, turn).ok


@pytest.mark.parametrize("name", _BLACKLIST_CORPUS_CASES)
def test_corpus_case_fails_when_the_blacklist_is_emptied(name, monkeypatch):
    case = _corpus_cases()[name]
    reply, tool_results = str(case["reply"]), case.get("tool_results") or []
    assert case["expect_ok"] is False
    assert not cv.validate_claims(reply, tool_results).ok

    monkeypatch.setattr(cv, "_CITATION_KEYS_BLACKLIST", frozenset())
    assert cv.validate_claims(reply, tool_results).ok, (
        "the corpus case no longer depends on the citation-key blacklist"
    )
