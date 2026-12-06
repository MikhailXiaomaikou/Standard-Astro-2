"""Audit fix B6 (run_python): the ``data_source`` declaration is enforced.

Before the fix ``_VALID_DATA_SOURCES`` was never consulted.  Any made-up
label (``"real_gaia_data"``, ``"FITS:..."``) skipped the reader check and the
SYNTHETIC banner, so hard-coded or generated numbers ran as if they were real
data; ``fits:`` / ``user_file:`` / ``cached:`` declarations were "free-form"
and needed no matching reader in the code.  These tests pin the rejection of
unknown declarations, the reader requirement for prefixed forms, the
fail-closed detector error path, and that valid declarations still run.
"""

from __future__ import annotations

import asyncio

import pytest

from app.services import ai_tools
from app.services.ai_tools import _exec_run_python

_NO_READER_CODE = "import numpy as np\nprint(np.mean([67.4, 73.0, 69.8]))"


def _run(code: str, data_source: str | None, session: str = "default") -> dict:
    payload = {"code": code}
    if data_source is not None:
        payload["data_source"] = data_source
    return asyncio.run(_exec_run_python(payload, session))


@pytest.mark.parametrize(
    "data_source",
    [
        "real_gaia_data",
        "observations",
        "LATEST_ADQL",
        "latest_adql,latest_search",
        "FITS:/data/obs.fits",
        "User_File:obs.csv",
        "Cached:some_key",
        "fits:",
        "user_file:   ",
        "file:/etc/passwd",
    ],
)
def test_unknown_data_source_declaration_is_rejected(data_source):
    response = _run(_NO_READER_CODE, data_source)

    assert response["success"] is False
    assert response["error_class"] == "invalid_data_source"
    assert response["__do_not_claim__"] is True
    assert response["__tool_status__"] == "FAILED"
    assert "output" not in response
    assert "stdout" not in response


def test_unknown_declaration_that_names_a_live_cache_key_gets_a_hint():
    ai_tools.store_search_results("auditfix_live_key", [{"x": 1.0}])

    response = _run("rows = get_cached_results('auditfix_live_key')", "auditfix_live_key")

    assert response["error_class"] == "invalid_data_source"
    assert "cached:auditfix_live_key" in response["error"]


def test_empty_cached_key_keeps_its_dedicated_error():
    assert _run(_NO_READER_CODE, "cached:")["error_class"] == "cached_key_not_found"


@pytest.mark.parametrize(
    "data_source",
    ["fits:/data/obs.fits", "user_file:obs.csv"],
)
def test_prefixed_declaration_needs_a_matching_reader(data_source):
    response = _run(_NO_READER_CODE, data_source)

    assert response["success"] is False
    assert response["error_class"] == "data_source_mismatch"


def test_cached_declaration_needs_a_cache_reader():
    ai_tools.store_search_results("auditfix_cached_reader", [{"x": 1.0}, {"x": 2.0}])

    response = _run(_NO_READER_CODE, "cached:auditfix_cached_reader")

    assert response["success"] is False
    assert response["error_class"] == "data_source_mismatch"


_CONTRACT_REJECTIONS = {
    "invalid_data_source",
    "data_source_mismatch",
    "synthetic_declared_as_real",
    "incorrect_synthetic_declaration",
    "cached_key_not_found",
}


@pytest.mark.parametrize(
    ("code", "data_source"),
    [
        ("rows = get_adql_results()\nprint(len(rows))", "latest_adql"),
        ("rows = get_search_results()\nprint(len(rows))", "latest_search"),
        (
            "import pandas as pd\ndf = pd.read_csv('my_data.csv')\nprint(len(df))",
            "user_file:my_data.csv",
        ),
        (
            "from astropy.io import fits\nhdul = fits.open('obs.fits')\nprint(len(hdul))",
            "fits:obs.fits",
        ),
        ("import pandas as pd\ndf = pd.read_csv('my_data.csv')\nprint(len(df))", None),
    ],
    ids=["latest_adql", "latest_search", "user_file", "fits", "auto_inferred_user_file"],
)
def test_valid_declarations_pass_the_contract_layer(code, data_source):
    # The sandbox may still fail (no such file / empty cache); the contract
    # layer must not be what rejects the call.
    response = _run(code, data_source)
    assert response.get("error_class") not in _CONTRACT_REJECTIONS, response


def test_cached_declaration_with_reader_passes_the_contract_layer():
    ai_tools.store_search_results("auditfix_cached_ok", [{"x": 1.0}, {"x": 2.0}])

    response = _run(
        "rows = get_cached_results('auditfix_cached_ok')\nprint(len(rows))",
        "cached:auditfix_cached_ok",
    )

    assert response.get("error_class") not in _CONTRACT_REJECTIONS, response


def test_declared_synthetic_still_runs_with_the_synthetic_banner():
    response = _run(
        "import numpy as np\nvals = np.random.randn(100)\nprint(vals.mean())",
        "none_not_analyzing_real_data",
    )

    assert response.get("error_class") not in _CONTRACT_REJECTIONS
    assert response.get("data_origin") == "synthetic"
    assert response.get("__do_not_claim__") is True


def test_detector_failure_taints_the_result_instead_of_passing_it(monkeypatch):
    from app.services import synthetic_code_detector

    def _boom(_code):
        raise RuntimeError("detector unavailable")

    monkeypatch.setattr(synthetic_code_detector, "analyze", _boom)

    response = _run("rows = get_adql_results()\nprint(len(rows))", "latest_adql")

    assert response.get("data_origin") == "synthetic"
    assert response.get("__do_not_claim__") is True
    assert response.get("__synthetic_detected__") is True
