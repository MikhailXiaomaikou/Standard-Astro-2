"""Fact-check source binding must not depend on how an arXiv id is written.

The shared ``ARXIV_ID_RE`` was widened so that arXiv links and
"arXiv 2404.03002" are recognised as citations. ``verify_research_facts``
compared the whole matched text with the tool payload, so a paper that a tool
did return was reported as unsupported whenever the reply and the payload used
different spellings of the same identifier. The binding is by identifier; the
rule that tool inputs and failed results never support a source is unchanged.
"""

from __future__ import annotations

import pytest

from app.services.research_program import verify_research_facts

_PAPER = "2404.03002"


def _literature_result(text: str) -> dict:
    return {
        "tool": "search_literature",
        "input": {"query": "DESI BAO"},
        "result": {
            "success": True,
            "__tool_status__": "OK",
            "papers": [{"title": "DESI 2024 VI", "reference": text}],
        },
    }


def _source_claims(reply: str, tool_results: list[dict]) -> list[dict]:
    report = verify_research_facts(tool_results=tool_results, final_reply=reply)
    return [claim for claim in report["claims"] if claim["kind"] == "source"]


@pytest.mark.parametrize(
    ("reply_form", "payload_form"),
    [
        (f"arXiv {_PAPER}", f"arXiv:{_PAPER}"),
        (f"https://arxiv.org/abs/{_PAPER}", f"arXiv:{_PAPER}"),
        (f"arXiv:{_PAPER}", f"https://arxiv.org/abs/{_PAPER}"),
        (f"arXiv:{_PAPER}", f"arXiv:{_PAPER}v2"),
        (f"arXiv:{_PAPER}v3", f"arXiv: {_PAPER}"),
        (f"arxiv.org/pdf/{_PAPER}", f"arXiv:{_PAPER}"),
    ],
)
def test_returned_paper_is_verified_in_any_spelling(reply_form: str, payload_form: str) -> None:
    claims = _source_claims(
        f"This analysis builds on {reply_form}.",
        [_literature_result(payload_form)],
    )

    assert claims, "the arXiv reference should be picked up as a source claim"
    assert [claim["status"] for claim in claims] == ["verified"]
    assert claims[0]["evidence_ids"], "a verified source names its evidence"


@pytest.mark.parametrize(
    "reply_form",
    [
        "arXiv:2512.34567",
        "arXiv 2512.34567",
        "https://arxiv.org/abs/2512.34567",
    ],
)
def test_paper_that_no_tool_returned_stays_unsupported(reply_form: str) -> None:
    claims = _source_claims(
        f"This analysis builds on {reply_form}.",
        [_literature_result(f"arXiv:{_PAPER}")],
    )

    assert claims
    assert all(claim["status"] == "unsupported" for claim in claims)
    assert all(claim["evidence_ids"] == [] for claim in claims)


def test_identifier_that_only_shares_digits_is_not_supported() -> None:
    """A longer or shorter identifier is a different paper."""

    claims = _source_claims(
        "This analysis builds on arXiv:2404.0300.",
        [_literature_result(f"arXiv:{_PAPER}")],
    )

    assert claims
    assert all(claim["status"] == "unsupported" for claim in claims)


@pytest.mark.parametrize(
    "reply_form",
    ["arXiv:2512.34567", "arXiv 2512.34567", "https://arxiv.org/abs/2512.34567"],
)
def test_identifier_seen_only_as_a_tool_input_is_not_verified(reply_form: str) -> None:
    claims = _source_claims(
        f"This analysis builds on {reply_form}.",
        [
            {
                "tool": "mine_paper_tools",
                "input": {"arxiv_id": "2512.34567", "url": "https://arxiv.org/abs/2512.34567"},
                "result": {
                    "success": False,
                    "__tool_status__": "FAILED",
                    "__do_not_claim__": True,
                    "error": "arXiv:2512.34567 was not found",
                },
            }
        ],
    )

    assert claims
    assert all(claim["status"] != "verified" for claim in claims)


def test_checked_sources_list_each_paper_once() -> None:
    report = verify_research_facts(
        tool_results=[
            _literature_result(f"arXiv:{_PAPER}"),
            _literature_result(f"https://arxiv.org/abs/{_PAPER}v2"),
        ],
        final_reply=f"This analysis builds on arXiv:{_PAPER}.",
    )

    assert report["checked_sources"]["arxiv_ids"] == [f"arxiv:{_PAPER}"]
