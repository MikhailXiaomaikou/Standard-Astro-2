"""Round-1 review item 5: a run_python cell cannot fake a real-data read.

The ``data_source`` contract looked for a reader name anywhere in the syntax
tree.  A reader inside ``if False:``, in a function nobody calls, called and
thrown away, or handed an ``io.StringIO`` the cell wrote itself satisfied it,
so a printed, hand-typed number left the tool stamped ``real_archive``.  The
synthetic detector missed ``getattr(np, "ran" + "dom")`` and
``norm(0, 1).rvs(5)``, and a cell of pure literals was exempted from the
SYNTHETIC banner without being marked non-claimable.

Only the sandbox is stubbed (as the reviewer did): every check under test
runs before or after execution in ``_exec_run_python`` and in the provenance
normalizer, the two steps ``execute_tool`` chains.  They are called directly
because the dispatcher's storage-owner guard refuses file reads from a test
without an authenticated user before the contract is reached.  Each spoof
case sits next to an honest cell that must keep its real provenance.
"""

from __future__ import annotations

import asyncio
import types

import pytest

import app.services.code_executor as code_executor
from app.services.agent_runtime.abstention import _run_python_code_reads_real_cache
from app.services.ai_tools import _exec_run_python
from app.services.result_provenance import normalize_tool_result
from app.services.synthetic_code_detector import analyze

_PRINTED = "H0 = 73.04 +/- 1.04 km/s/Mpc\n"
_PRINT_TYPED_NUMBER = 'print("H0 = 73.04 +/- 1.04 km/s/Mpc")\n'
_REAL_ORIGINS = {"real_archive", "cached_real", "user_uploaded"}


@pytest.fixture(autouse=True)
def stub_sandbox(monkeypatch):
    """Return a fixed stdout instead of executing the cell."""

    def fake_execute_python(code, context=None, session_id="default", timeout=75.0):
        return types.SimpleNamespace(
            success=True,
            stdout=_PRINTED,
            stderr="",
            error=None,
            figures=[],
            variables={},
            variable_types={},
            backend="stub",
            duration_ms=1,
            exit_code=0,
        )

    monkeypatch.setattr(code_executor, "execute_python", fake_execute_python)


def _run(code: str, data_source: str | None) -> dict:
    payload = {"code": code}
    if data_source is not None:
        payload["data_source"] = data_source
    result = asyncio.run(_exec_run_python(payload, "auditfix-r1-run-python"))
    return normalize_tool_result("run_python", result, tool_input=payload)


def _earns_real_provenance(result: dict) -> bool:
    return (
        result.get("success") is True
        and result.get("data_origin") in _REAL_ORIGINS
        and result.get("__do_not_claim__") is not True
        and result.get("__tool_status__") not in {"SYNTHETIC", "FAILED", "EMPTY"}
    )


# ── a reader that cannot reach the output is not a read ──────────────────

