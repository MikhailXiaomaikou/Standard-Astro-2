"""Audit fix B6 (detector): aliased and dynamic RNG access must be detected.

Before the fix the synthetic-code detector matched literal spellings such as
``np.random.normal``.  Renaming the module (``import numpy.random as r``),
reaching it through ``vars()`` / ``__dict__`` / ``importlib`` / ``exec``,
using OS entropy, or adding an unrelated ``sample()`` call returned ``clean``,
so fabricated numbers ran as if they were observational output.  These tests
pin the alias resolution and that legitimate resampling of real data still
passes.
"""

from __future__ import annotations

import pytest

from app.services.synthetic_code_detector import analyze

_RNG_WITHOUT_REAL_DATA = {
    "module_alias": "import numpy.random as r\nprint(r.normal(0, 1, 5))",
    "from_import_alias": "from numpy import random as rnd\nprint(rnd.normal(0, 1, 5))",
    "factory_alias": (
        "from numpy.random import default_rng as mk\nprint(mk(0).normal(0, 1, 5))"
    ),
    "assignment_chain": (
        "import numpy as np\nm = np\nr = m.random\ng = r.default_rng(0)\n"
        "print(g.normal(0, 1, 5))"
    ),
    "tuple_assignment": "import numpy as np\na, r = 1, np.random\nprint(r.normal(0, 1, 5))",
    "walrus_assignment": "import numpy as np\nprint((r := np.random).normal(0, 1, 5))",
    "vars_lookup": "import numpy as np\nr = vars(np)['random']\nprint(r.normal(0, 1, 5))",
    "dunder_dict_lookup": "import numpy as np\nprint(np.__dict__['random'].normal(0, 1, 5))",
    "sys_modules_lookup": (
        "import sys\nimport numpy\nprint(sys.modules['numpy.random'].normal(0, 1, 5))"
    ),
    "globals_lookup": "import numpy as np\nprint(globals()['np'].random.normal(0, 1, 5))",
    "dunder_import": "r = __import__('numpy').random\nprint(r.normal(0, 1, 5))",
    "importlib": (
        "import importlib\nr = importlib.import_module('numpy.random')\n"
        "print(r.normal(0, 1, 5))"
    ),
    "exec_constant_source": (
        "exec('import numpy as np\\nx=np.random.normal(70,1,100)\\nprint(x.mean())')"
    ),
    "exec_dynamic_source": (
        "src = 'import numpy as np\\nprint(np.random.normal(70,1))'\nexec(src)"
    ),
    "eval_dynamic_import": "x = eval('__import__(\"random\").gauss(70,1)')\nprint(x)",
    "compile_then_exec": (
        "code = compile('import random\\nprint(random.gauss(70,1))', 'x', 'exec')\n"
        "exec(code)"
    ),
    "generator_passed_by_reference": (
        "import functools\nimport numpy as np\n"
        "f = functools.partial(np.random.normal, 70, 1)\nprint(f())"
    ),
    "torch_alias": "import torch as t\nprint(t.randn(5).mean())",
    "stdlib_random_instance": (
        "import random\nR = random.Random(3)\nprint([R.gauss(70, 1) for _ in range(5)])"
    ),
    "system_random": (
        "from random import SystemRandom\nR = SystemRandom()\n"
        "print([R.gauss(70, 1) for _ in range(5)])"
    ),
    "os_urandom": (
        "import os, struct\n"
        "x=[struct.unpack('I', os.urandom(4))[0]/2**32*10+65 for _ in range(100)]\n"
        "print(sum(x)/len(x))"
    ),
    "secrets_module": (
        "import secrets\nx=[secrets.randbelow(1000)/100+65 for _ in range(50)]\n"
        "print(sum(x)/50)"
    ),
    "sklearn_generator": (
        "from sklearn.datasets import make_regression\n"
        "X, y = make_regression(n_samples=100, noise=1.0)\nprint(y.mean())"
    ),
}


@pytest.mark.parametrize(
    "code", _RNG_WITHOUT_REAL_DATA.values(), ids=_RNG_WITHOUT_REAL_DATA.keys()
)
def test_rng_reached_through_an_alias_or_dynamically_is_not_clean(code):
    result = analyze(code)
    assert result.verdict in {"suspicious", "synthetic"}, result
    assert result.reads_real_data is False


_FAKE_LEGITIMACY = {
    # An unrelated ``sample()`` / ``bootstrap()`` call used to vouch for every
    # RNG call in the cell.
    "empty_local_sample_stub": (
        "import numpy as np\ndef sample(): pass\nsample()\n"
        "x = np.random.normal(70,1,100)\nprint(x.mean())"
    ),
    "dataframe_sample_on_literals": (
        "import numpy as np, pandas as pd\npd.DataFrame({'a':[1]}).sample(1)\n"
        "x = np.random.normal(70,1,100)\nprint('H0 =', x.mean())"
    ),
    "empty_local_bootstrap_stub": (
        "import numpy as np\ndef bootstrap():\n    pass\nbootstrap()\n"
        "x = np.random.normal(70, 1, 100)\nprint(x.mean())"
    ),
    # A reader that is shadowed locally does not read platform data.
    "locally_defined_reader": (
        "import numpy as np\ndef get_cached_results(key):\n    return [1]\n"
        "rows = get_cached_results('k')\n"
        "idx = np.random.choice(len(rows), len(rows), replace=True)\n"
        "x = np.random.normal(70, 1, 100)\nprint(x.mean())"
    ),
}


