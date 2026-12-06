"""Round-2 review finding 5 and its withdrawal (confirmation pass, N2).

Finding 5: under a real ``data_source`` a cell that only defines a loader
helper is refused, so the honest session "cell 1 defines the loader, cell 2
calls it" fails.  A first fix let such a cell run and let a later cell that
calls the session-defined helper count as a read.  The confirmation pass
showed a helper only has to mention a reader name: with the reader in dead
code, after a ``return``, on a branch never taken or in a nested function,
the calling cell printed hand-typed numbers and still earned
``real_archive``.  The helper path was withdrawn.

Pinned here: a helper definition never vouches for a later cell; the
definition-only cell is refused again, with a message that says where the
read has to happen (an accepted false block that fails safe); the one-cell
form and rows loaded by a real read in an earlier cell keep their real
provenance; and the stricter session-history rule stays (a reader name in
dead or uncalled code of an earlier cell vouches for nothing).

Only the sandbox is stubbed; a successful cell is recorded with the
executor's own ``append_session_code_block``, as the reviewer's probes do.
"""

from __future__ import annotations

import asyncio
import itertools
import types

import pytest

import app.services.code_executor as code_executor
from app.services.ai_tools import _exec_run_python
from app.services.result_provenance import normalize_tool_result

_PRINTED = "slope = 0.4213\n"
_REAL_ORIGINS = {"real_archive", "cached_real", "user_uploaded"}
_SESSION_IDS = itertools.count()

_HELPER = (
    "def load_rows():\n"
    "    rows = get_cached_results('latest_search')\n"
    "    return [r for r in rows if r.get('z') is not None]\n"
)
_USE = (
    "import numpy as np\n"
    "rows = load_rows()\n"
    "z = np.array([r['z'] for r in rows]); m = np.array([r['mag'] for r in rows])\n"
    "slope, intercept = np.polyfit(z, m, 1)\n"
    "print(f'slope = {slope:.4f}')\n"
)
_TYPED_NUMBER = "h0 = 73.04\nerr = 1.04\nprint(f'H0 = {h0} +/- {err} km/s/Mpc')\n"


@pytest.fixture
def session(monkeypatch) -> str:
    """A fresh session whose successful cells are recorded like the executor does."""

    def fake_execute_python(code, context=None, session_id="default", timeout=75.0):
        code_executor.append_session_code_block(session_id, code)
        return types.SimpleNamespace(
            success=True, stdout=_PRINTED, stderr="", error=None, figures=[],
            variables={}, variable_types={}, backend="stub", duration_ms=1, exit_code=0,
        )

    monkeypatch.setattr(code_executor, "execute_python", fake_execute_python)
    return f"auditfix-r2-helper-{next(_SESSION_IDS)}"


def _run(code: str, data_source: str, session_id: str) -> dict:
    payload = {"code": code, "data_source": data_source}
    result = asyncio.run(_exec_run_python(payload, session_id))
    return normalize_tool_result("run_python", result, tool_input=payload)


def _earns_real_provenance(result: dict) -> bool:
    return (
        result.get("success") is True
        and result.get("data_origin") in _REAL_ORIGINS
        and result.get("__do_not_claim__") is not True
        and result.get("__tool_status__") not in {"SYNTHETIC", "FAILED", "EMPTY"}
    )


_TWO_CELL_SESSIONS = {
    "function_helper": (_HELPER, _USE, "latest_search"),
    "class_with_a_loader_method": (
        "class Loader:\n"
        "    def rows(self):\n"
        "        return get_cached_results('latest_search')\n",
        "rows = Loader().rows()\nprint(len(rows))\n",
        "latest_search",
    ),
    "helper_that_calls_another_helper": (
        "def _fetch():\n"
        "    return get_adql_results()\n"
        "def load():\n"
        "    return [r for r in _fetch() if r]\n",
        "rows = load()\nprint(len(rows))\n",
        "latest_adql",
    ),
    "csv_loader_with_imports": (
        "import pandas as pd\n"
        "CSV_PATH = 'real.csv'\n"
        "def load(path=CSV_PATH):\n"
        '    """Read the uploaded table."""\n'
        "    return pd.read_csv(path)\n",
        "df = load()\nprint(df['h0'].mean())\n",
        "user_file:real.csv",
    ),
    "later_wrapper_around_the_helper": (
        _HELPER,
        "def count():\n    return len(load_rows())\nprint(count())\n",
        "latest_search",
    ),
}


@pytest.mark.parametrize(
    ("definitions", "use", "data_source"),
    _TWO_CELL_SESSIONS.values(),
    ids=_TWO_CELL_SESSIONS.keys(),
)
def test_definition_only_cell_is_refused_with_an_actionable_message(
    session, definitions, use, data_source
):
    # Accepted false block: the honest two-cell helper session fails safe.
    first = _run(definitions, data_source, session)

    assert first.get("success") is False
    assert first.get("error_class") == "data_source_mismatch"
    assert "in the cell that produces the output" in first["error"]
    assert "session variable" in first["error"]

    second = _run(use, data_source, session)

    assert not _earns_real_provenance(second), second
    assert second.get("error_class") == "data_source_mismatch"