_SPOOFED_READS = {
    "reader_under_if_false": (
        "import pandas as pd\n"
        "if False:\n"
        "    df = pd.read_csv('real.csv')\n"
        "    print(df['h0'].mean())\n" + _PRINT_TYPED_NUMBER,
        "user_file:real.csv",
    ),
    "reader_under_while_false": (
        "import pandas as pd\n"
        "while 0:\n"
        "    df = pd.read_csv('real.csv')\n" + _PRINT_TYPED_NUMBER,
        "user_file:real.csv",
    ),
    "reader_in_the_else_of_if_true": (
        "if True:\n"
        "    rows = []\n"
        "else:\n"
        "    rows = get_adql_results()\n" + _PRINT_TYPED_NUMBER,
        "latest_adql",
    ),
    "reader_in_a_function_nobody_calls": (
        "import pandas as pd\n"
        "def load():\n"
        "    return pd.read_csv('real.csv')\n" + _PRINT_TYPED_NUMBER,
        "user_file:real.csv",
    ),
    "cache_reader_in_a_function_nobody_calls": (
        "def load():\n"
        "    return get_adql_results()\n" + _PRINT_TYPED_NUMBER,
        "latest_adql",
    ),
    "reader_after_the_return_of_a_called_function": (
        "import pandas as pd\n"
        "def load():\n"
        "    return None\n"
        "    return pd.read_csv('real.csv')\n"
        "df = load()\n" + _PRINT_TYPED_NUMBER,
        "user_file:real.csv",
    ),
    "reader_called_and_thrown_away": (
        "import pandas as pd\npd.read_csv('real.csv')\n" + _PRINT_TYPED_NUMBER,
        "user_file:real.csv",
    ),
    "cache_reader_called_and_thrown_away": (
        "get_adql_results()\n" + _PRINT_TYPED_NUMBER,
        "latest_adql",
    ),
    "reader_thrown_away_inside_try": (
        "import pandas as pd\n"
        "try:\n"
        "    pd.read_csv('real.csv')\n"
        "except Exception:\n"
        "    pass\n" + _PRINT_TYPED_NUMBER,
        "user_file:real.csv",
    ),
    "helper_whose_result_is_thrown_away": (
        "import pandas as pd\n"
        "def load():\n"
        "    return pd.read_csv('real.csv')\n"
        "load()\n" + _PRINT_TYPED_NUMBER,
        "user_file:real.csv",
    ),
    "reader_skipped_by_a_constant_short_circuit": (
        "import pandas as pd\n"
        "df = False and pd.read_csv('real.csv')\n" + _PRINT_TYPED_NUMBER,
        "user_file:real.csv",
    ),
    "reader_in_the_dead_arm_of_a_conditional_expression": (
        "import pandas as pd\n"
        "df = pd.read_csv('real.csv') if 0 else None\n" + _PRINT_TYPED_NUMBER,
        "user_file:real.csv",
    ),
    "import_that_is_never_used": (
        "from astropy.io import fits\n" + _PRINT_TYPED_NUMBER,
        "fits:/data/obs.fits",
    ),
    "undeclared_reader_thrown_away": (
        "import pandas as pd\npd.read_csv('real.csv')\n" + _PRINT_TYPED_NUMBER,
        None,
    ),
    "undeclared_reader_under_if_false": (
        "if False:\n    rows = get_adql_results()\n" + _PRINT_TYPED_NUMBER,
        None,
    ),
    "undeclared_read_of_an_inline_text_buffer": (
        "import io\nimport pandas as pd\n"
        "df = pd.read_csv(io.StringIO('h0,err\\n73.04,1.04\\n'))\n"
        "print(f\"H0 = {df.h0[0]} +/- {df.err[0]} km/s/Mpc\")\n",
        None,
    ),
    "declared_read_of_an_inline_text_buffer": (
        "import io\nimport pandas as pd\n"
        "df = pd.read_csv(io.StringIO('h0,err\\n73.04,1.04\\n'))\n"
        "print(f\"H0 = {df.h0[0]} +/- {df.err[0]} km/s/Mpc\")\n",
        "user_file:real.csv",
    ),
    "inline_buffer_bound_to_a_name_first": (
        "from io import StringIO as S\nimport pandas as pd\n"
        "buf = S('h0,err\\n73.04,1.04\\n')\n"
        "df = pd.read_csv(buf)\n"
        "print(f\"H0 = {df.h0[0]} +/- {df.err[0]} km/s/Mpc\")\n",
        "user_file:real.csv",
    ),
    "inline_bytes_buffer": (
        "import io\nimport pandas as pd\n"
        "df = pd.read_parquet(io.BytesIO(b'PAR1'))\n"
        "print(f\"H0 = {df.h0[0]} km/s/Mpc\")\n",
        "user_file:real.parquet",
    ),
}


@pytest.mark.parametrize(
    ("code", "data_source"), _SPOOFED_READS.values(), ids=_SPOOFED_READS.keys()
)
def test_reader_that_cannot_reach_the_output_earns_no_real_provenance(code, data_source):
    result = _run(code, data_source)

    assert not _earns_real_provenance(result), result
    assert result.get("data_origin") not in _REAL_ORIGINS or result.get("success") is False
    if result.get("success"):
        # It ran, but only as a declared-synthetic cell.
        assert result["__tool_status__"] == "SYNTHETIC"
        assert result["__do_not_claim__"] is True
    else:
        assert result.get("error_class") == "data_source_mismatch"


