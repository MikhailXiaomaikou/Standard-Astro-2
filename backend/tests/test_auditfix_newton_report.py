"""Audit fixes N1/N2/N3/N5 checked on the real frozen replay.

Tests that need PyTorch run in the scientific interpreter and are skipped when
it is unavailable (set NEWTON_SFR_PYTHON or install backend/newton-venv).
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess

import pytest

from app.services.agent_runtime.sse import _slim_tool_result_for_sse
from app.services.ai_tools import newton_sfr as replay
from app.services.newton_sfr import BUNDLE_DIR
from app.services.result_provenance import normalize_tool_result
from tests.test_newton_sfr_engine import _run_science, _science_python

BACKEND = Path(__file__).resolve().parents[1]
C1_FEATURES = ["Mr", "log_mass", "z", "log_radius", "fiber_fraction_r", "ln1p_n_neighbors", "log_min_rp",
               "log_sum_massratio", "mean_log_rp", "mean_dv_over500", "angular_A2"]
WORDING = {"equal": "数值等同（低于复算容差）", "second_better": "后者误差更小，区间不含零",
           "second_worse": "后者误差更大，区间不含零", "inconclusive": "区间含零，未显示差别"}


@pytest.fixture(scope="module")
def replay_result():
    completed = subprocess.run(
        [_science_python(), "-B", str(replay.RUNNER)], cwd=BACKEND, capture_output=True, text=True,
        timeout=180, check=False, env=replay.replay_environment(),
    )
    assert completed.returncode == 0, completed.stderr + completed.stdout
    return json.loads(completed.stdout)


def _expected_direction(effect: dict) -> str:
    # Independent restatement of the rule: sign is only read outside the 1e-9 replay tolerance.
    low, high = effect["ci95"]
    if max(abs(low), abs(high), abs(effect["difference"])) <= 1e-9:
        return "equal"
    return "second_better" if low > 1e-9 else "second_worse" if high < -1e-9 else "inconclusive"


def _cell(effect: dict) -> str:
    return f"{effect['difference']:+.4g} [{effect['ci95'][0]:+.4g}, {effect['ci95'][1]:+.4g}]"


def assert_report_lists_every_comparison(result: dict) -> None:
    report, study = result["markdown"], result["newton_sfr"]
    assert len(study["comparisons"]) == 9
    rows = {}
    for line in report.splitlines():
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if line.startswith("|") and len(cells) == 7 and cells[0] in {"ridge", "mlp"}:
            rows[f"{cells[0]}_{cells[1].replace(' − ', '_minus_')}"] = cells
    # Every comparison in the result appears once, with both intervals and a direction that follows from them.
    assert set(rows) == set(study["comparisons"])
    for key, effect in study["comparisons"].items():
        cells = rows[key]
        assert cells[3] == _cell(effect["mae_dex"]) and cells[5] == _cell(effect["rmse_dex"]), key
        assert cells[4] == WORDING[_expected_direction(effect["mae_dex"])], key
        assert cells[6] == WORDING[_expected_direction(effect["rmse_dex"])], key
    # The unfavourable result against the target-only control is stated in plain words.
    unfavourable = study["comparisons"]["mlp_C0_minus_C3"]["mae_dex"]
    assert unfavourable["ci95"][1] < 0
    assert rows["mlp_C0_minus_C3"][4] == "后者误差更大，区间不含零"
    assert f"**后者更差（不利方向）**：mlp 的 C0 − C3（次要比较：完整连接路径相对目标控制），ΔMAE = {_cell(unfavourable)} dex" in report
    assert "其测试 MAE 高于仅含目标自身控制量的 C0" in report
    assert rows["ridge_B_minus_C0"][4] == "后者误差更小，区间不含零"
    assert rows["ridge_C1_minus_C2"][2].startswith("主要比较") and rows["mlp_C1_minus_C2"][2].startswith("稳健性核查")
    assert rows["ridge_C2_minus_C3"][4] == rows["mlp_C2_minus_C3"][4] == "数值等同（低于复算容差）"
    # Control rows that the comparisons refer to are shown with their own errors.
    for name, label in (("ridge_B", "B：仅 Mr（光度参照）"), ("ridge_C0", "C0：目标自身控制量"), ("mlp_C0", "C0：目标自身控制量")):
        family = name.split("_")[0]
        assert f"| {family} | {label} | {study['metrics'][name]['mae_dex']:.9f} | {study['metrics'][name]['rmse_dex']:.9f} |" in report
    # Still exploratory: no causal or publication wording, and the primary verdict is unchanged.
    assert "都不构成因果证据、独立确认或发表依据" in report and "没有做多重比较校正" in report
    assert "主要收益判据未通过" in report
    assert result["publication_ready"] is False and result["__do_not_claim__"] is True


def assert_redundancy_is_measured_and_disclosed(result: dict) -> None:
    study = result["newton_sfr"]
    measured = study["tidal_feature_redundancy"]
    assert measured["feature"] == "log_tide_analytic" and measured["baseline_features"] == C1_FEATURES
    assert measured["test_targets"] == 292 and measured["single_neighbour_test_targets"] == 257
    # Expected values: measured on the hash-pinned bundle on 2026-12-03 (numpy lstsq, in-sample, test split);
    # test_documented_redundancy_matches_the_frozen_bundle recomputes them by a different route.
    assert measured["test_linear_r2"] == pytest.approx(0.9968320906, abs=1e-8)
    assert measured["single_neighbour_linear_r2"] == pytest.approx(1.0, abs=1e-9)
    assert measured["single_neighbour_identity_max_abs_error_dex"] < 1e-12
    limitation = study["limitations"][-1]
    assert "R^2 = 0.9968" in limitation and "292-target" in limitation and "257 single-neighbour" in limitation
    assert "very little power" in limitation and "not evidence for or against" in limitation
    assert result["reasons"] == study["limitations"]
    report = result["markdown"]
    assert "## 统计功效限制：潮汐量与基线输入近乎共线" in report
    assert "R² = 0.9968" in report and "257 个目标只有一个伴星" in report
    assert "几乎没有统计功效" in report and "既不能说明潮汐与恒星形成率无关，也不能作为两者有关的证据" in report


def test_report_lists_every_prespecified_comparison_with_direction(replay_result):
    assert_report_lists_every_comparison(replay_result)


def test_tidal_feature_redundancy_is_measured_and_disclosed(replay_result):
    assert_redundancy_is_measured_and_disclosed(replay_result)


def test_scientific_numbers_are_unchanged_by_the_report_fixes(replay_result):
    # Source: frozen bundle coupling/results/{model_metrics,coupling_evaluation}.json, as pinned in test_newton_sfr_engine.py.
    study = replay_result["newton_sfr"]
    assert study["primary_success"] is False and len(study["model_rows"]) == 6
    effect = study["comparisons"]["ridge_C1_minus_C2"]["mae_dex"]
    assert effect["difference"] == pytest.approx(-0.00027039759994115786, abs=1e-12)
    control = study["comparisons"]["mlp_C0_minus_C3"]["mae_dex"]
    assert control["difference"] == pytest.approx(-0.004045515801156835, abs=1e-12)
    assert control["ci95"] == pytest.approx([-0.008063636373727558, -0.00025863861036429117], abs=1e-12)
    assert study["verification"]["ignored_os_metadata_files"] == []


def test_documented_redundancy_matches_the_frozen_bundle():
    # Independent route (normal equations in the core environment, stored feature table) for the values
    # quoted in docs/NEWTON_SFR.md; the replay itself recomputes the tidal feature before measuring.
    np = pytest.importorskip("numpy")
    pd = pytest.importorskip("pandas")
    pytest.importorskip("pyarrow")
    features = pd.read_parquet(BUNDLE_DIR / "coupling/data/coupling_features.parquet")
    frozen = json.loads((BUNDLE_DIR / "coupling/models/FROZEN.json").read_text())
    assert frozen["feature_groups"]["C1"] == C1_FEATURES
    test = features[features.split == "test"]
    single = test[test.n_neighbors == 1]
    assert (len(test), len(single)) == (292, 257)

    def r2(frame):
        centred = frame[C1_FEATURES].to_numpy(float) - frame[C1_FEATURES].to_numpy(float).mean(axis=0)
        target = frame.log_tide_analytic.to_numpy(float) - frame.log_tide_analytic.mean()
        fitted = centred @ (np.linalg.pinv(centred.T @ centred) @ (centred.T @ target))
        return 1 - float(((target - fitted) ** 2).sum() / (target ** 2).sum())

    assert r2(test) == pytest.approx(0.99683, abs=1e-5)
    assert r2(single) == pytest.approx(1.0, abs=1e-6)
    identity = np.log10(np.sqrt(6)) + single.log_sum_massratio + 3 * single.log_radius - 3 * single.log_min_rp
    assert float(np.abs(identity - single.log_tide_analytic).max()) < 1e-12


def test_frozen_checkpoint_is_loaded_with_the_restricted_unpickler():
    output = _run_science('''
import os, pickle, tempfile
import torch
from app.services.newton_sfr import engine
from app.services.newton_sfr.provenance import BUNDLE_DIR, read_json

modes = []
original = torch.load
def spy(*args, **kwargs):
    modes.append(kwargs.get("weights_only"))
    return original(*args, **kwargs)
torch.load = spy
try:
    bridge = engine._bridge(BUNDLE_DIR, read_json(BUNDLE_DIR / "manifest.json")["sha256"])
finally:
    torch.load = original
assert modes == [True], modes
assert len(bridge.metadata()["frozen_parameters"]) == 14

class RunsCodeWhenUnpickled:
    def __reduce__(self):
        return (os.getcwd, ())
path = os.path.join(tempfile.mkdtemp(), "untrusted.pt")
torch.save({"state_dict": RunsCodeWhenUnpickled()}, path)
assert torch.load(path, weights_only=False)["state_dict"] == os.getcwd()  # full pickle executes the callable
with engine._weights_only_checkpoints():
    try:
        torch.load(path, map_location="cpu", weights_only=False)  # what the frozen source asks for
    except pickle.UnpicklingError:
        pass
    else:
        raise AssertionError("Unsafe checkpoint was unpickled")
assert torch.load is original
print("restricted unpickler enforced")
''')
    assert "restricted unpickler enforced" in output


@pytest.mark.asyncio
async def test_real_replay_through_adapter_and_stream_renders_a_verified_card(monkeypatch):
    monkeypatch.setattr(replay.settings, "newton_sfr_python", _science_python())
    result = await replay.execute_newton_sfr({"study": replay.STUDY})
    assert result["success"] is True, result.get("error")
    assert result["__do_not_claim__"] is True and result["publication_ready"] is False
    assert len(result["predictions_csv"].splitlines()) == 293
    assert_report_lists_every_comparison(result)
    assert_redundancy_is_measured_and_disclosed(result)

    wire = _slim_tool_result_for_sse(normalize_tool_result("replay_newton_sfr", result, tool_input={"study": replay.STUDY}))
    assert wire["__preview__"] is True and wire["success"] is True
    study = wire["newton_sfr"]
    assert study["study_id"] == replay.STUDY and study["primary_success"] is False
    assert study["model_rows"] == result["newton_sfr"]["model_rows"]
    assert study["comparisons"] == result["newton_sfr"]["comparisons"]
    for key in ("all_frozen_hashes_match", "predictions_match_frozen", "metrics_match_frozen",
                "bootstrap_matches_frozen", "no_graph_split_leakage"):
        assert study["verification"][key] is True
    assert wire["markdown"] == result["markdown"]
    assert wire["__do_not_claim__"] is True and wire["publication_ready"] is False
    assert "predictions_csv" not in wire and wire["predictions_csv__preview__"]["n_rows"] == 292
    assert len(json.dumps(wire, default=str)) < 40_000
