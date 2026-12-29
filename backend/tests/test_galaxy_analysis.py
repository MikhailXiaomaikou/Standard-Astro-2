"""Regression and independent replay checks for the exploratory galaxy fit."""

import json
import math
import subprocess
import sys

import pytest

from app.services.galaxy_analysis import analyze, normalized_csv, reproduction_script, split_by_redshift


def row(i, mr, log_sfr, z=0.04):
    return {"objID": str(1237648675068445173 + i), "z": z, "Mr": mr, "sfr_tot_p50": log_sfr}


def test_redshift_cut_and_fit_already_logarithmic_sfr():
    rows = [
        row(0, -30, 3, z=0.019),
        row(1, -21, 0.25, z=0.02),
        row(2, -20, -0.25),
        row(3, -19, -0.75),
        row(4, -17, 5, z=0.06),
    ]
    fit = analyze(rows, 0.02, 0.06)
    assert fit["n"] == 3
    assert fit["points"] == rows[1:4]
    assert (fit["mr_min"], fit["mr_max"]) == (-21, -19)
    assert fit["slope"] == pytest.approx(-0.5)
    assert fit["intercept"] == pytest.approx(-0.25)
    assert fit["pearson"] == fit["spearman"] == -1
    assert fit["r2"] == pytest.approx(1)
    assert fit["rmse"] == pytest.approx(0)
    assert fit["warnings"]


def test_median_bin_edges_tied_ranks_and_in_sample_rmse():
    rows = [
        row(1, -20.5, 0),
        row(2, -20.25, 2),
        row(3, -20, 1),
        row(4, -20, 1),
    ]
    fit = analyze(rows, 0, 1)
    assert fit["bins"] == [
        {"mr": -20.375, "median": 1, "n": 2},
        {"mr": -20, "median": 1, "n": 2},
    ]
    # x = [-2,-1,0,0]/4, y = [0,2,1,1]; Sxx=11/64, Syy=2, Sxy=1/4.
    assert fit["slope"] == pytest.approx(16 / 11)
    assert fit["pearson"] == pytest.approx(math.sqrt(2 / 11))
    assert fit["spearman"] == pytest.approx(1 / 3)
    assert fit["r2"] == pytest.approx(2 / 11)
    assert fit["rmse"] == pytest.approx(math.sqrt(9 / 22))


@pytest.mark.parametrize("bounds", [(0.1, 0.1), (1, 0), (0, math.inf), (math.nan, 1)])
def test_invalid_z_bounds(bounds):
    with pytest.raises(ValueError, match="红移"):
        analyze([], *bounds)


@pytest.mark.parametrize("rows, reason", [
    ([], "至少需要"),
    ([row(i, -20, i) for i in range(3)], "绝对星等"),
    ([row(i, -20 + i, 0) for i in range(3)], "恒星形成率"),
    ([row(i, -20 + i, math.nan) for i in range(3)], "无效数值"),
    ([row(i, -20 + i, i, z=math.inf) for i in range(3)], "红移"),
])
def test_degenerate_inputs_report_useful_errors(rows, reason):
    with pytest.raises(ValueError, match=reason):
        analyze(rows, 0, 1)


def test_display_sampling_never_subsamples_the_fit_or_medians():
    rows = [row(i, -20 + (i % 40) / 10, (i % 40) / 10) for i in range(4000)]
    result = analyze(rows, 0, 1)
    assert len(result["points"]) == 3000
    assert analyze(rows[::-1], 0, 1)["points"] == result["points"]
    assert result["n"] == sum(b["n"] for b in result["bins"]) == 4000
    sampled = {p["objID"] for p in result["points"]}
    # Change an unplotted measurement. Its value must still affect the fit.
    next(p for p in rows if p["objID"] not in sampled)["sfr_tot_p50"] -= 2
    assert analyze(rows, 0, 1)["rmse"] > result["rmse"]


def test_downloaded_csv_and_standalone_script_reproduce_complete_fit(tmp_path):
    rows = [row(i, -18.75 - i / 8, math.cos(i), z=i / 200) for i in range(48)]
    rows[4]["extra"] = "never export this"
    script = tmp_path / "reproduce.py"
    script.write_text(reproduction_script(0.02, 0.15), encoding="utf-8")
    csv_text = normalized_csv(rows)
    assert "never export this" not in csv_text
    assert len(csv_text.splitlines()) == 49
    (tmp_path / "normalized.csv").write_bytes(csv_text.encode("utf-8"))
    finished = subprocess.run(
        [sys.executable, "-I", str(script), "normalized.csv"],
        cwd=tmp_path, check=True, timeout=30, capture_output=True, text=True,
    )
    replay = json.loads(finished.stdout)
    assert replay == analyze(rows, 0.02, 0.15)
    assert replay["points"][0]["objID"] == "1237648675068445177"
    split = subprocess.run(
        [sys.executable, "-I", str(script), "normalized.csv", "--split"],
        cwd=tmp_path, check=True, timeout=30, capture_output=True, text=True,
    )
    assert json.loads(split.stdout) == split_by_redshift(rows, 0.02, 0.15)
    # A misspelled flag must never silently produce the unsplit result.
    invalid = subprocess.run(
        [sys.executable, "-I", str(script), "normalized.csv", "--spl"],
        cwd=tmp_path, timeout=30, capture_output=True, text=True,
    )
    assert invalid.returncode != 0 and not invalid.stdout


def test_split_preserves_decimal_boundary_and_never_includes_outside_rows():
    rows = [row(i, -22 + i, math.cos(i), z=z)
            for i, z in enumerate([0.09, 0.10, 0.12, 0.149, 0.15, 0.16, 0.18, 0.19, 0.2])]
    split = split_by_redshift(rows, 0.1, 0.2)
    assert split["split"] == 0.15
    low, high = split["groups"]
    assert (low["n"], high["n"]) == (3, 4)
    for group in (low, high):
        expected = analyze(rows, group["z_min"], group["z_max"])
        expected.pop("points")
        assert group["analysis"] == expected


def test_split_never_fits_display_subset_and_reports_weak_groups():
    rows = [row(i, -22 + i % 5, math.cos(i), z=0.025) for i in range(4500)]
    rows.extend(row(i, -20, i, z=0.04) for i in range(4500, 4504))
    low, high = split_by_redshift(rows, 0.02, 0.06)["groups"]
    assert low["n"] == sum(b["n"] for b in low["analysis"]["bins"]) == 4500
    assert high["n"] == 4 and high["analysis"] is None and "绝对星等" in high["reason"]
    with pytest.raises(ValueError, match="过窄"):
        split_by_redshift(rows, 0.02, math.nextafter(0.02, 1))