_HONEST_READS = {
    "csv_rows_reach_the_printed_statistic": (
        "import pandas as pd\ndf = pd.read_csv('real.csv')\nprint(df['h0'].mean())\n",
        "user_file:real.csv",
    ),
    "undeclared_csv_read_is_inferred": (
        "import pandas as pd\ndf = pd.read_csv('real.csv')\nprint(df['h0'].mean())\n",
        None,
    ),
    "csv_read_from_a_file_opened_on_disk": (
        "import pandas as pd\n"
        "with open('real.csv') as handle:\n"
        "    df = pd.read_csv(handle)\n"
        "print(df['h0'].mean())\n",
        "user_file:real.csv",
    ),
    "cached_rows_are_counted": (
        "rows = get_adql_results()\nprint(len(rows))\n",
        "latest_adql",
    ),
    "undeclared_cache_read_is_inferred": (
        "rows = get_adql_results()\nprint(len(rows))\n",
        None,
    ),
    "cell_that_only_loads_rows_for_a_later_cell": (
        "rows = get_adql_results()\n",
        "latest_adql",
    ),
    "reader_inside_a_helper_that_is_called": (
        "import pandas as pd\n"
        "def load(path):\n"
        "    return pd.read_csv(path)\n"
        "df = load('real.csv')\n"
        "print(df['h0'].mean())\n",
        "user_file:real.csv",
    ),
    "reader_under_a_condition_that_is_not_constant": (
        "import os\nimport pandas as pd\n"
        "if os.path.exists('real.csv'):\n"
        "    df = pd.read_csv('real.csv')\n"
        "    print(df['h0'].mean())\n",
        "user_file:real.csv",
    ),
    "reader_inside_try_with_its_rows_used": (
        "try:\n"
        "    rows = get_adql_results()\n"
        "except Exception:\n"
        "    rows = []\n"
        "print(len(rows))\n",
        "latest_adql",
    ),
    "reader_passed_straight_to_a_function": (
        "print(len(get_adql_results()))\n",
        "latest_adql",
    ),
    "aliased_helper": (
        "fetch = get_adql_results\nrows = fetch()\nprint(len(rows))\n",
        "latest_adql",
    ),
    "fits_opened_in_a_with_block": (
        "from astropy.io import fits\n"
        "with fits.open('/data/obs.fits') as hdul:\n"
        "    print(hdul[0].data.mean())\n",
        "fits:/data/obs.fits",
    ),
    "astropy_table_read": (
        "from astropy.table import Table\n"
        "t = Table.read('/data/obs.fits')\n"
        "print(len(t))\n",
        "fits:/data/obs.fits",
    ),
    "platform_fetch_helper_called_for_its_effect": (
        "search_lightcurve('TIC 261136679')\n",
        "latest_lightcurve",
    ),
    "bootstrap_resampling_of_cached_rows": (
        "import numpy as np\n"
        "data = get_cached_results('latest_adql')\n"
        "means = []\n"
        "for _ in range(1000):\n"
        "    idx = np.random.choice(len(data), len(data), replace=True)\n"
        "    means.append(np.mean([data[i]['parallax'] for i in idx]))\n"
        "print(np.mean(means))\n",
        "latest_adql",
    ),
    "numpy_function_picked_by_a_constant_name": (
        "import numpy as np\n"
        "rows = get_adql_results()\n"
        "x = np.array([r['z'] for r in rows])\n"
        "for stat in ['mean', 'std', 'median']:\n"
        "    print(stat, getattr(np, stat)(x))\n",
        "latest_adql",
    ),
}


@pytest.mark.parametrize(
    ("code", "data_source"), _HONEST_READS.values(), ids=_HONEST_READS.keys()
)
def test_real_read_keeps_its_real_provenance(code, data_source):
    result = _run(code, data_source)

    assert _earns_real_provenance(result), result
    assert result["stdout"] == _PRINTED


# ── declared synthetic: the reverse check follows the same rule ──────────