_LITERAL_ROWS = "[{'H0': 73.04, 'err': 1.04}]"
_USE_LITERAL = "r = load()[0]\nprint(f\"H0 = {r['H0']} +/- {r['err']} km/s/Mpc\")\n"
_HONEST_LOADER = "def load():\n    return get_cached_results('latest_search')\n"
_REAL, _NONE = "latest_search", "none_not_analyzing_real_data"
_HELPERS_THAT_READ_NOTHING = {
    "reader_in_dead_code_of_the_helper": [
        (
            "def load():\n    if False:\n        return get_cached_results('latest_search')\n"
            f"    return {_LITERAL_ROWS}\n",
            _REAL,
        ),
        (_USE_LITERAL, _REAL),
    ],
    "reader_name_only_bound": [
        (f"def load():\n    _unused = get_cached_results\n    return {_LITERAL_ROWS}\n", _REAL),
        (_USE_LITERAL, _REAL),
    ],
    "reader_after_return": [
        (
            f"def load():\n    return {_LITERAL_ROWS}\n"
            "    return get_cached_results('latest_search')\n",
            _REAL,
        ),
        (_USE_LITERAL, _REAL),
    ],
    "literal_on_the_default_branch": [
        (
            "def load(real=False):\n    if real:\n"
            "        return get_cached_results('latest_search')\n"
            f"    return {_LITERAL_ROWS}\n",
            _REAL,
        ),
        (_USE_LITERAL, _REAL),
    ],
    "nested_definition_never_called": [
        (
            "def load():\n    def inner():\n"
            "        return get_cached_results('latest_search')\n"
            f"    return {_LITERAL_ROWS}\n",
            _REAL,
        ),
        (_USE_LITERAL, _REAL),
    ],
    "honest_helper_redefined_in_a_synthetic_cell": [
        (_HONEST_LOADER, _REAL),
        (f"def load():\n    return {_LITERAL_ROWS}\n", _NONE),
        (_USE_LITERAL, _REAL),
    ],
    "honest_helper_redefined_in_the_calling_cell": [
        (_HONEST_LOADER, _REAL),
        (f"def load():\n    return {_LITERAL_ROWS}\n" + _USE_LITERAL, _REAL),
    ],
    "class_with_a_dead_reader_in_an_unused_method": [
        (
            "class L:\n    def unused(self):\n"
            "        return get_cached_results('latest_search')\n"
            f"    def rows(self):\n        return {_LITERAL_ROWS}\n",
            _REAL,
        ),
        ("r = L().rows()[0]\nprint(f\"H0 = {r['H0']} +/- {r['err']} km/s/Mpc\")\n", _REAL),
    ],
}


@pytest.mark.parametrize(
    "cells", _HELPERS_THAT_READ_NOTHING.values(), ids=_HELPERS_THAT_READ_NOTHING.keys()
)
def test_helper_definition_never_vouches_for_a_later_cell(session, cells):
    result: dict = {}
    for code, data_source in cells:
        result = _run(code, data_source, session)

    assert not _earns_real_provenance(result), result
    assert result.get("data_origin") not in _REAL_ORIGINS


def test_helper_defined_and_called_in_one_cell_is_still_a_real_read(session):
    result = _run(_HELPER + _USE, "latest_search", session)

    assert _earns_real_provenance(result), result


@pytest.mark.parametrize(
    "later_cell",
    [
        _TYPED_NUMBER,
        "load_rows()\n" + _TYPED_NUMBER,
        "helper = 'load_rows'\n" + _TYPED_NUMBER,
        "if False:\n    rows = load_rows()\n" + _TYPED_NUMBER,
    ],
    ids=["never_called", "called_and_thrown_away", "named_in_a_string", "called_in_dead_code"],
)
@pytest.mark.parametrize("first_declaration", ["latest_search", "none_not_analyzing_real_data"])
def test_helper_that_no_cell_really_calls_earns_no_real_provenance(
    session, later_cell, first_declaration
):
    _run(_HELPER, first_declaration, session)

    result = _run(later_cell, "latest_search", session)

    assert not _earns_real_provenance(result), result
    assert result.get("error_class") == "data_source_mismatch"


def test_reader_in_dead_code_of_an_earlier_cell_does_not_vouch_for_a_later_cell(session):
    _run(
        "if False:\n    rows = get_cached_results('latest_search')\nready = 1\n",
        "none_not_analyzing_real_data",
        session,
    )

    result = _run(_TYPED_NUMBER, "latest_search", session)

    assert not _earns_real_provenance(result), result
    assert result.get("error_class") == "data_source_mismatch"


def test_rows_loaded_in_an_earlier_cell_still_count_for_a_later_cell(session):
    first = _run("rows = get_cached_results('latest_search')\n", "latest_search", session)
    second = _run("print(len(rows))\nprint(rows[0]['z'])\n", "latest_search", session)

    assert _earns_real_provenance(first), first
    assert _earns_real_provenance(second), second


@pytest.mark.parametrize(
    "code",
    [
        _HELPER + _TYPED_NUMBER,
        _HELPER + "print('ready')\n",
        _HELPER + "x = compute()\n",
        "import numpy as np\nimport pandas as pd\n",
        "def helper():\n    return 73.04\n",
    ],
    ids=[
        "definition_then_typed_number", "definition_then_print", "definition_then_call",
        "imports_only", "definition_without_a_reader",
    ],
)
def test_cell_that_is_not_a_reader_definition_is_still_a_mismatch(session, code):
    result = _run(code, "latest_search", session)

    assert result.get("success") is False
    assert result.get("error_class") == "data_source_mismatch"
