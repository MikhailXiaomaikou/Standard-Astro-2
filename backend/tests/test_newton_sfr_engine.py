"""Frozen scientific replay and rejection tests without core-service ML imports."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from app.services.newton_sfr import BUNDLE_DIR, ReplayVerificationError, verify_bundle
from app.services.newton_sfr.provenance import BUNDLE_MANIFEST_SHA256, read_json

BACKEND = Path(__file__).resolve().parents[1]
RUNNER = BACKEND / "app/services/newton_sfr/runner.py"


def _science_python():
    configured = os.environ.get("NEWTON_SFR_PYTHON")
    interpreter = Path(configured) if configured else BACKEND / "newton-venv/bin/python"
    if not interpreter.is_file():
        probe = subprocess.run([sys.executable, "-c", "import torch, astropy, pyarrow, pandas"], capture_output=True, check=False)
        if probe.returncode:
            pytest.skip("Scientific replay interpreter unavailable; set NEWTON_SFR_PYTHON or install requirements-newton-sfr.txt")
        return sys.executable
    return str(interpreter)


def _run_science(code):
    completed = subprocess.run(
        [_science_python(), "-B", "-c", code], cwd=BACKEND,
        capture_output=True, text=True, timeout=180, check=False,
        env={**os.environ, "OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1", "VECLIB_MAXIMUM_THREADS": "1"},
    )
    assert completed.returncode == 0, completed.stderr + completed.stdout
    return completed.stdout


@pytest.fixture(scope="module")
def replay_result():
    before = verify_bundle()
    completed = subprocess.run(
        [_science_python(), "-B", str(RUNNER)], cwd=BACKEND,
        capture_output=True, text=True, timeout=180, check=False,
        env={**os.environ, "OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1", "VECLIB_MAXIMUM_THREADS": "1"},
    )
    assert completed.returncode == 0, completed.stderr + completed.stdout
    result = json.loads(completed.stdout, parse_constant=lambda value: pytest.fail(f"Nonfinite result: {value}"))
    assert verify_bundle() == before
    return result


def test_bundle_is_pinned_to_original_frozen_evidence():
    verified = verify_bundle()
    assert verified["bundle_manifest_sha256"] == BUNDLE_MANIFEST_SHA256
    assert verified["verified_original_frozen_references"] == 52
    assert verified["verified_bundle_files"] == 67
    assert verified["original_physics_weights_sha256"] == "45387c3f94bd470bc9b1ce81dff15c3699f9a5c2f09dffe5d59901b582b396b6"


@pytest.mark.parametrize("relative", [
    "coupling/data/primary_pairs_with_tensors.parquet",
    "coupling/data/group_graph_edges.parquet",
    "coupling/data/training_labels_and_split.csv",
    "coupling/models/mlp_C3_seed6173.pt",
    "coupling/models/FROZEN.json",
    "coupling/results/test_predictions.csv",
    "coupling/src/newton_bridge.py",
    "physicsnet/experiments/compact/compact.pt",
    "physicsnet/experiments/compact/frozen_manifest.json",
])
def test_tampered_artifacts_fail_before_loading_code_or_weights(tmp_path, relative):
    copied = tmp_path / "bundle"
    shutil.copytree(BUNDLE_DIR, copied)
    path = copied / relative
    path.write_bytes(path.read_bytes() + b"changed")
    with pytest.raises(ReplayVerificationError, match="hash mismatch"):
        verify_bundle(copied)


def test_rehashed_tampered_manifest_is_not_a_new_trust_root(tmp_path):
    copied = tmp_path / "bundle"
    shutil.copytree(BUNDLE_DIR, copied)
    relative = "coupling/src/newton_bridge.py"
    (copied / relative).write_text("raise RuntimeError('untrusted code')\n")
    manifest = read_json(copied / "manifest.json")
    manifest["sha256"][relative] = hashlib.sha256((copied / relative).read_bytes()).hexdigest()
    (copied / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(ReplayVerificationError, match="Bundle manifest hash mismatch"):
        verify_bundle(copied)


def test_unlisted_code_and_symlink_are_rejected(tmp_path):
    copied = tmp_path / "bundle"
    shutil.copytree(BUNDLE_DIR, copied)
    extra = copied / "coupling/src/injected.py"
    extra.write_text("pass\n")
    with pytest.raises(ReplayVerificationError, match="Unexpected files"):
        verify_bundle(copied)
    extra.unlink()
    relative = "physicsnet/compact_model.py"
    (copied / relative).unlink()
    (copied / relative).symlink_to(BUNDLE_DIR / relative)
    with pytest.raises(ReplayVerificationError, match="linked bundle file"):
        verify_bundle(copied)


def test_nonfinite_json_and_user_supplied_cli_path_are_rejected(tmp_path):
    path = tmp_path / "nonfinite.json"
    path.write_text('{"value": NaN}')
    with pytest.raises(ReplayVerificationError, match="Nonfinite JSON"):
        read_json(path)
    completed = subprocess.run([sys.executable, "-B", str(RUNNER), str(tmp_path)], capture_output=True, text=True, check=False)
    assert completed.returncode == 1
    output = json.loads(completed.stdout)
    assert output["success"] is False
    assert "accepts no arguments" in output["error"]
    assert output["publication_ready"] is False


def test_actual_cpu_replay_matches_predictions_and_bootstrap(replay_result):
    result = replay_result
    assert result["success"] is True
    assert result["__tool_status__"] == "EXPLORATORY"
    assert result["analysis_status"] == "exploratory"
    assert result["data_origin"] == "cached_real"
    assert result["source_urls"] == result["newton_sfr"]["source"]["urls"]
    assert "historical_labels_already_exposed" in result["publication_gate_reasons"]
    assert "not a fresh archive query" in result["claim_scope"]
    assert result["publication_ready"] is False and result["__do_not_claim__"] is True
    study = result["newton_sfr"]
    assert study["counts"] == {"train": 1416, "validation": 295, "test": 292, "test_components": 223, "pairs": 2224, "targets": 2003}
    verification = study["verification"]
    for key in ("all_frozen_hashes_match", "predictions_match_frozen", "metrics_match_frozen", "bootstrap_matches_frozen",
                "no_graph_split_leakage", "all_pairs_in_original_training_domain", "original_forward_and_autograd_executed", "no_training_performed"):
        assert verification[key] is True
    assert verification["predictors_executed"] == 21
    assert verification["bootstrap_replicates"] == 1000 and verification["bootstrap_seed"] == 20261005
    assert verification["prediction_max_abs_error_dex"] < 1e-9
    assert verification["tidal_feature_max_abs_error_dex"] < 1e-12
    assert verification["bootstrap_max_abs_error_dex"] < 1e-9
    assert verification["raw_catalogue_selection_reaudited"] is False


def test_primary_effect_and_controls_keep_original_scientific_meaning(replay_result):
    study = replay_result["newton_sfr"]
    rows = {row["key"]: row for row in study["model_rows"]}
    assert len(rows) == 6 and len(study["comparisons"]) == 9
    assert rows["ridge_C1"]["variant"] == "baseline"
    assert rows["ridge_C2"]["variant"] == "analytic"
    assert rows["ridge_C3"]["variant"] == "neural"
    assert rows["ridge_C1"]["mae_dex"] == pytest.approx(0.17962061388109965, abs=1e-12)
    assert rows["ridge_C2"]["mae_dex"] == pytest.approx(0.1798910114810408, abs=1e-12)
    effect = study["comparisons"]["ridge_C1_minus_C2"]["mae_dex"]
    assert effect["difference"] == pytest.approx(-0.00027039759994115786, abs=1e-12)
    assert effect["ci95"] == pytest.approx([-0.0009359368522833894, 0.0003638969708472134], abs=1e-12)
    assert study["primary_comparison"] == "ridge_C1_minus_C2"
    assert study["primary_threshold_mae_dex"] == .01 and study["primary_success"] is False
    assert sum(value > 0 for value in study["mlp_individual_seed_C1_minus_C2_mae_dex"].values()) == 1
    assert abs(study["comparisons"]["ridge_C2_minus_C3"]["mae_dex"]["difference"]) < 1e-12
    assert "原紧凑幂律网络" in replay_result["markdown"]


def test_regenerated_csv_retains_exact_ids_and_recomputed_predictions(replay_result):
    rows = list(csv.DictReader(io.StringIO(replay_result["predictions_csv"])))
    assert len(rows) == len({row["objID"] for row in rows}) == 292
    assert all(row["objID"].isdigit() and len(row["objID"]) == 19 for row in rows)
    assert all(row["component_id"].isdigit() and row["split"] == "test" for row in rows)
    assert all("ridge_C1" in row and "mlp_C3_seed27183" in row for row in rows)
    average_error = sum(abs(float(row["ridge_C1"]) - float(row["observed_log_sfr"])) for row in rows) / len(rows)
    assert average_error == pytest.approx(0.17962061388109965, abs=1e-12)


def test_report_distinguishes_power_law_prior_from_existing_physics_structure(replay_result):
    # Original PhysicsNet already enforces central pair forces, exchange symmetry,
    # and superposition. The compact candidate narrows its learned function family.
    report = replay_result["markdown"]
    limitations = " ".join(replay_result["newton_sfr"]["limitations"])
    assert "早期PhysicsNet已有中心力、交换对称与成对叠加结构" in report
    assert "新增强先验是幂律函数族" in report
    assert "未受这些约束" not in report
    assert "unrestricted MLP" not in limitations
    assert "earlier flexible-MLP PhysicsNet already had" in limitations


def test_scientific_input_guards_and_real_forward_call():
    output = _run_science('''
import numpy as np
import pandas as pd
from unittest.mock import patch
from app.services.newton_sfr import engine
from app.services.newton_sfr.provenance import BUNDLE_DIR, ReplayVerificationError, read_json
root = BUNDLE_DIR / "coupling"
f = pd.read_parquet(root / "data/coupling_features.parquet")
p = pd.read_parquet(root / "data/primary_pairs_with_tensors.parquet")
e = pd.read_parquet(root / "data/group_graph_edges.parquet")
y = pd.read_csv(root / "data/training_labels_and_split.csv", dtype={"objID": str, "component_id": str})
def rejects(fn, expected):
    try:
        fn()
    except ValueError as exc:
        assert expected in str(exc), str(exc)
    else:
        raise AssertionError("Scientific guard did not reject invalid inputs")
bad = f.copy(); bad["objID"] = bad.objID.astype(float)
rejects(lambda: engine._validate_inputs(bad, p, e, y), "IDs must remain strings")
badp = p.copy(); badp.loc[0, "radius_target_kpc"] = np.nan
rejects(lambda: engine._validate_inputs(f, badp, e, y), "Nonfinite")
badp = p.copy(); badp.loc[0, "mass_neighbor_solar"] = 1e8
rejects(lambda: engine._validate_inputs(f, badp, e, y), "outside training domain")
badf = f.copy(); bady = y.copy()
identifier = badf.loc[0, "objID"]
replacement = "test" if badf.loc[0, "split"] != "test" else "train"
badf.loc[0, "split"] = replacement
bady.loc[bady.objID == identifier, "split"] = replacement
rejects(lambda: engine._validate_inputs(badf, p, e, bady), "Frozen hash split mismatch")
rejects(lambda: engine._validate_inputs(f, p, e.iloc[:0], y), "Graph component identity mismatch")

hashes = read_json(BUNDLE_DIR / "manifest.json")["sha256"]
bridge = engine._bridge(BUNDLE_DIR, hashes)
# Independent orthogonal-pair example: ||Tx + Ty|| differs from ||Tx|| + ||Ty||.
q = bridge.stellar_tidal_proxy([1e10, 1e10], [1e10, 1e10], [25., 25.], [1., 1.], n_unit3=[[1,0,0],[0,1,0]])
t = q["tensor_newtonnet_dimensionless"]
scale = (1/25)**3
assert np.allclose(t[0], np.diag([2.,-1.,-1.])*scale, rtol=1e-10, atol=1e-15)
assert np.linalg.norm(t.sum(0)) < np.linalg.norm(t, axis=(1,2)).sum() * .6
rejects(lambda: bridge.stellar_tidal_proxy([1e10], [1e10], [0.], [1.]), "must be finite")

def forbidden(*args, **kwargs):
    raise RuntimeError("real-forward-invoked")
bridge._model.forward = forbidden
with patch.object(engine, "_bridge", return_value=bridge):
    try:
        engine.run_replay()
    except RuntimeError as exc:
        assert str(exc) == "real-forward-invoked"
    else:
        raise AssertionError("Replay substituted saved results without calling the original model")
print("Scientific invariants and actual frozen forward invocation verified")
''')
    assert "actual frozen forward invocation verified" in output