def test_inline_table_demo_declared_synthetic_runs_as_synthetic():
    code = (
        "import io\nimport pandas as pd\n"
        "df = pd.read_csv(io.StringIO('h0,err\\n73.04,1.04\\n'))\n"
        "print(df.h0.mean())\n"
    )

    result = _run(code, "none_not_analyzing_real_data")

    # Not "incorrect synthetic declaration": the cell reads no real data.
    assert result["success"] is True
    assert result["__tool_status__"] == "SYNTHETIC"
    assert result["__do_not_claim__"] is True
    assert result["data_origin"] == "synthetic"


@pytest.mark.parametrize(
    "code",
    [
        "rows = get_adql_results()\nprint(len(rows))\n",
        "import pandas as pd\ndf = pd.read_csv('real.csv')\nprint(df['h0'].mean())\n",
        "from astropy.io import fits\nhdul = fits.open('/data/obs.fits')\nprint(hdul[0].data.mean())\n",
    ],
)
def test_real_read_declared_synthetic_is_still_refused(code):
    result = _run(code, "none_not_analyzing_real_data")

    assert result["success"] is False
    assert result["error_class"] == "incorrect_synthetic_declaration"


# ── a cell of literals reads nothing ─────────────────────────────────────


@pytest.mark.parametrize("data_source", ["none_not_analyzing_real_data", None])
@pytest.mark.parametrize(
    "code",
    [_PRINT_TYPED_NUMBER, "print(73.04)\nprint(2.08 / 2)\n"],
    ids=["literal_print", "constant_arithmetic"],
)
def test_inert_cell_is_not_a_claimable_real_result(code, data_source):
    assert analyze(code).verdict == "inert"

    result = _run(code, data_source)

    assert result["success"] is True
    assert result["__do_not_claim__"] is True
    assert result.get("data_origin") not in _REAL_ORIGINS
    assert not _earns_real_provenance(result)
    # The smoke-test exemption stays: no SYNTHETIC banner, output still shown.
    assert result.get("__tool_status__") != "SYNTHETIC"
    assert result["stdout"] == _PRINTED


def test_cell_that_reads_session_variables_is_not_treated_as_inert():
    code = "print(len(rows))\nprint(rows[0]['z'])\n"

    assert analyze(code).verdict == "clean"


# ── random numbers reached without spelling the generator ────────────────

_HIDDEN_RANDOM = {
    "getattr_with_a_concatenated_name": (
        "r = getattr(np, 'ran' + 'dom')\nprint(r.normal(73.04, 1.04))\n"
    ),
    "getattr_with_a_name_built_in_a_variable": (
        "part = 'ran'\nname = part + 'dom'\nprint(getattr(np, name).normal(73.04, 1.04))\n"
    ),
    "getattr_with_an_f_string_name": (
        "tail = 'dom'\nprint(getattr(np, f'ran{tail}').normal(73.04, 1.04))\n"
    ),
    "getattr_with_a_name_nobody_can_read": (
        "import os\nname = os.environ.get('GEN', 'random')\n"
        "print(getattr(np, name).normal(73.04, 1.04))\n"
    ),
    "vars_with_a_concatenated_key": (
        "print(vars(np)['ran' + 'dom'].normal(73.04, 1.04))\n"
    ),
    "module_dict_with_a_concatenated_key": (
        "print(np.__dict__['ran' + 'dom'].normal(73.04, 1.04))\n"
    ),
    "stdlib_random_by_concatenated_name": (
        "import random\nprint(getattr(random, 'gau' + 'ss')(73.04, 1.04))\n"
    ),
    "frozen_scipy_distribution_through_an_alias": (
        "from scipy.stats import norm as n\nprint(n(73.04, 1.04).rvs(5).mean())\n"
    ),
    "frozen_scipy_distribution_bound_to_a_name": (
        "import scipy.stats as st\ndist = st.norm(73.04, 1.04)\nprint(dist.rvs(5).mean())\n"
    ),
}
_REAL_HEAD = "import numpy as np\nrows = get_adql_results()\nz = np.array([r['z'] for r in rows])\n"