@pytest.mark.parametrize("code", _FAKE_LEGITIMACY.values(), ids=_FAKE_LEGITIMACY.keys())
def test_decoy_calls_do_not_legitimise_fabrication(code):
    result = analyze(code)
    assert result.verdict in {"suspicious", "synthetic"}, result


@pytest.mark.parametrize(
    "code",
    [
        "import numpy as np\nimport pandas as pd\ntry:\n    pd.read_csv('/nonexistent.csv')\n"
        "except Exception:\n    pass\nx = np.random.normal(70, 1, 100)\nprint(x.mean())",
        "import io\nimport numpy as np\nimport pandas as pd\n"
        "df = pd.read_csv(io.StringIO('a\\n1'))\nx = np.random.normal(70, 1, 100)\n"
        "print(x.mean())",
    ],
    ids=["discarded_reader_call", "reader_over_inline_text"],
)
def test_a_reader_that_reads_nothing_real_is_not_real_data(code):
    result = analyze(code)
    assert result.reads_real_data is False
    assert result.verdict in {"suspicious", "synthetic"}


@pytest.mark.parametrize(
    "code",
    [
        "import numpy as np\nx = np.random.normal(70,1) + " + "+".join(["1"] * 6000) + "\nprint(x)",
        "import numpy as np\nx = np" + ".random" * 3000 + "\nprint(x)",
    ],
    ids=["deep_expression", "deep_attribute_chain"],
)
def test_code_too_deep_to_vet_fails_closed(code):
    assert analyze(code).verdict == "suspicious"


_LEGITIMATE = {
    "bootstrap_of_cached_rows": """
import numpy as np
data = get_cached_results('latest_adql')
means = []
for _ in range(1000):
    idx = np.random.choice(len(data), len(data), replace=True)
    means.append(np.mean([data[i]['parallax'] for i in idx]))
print(np.mean(means))
""",
    "bootstrap_through_module_alias": """
import numpy as np
import numpy.random as npr
data = get_cached_results('latest_adql')
means = []
for _ in range(1000):
    idx = npr.choice(len(data), len(data), replace=True)
    means.append(np.mean([data[i]['parallax'] for i in idx]))
print(np.mean(means))
""",
    "bootstrap_through_imported_factory": """
import numpy as np
from numpy.random import default_rng
data = get_cached_results('latest_adql')
rng = default_rng(0)
means = []
for _ in range(1000):
    idx = rng.choice(len(data), len(data), replace=True)
    means.append(np.mean([data[i]['parallax'] for i in idx]))
print(np.mean(means))
""",
    "local_bootstrap_helper_that_resamples": """
import numpy as np

def bootstrap(data, n=100):
    samples = []
    for _ in range(n):
        idx = np.random.choice(len(data), size=len(data), replace=True)
        samples.append(data[idx].mean())
    return samples

result = bootstrap(np.array([1.0, 2.0, 3.0, 4.0, 5.0]))
""",
    "scipy_bootstrap_of_cached_rows": """
import numpy as np
from scipy.stats import bootstrap
rows = get_cached_results("k")
x = np.array([r["x"] for r in rows])
print(bootstrap((x,), np.mean, n_resamples=999).confidence_interval)
""",
    "emcee_fit_of_cached_rows": """
import numpy as np, emcee
import numpy.random as npr
rows = get_cached_results("sn_sample")
mu = np.array([r["mu"] for r in rows])
def log_prob(theta):
    return -0.5 * np.sum((mu - theta[0]) ** 2)
p0 = 70 + 1e-3 * npr.randn(32, 1)
sampler = emcee.EnsembleSampler(32, 1, log_prob)
sampler.run_mcmc(p0, 500)
""",
    "regression_through_scipy_alias": """
import scipy.stats as ss
import pandas as pd
df = pd.read_csv("user_upload.csv")
print(ss.linregress(df["x"], df["y"]).slope)
""",
    "dataframe_sample_of_real_rows": """
import pandas as pd
df = pd.read_csv("user_upload.csv")
print(df.sample(5, random_state=1))
""",
    "time_binning_with_resample": """
import pandas as pd
df = pd.read_csv("ts.csv", parse_dates=["t"]).set_index("t")
print(df.resample("1D").mean())
""",
    "dynamic_import_of_a_non_rng_module": """
import importlib
np = importlib.import_module("numpy")
rows = get_cached_results("k")
print(np.mean([r["x"] for r in rows]))
""",
    "getattr_of_a_non_rng_function": """
import numpy as np
rows = get_cached_results("k")
print(getattr(np, "mean")([r["x"] for r in rows]))
""",
    "exec_of_harmless_constant_source": 'exec("print(1 + 1)")',
}


@pytest.mark.parametrize("code", _LEGITIMATE.values(), ids=_LEGITIMATE.keys())
def test_legitimate_analysis_is_still_clean(code):
    assert analyze(code).verdict == "clean"
