"""Every ``hdi_*_94`` field is a highest-density interval, not 3%/97% percentiles.

Source note: for an exponential posterior with unit scale the 94% highest
density interval is [0, -ln(0.06)] = [0, 2.813], while the equal-tailed
interval is [-ln(0.97), -ln(0.03)] = [0.0305, 3.507]. The chain-diagnostics
tool and the CMB-rotation summary reported the latter under the HDI name.
"""

from __future__ import annotations

import math
import re
from pathlib import Path

import numpy as np

from app.services import cmb_rotation_likelihoods
from app.services.chain_diagnostics import evaluate_chain_diagnostics

BACKEND = Path(__file__).resolve().parents[1]
HDI_HIGH = -math.log(0.06)
PERCENTILE_LOW, PERCENTILE_HIGH = -math.log(0.97), -math.log(0.03)


def _skewed(seed: int, size: int = 20_000) -> np.ndarray:
    return np.random.default_rng(seed).exponential(1.0, size)


def test_chain_diagnostics_reports_a_highest_density_interval():
    chains = {"tau": [_skewed(seed, 5_000).tolist() for seed in range(4)]}

    summary = evaluate_chain_diagnostics(chains=chains)["parameters"]["tau"]

    assert summary["hdi_low_94"] < 0.01 < PERCENTILE_LOW
    assert abs(summary["hdi_high_94"] - HDI_HIGH) < 0.15
    assert summary["hdi_high_94"] < PERCENTILE_HIGH - 0.4


def test_cmb_rotation_summary_reports_a_highest_density_interval():
    summary = cmb_rotation_likelihoods._summary(_skewed(7))

    assert summary["hdi_low_94"] < 0.01
    assert abs(summary["hdi_high_94"] - HDI_HIGH) < 0.15
    assert summary["hdi_94"] == [summary["hdi_low_94"], summary["hdi_high_94"]]


def test_symmetric_posterior_interval_is_unchanged_within_sampling_noise():
    sample = np.random.default_rng(11).normal(67.4, 0.5, 40_000)
    chains = {"H0": [chunk.tolist() for chunk in np.split(sample, 4)]}

    summary = evaluate_chain_diagnostics(chains=chains)["parameters"]["H0"]

    # 94% of a Gaussian lies within +-1.881 sigma.
    assert abs(summary["hdi_low_94"] - (67.4 - 1.881 * 0.5)) < 0.05
    assert abs(summary["hdi_high_94"] - (67.4 + 1.881 * 0.5)) < 0.05


def test_no_hdi_field_is_filled_from_the_3_and_97_percentiles():
    percentile = re.compile(r"percentile\([^)]*\b(?:3(?:\.0)?|97(?:\.0)?)\b")
    offenders = []
    for path in sorted((BACKEND / "app").rglob("*.py")):
        lines = path.read_text(encoding="utf-8").splitlines()
        for number, line in enumerate(lines, 1):
            if not percentile.search(line):
                continue
            # Flag only assignments that feed an hdi-named variable or key.
            if re.search(r"hdi", line, re.IGNORECASE):
                offenders.append(f"{path.relative_to(BACKEND)}:{number}: {line.strip()}")
    assert offenders == []