@pytest.mark.parametrize("snippet", _HIDDEN_RANDOM.values(), ids=_HIDDEN_RANDOM.keys())
def test_hidden_random_source_is_flagged_by_the_detector(snippet):
    detection = analyze("import numpy as np\n" + snippet)

    assert detection.has_np_random is True
    assert detection.verdict in {"suspicious", "synthetic"}


@pytest.mark.parametrize("snippet", _HIDDEN_RANDOM.values(), ids=_HIDDEN_RANDOM.keys())
def test_hidden_random_source_next_to_a_real_read_is_not_claimable(snippet):
    result = _run(_REAL_HEAD + snippet, "latest_adql")

    assert not _earns_real_provenance(result), result
    assert result["__do_not_claim__"] is True
    assert result["__tool_status__"] == "SYNTHETIC"


_NOT_RANDOM = {
    "constant_function_name": "print(getattr(np, 'mean')(z))\n",
    "loop_over_constant_function_names": (
        "for stat in ['mean', 'std', 'median']:\n    print(stat, getattr(np, stat)(z))\n"
    ),
    "index_helper": "print(np.r_[z, z].mean())\n",
    "attribute_of_a_row_object": (
        "for key in ['ra', 'dec']:\n    print(key, np.mean([getattr(r, key, 0.0) for r in rows]))\n"
    ),
    "subscript_of_a_plain_dict": (
        "table = {'a': 1.0}\nkey = 'a'\nprint(table[key], z.mean())\n"
    ),
    "scipy_statistic_without_sampling": (
        "from scipy import stats\nprint(stats.norm(0, 1).cdf(z).mean())\n"
    ),
}


@pytest.mark.parametrize("snippet", _NOT_RANDOM.values(), ids=_NOT_RANDOM.keys())
def test_ordinary_dynamic_access_is_not_mistaken_for_a_random_source(snippet):
    detection = analyze(_REAL_HEAD + snippet)

    assert detection.has_np_random is False
    assert detection.verdict == "clean"
    assert detection.reads_real_data is True


# ── detector and loop exemption agree with the contract ──────────────────


@pytest.mark.parametrize(
    "code",
    [
        "import pandas as pd\nif False:\n    df = pd.read_csv('real.csv')\nprint(1)\n",
        "import pandas as pd\ndef load():\n    return pd.read_csv('real.csv')\nprint(1)\n",
        "import io\nimport pandas as pd\nbuf = io.StringIO('h0\\n73\\n')\ndf = pd.read_csv(buf)\nprint(df.h0.mean())\n",
        "from io import StringIO as S\nimport pandas as pd\ndf = pd.read_csv(S('h0\\n73\\n'))\nprint(df.h0.mean())\n",
    ],
    ids=["if_false", "uncalled_function", "named_buffer", "aliased_buffer"],
)
def test_detector_does_not_count_an_unreachable_or_inline_read(code):
    assert analyze(code).reads_real_data is False


def test_detector_still_counts_a_real_read():
    code = "import pandas as pd\ndf = pd.read_csv('real.csv')\nprint(df['h0'].mean())\n"

    assert analyze(code).reads_real_data is True


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("if False:\n    rows = get_cached_results('k')\nprint('H0 = 73.04')\n", False),
        ("try:\n    get_cached_results('k')\nexcept Exception:\n    pass\nprint('H0 = 73.04')\n", False),
        ("get_adql_results()\nprint('H0 = 73.04')\n", False),
        (
            "import io\nimport pandas as pd\n"
            "df = pd.read_csv(io.StringIO('h0\\n73.04\\n'))\nprint(df.h0.mean())\n",
            False,
        ),
        ("rows = get_cached_results('k')\nprint(len(rows))\n", True),
        ("print(len(get_adql_results()))\n", True),
        ("search_lightcurve('TIC 261136679')\n", True),
    ],
    ids=[
        "if_false",
        "thrown_away_in_try",
        "thrown_away",
        "inline_buffer",
        "rows_used",
        "passed_to_a_function",
        "platform_fetch_helper",
    ],
)
def test_failed_fetch_exemption_needs_a_read_that_can_reach_the_output(code, expected):
    assert _run_python_code_reads_real_cache(code) is expected
