"""Replay the frozen exploratory experiment, deriving every reported score anew.

Only hash-pinned, server-owned source is executed. Historical training functions
are never loaded: AST selection extracts inference, metric and bootstrap helpers
from the unchanged original files. The original autograd bridge still calls the
unchanged 14-parameter gravity model, rather than substituting analytic gravity.
"""

from __future__ import annotations

import ast
import contextlib
import hashlib
import platform
from pathlib import Path
import types

import astropy
import numpy as np
import pandas as pd
import pyarrow
import torch

from .provenance import BUNDLE_DIR, STUDY_ID, read_json, require, verify_bundle

SPLIT_SALT = "NEWTON-SFR-COUPLING:20261004:v1:"
COMPARISONS = (
    ("ridge", "B", "C0"), ("ridge", "C0", "C1"), ("ridge", "C1", "C2"),
    ("ridge", "C0", "C3"), ("ridge", "C2", "C3"), ("mlp", "C0", "C1"),
    ("mlp", "C1", "C2"), ("mlp", "C0", "C3"), ("mlp", "C2", "C3"),
)
TOLERANCE = 1e-9
# Feature groups and comparison roles follow sections 7 and 9 of the frozen protocol.
GROUP_LABELS = {
    "B": "B：仅 Mr（光度参照）", "C0": "C0：目标自身控制量", "C1": "C1：普通邻居控制",
    "C2": "C2：加入解析潮汐", "C3": "C3：加入冻结网络潮汐",
}
GROUP_PHRASES = {
    "B": "仅含 Mr 的 B", "C0": "仅含目标自身控制量的 C0", "C1": "含普通邻居统计的 C1",
    "C2": "加入解析潮汐的 C2", "C3": "完整路径 C3（普通邻居统计加冻结网络潮汐）",
}
COMPARISON_ROLES = {
    ("B", "C0"): "目标属性的增益，不涉及邻居或潮汐",
    ("C0", "C1"): "次要比较：普通邻居信息",
    ("C1", "C2"): "解析潮汐超出普通邻居描述的收益",
    ("C0", "C3"): "次要比较：完整连接路径相对目标控制",
    ("C2", "C3"): "等价性检查：解析与网络引力路径",
}
LIMITATIONS = [
    "Historical labels were already exposed; this is a post-primary exploratory internal grouped test.",
    "The tide is a projected stellar-mass point-source proxy, not the true three-dimensional or total-mass gravitational field.",
    "Catalogue SFR is an inferred label with aperture and shared photometric systematics, not ground truth.",
    "Observed spectroscopic neighbours are incomplete; the 55-arcsec cut does not restore survey completeness.",
    "The frozen compact 14-parameter model restricts the learned force and inertia functions to a power-law family; the earlier flexible-MLP PhysicsNet already had central-force, exchange-symmetry and pair-superposition structure.",
    "Numerical gravity agreement does not establish SFR accuracy, causal influence, or independent astronomical confirmation.",
    "This replay verifies the saved graph, prepared inputs and frozen predictions; it does not reacquire or repeat selection of the full raw catalogue.",
]


def _finite(value, name):
    if isinstance(value, dict):
        for key, item in value.items():
            _finite(item, f"{name}.{key}")
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            _finite(item, f"{name}[{index}]")
    elif isinstance(value, torch.Tensor):
        require(bool(torch.isfinite(value).all()), f"Nonfinite values in {name}")
    elif isinstance(value, (float, np.ndarray, np.number)):
        require(bool(np.isfinite(value).all()), f"Nonfinite values in {name}")


def _max_error(actual, expected, name, tolerance=TOLERANCE):
    actual, expected = np.asarray(actual, dtype=float), np.asarray(expected, dtype=float)
    require(actual.shape == expected.shape, f"Shape mismatch: {name}")
    _finite(actual, name)
    _finite(expected, name)
    error = float(np.max(np.abs(actual - expected)))
    require(error <= tolerance, f"Frozen numerical agreement failed: {name} ({error:g})")
    return error


def _ids(frame, columns):
    for column in columns:
        require(all(isinstance(v, str) for v in frame[column]), f"IDs must remain strings: {column}")
        require(frame[column].str.fullmatch(r"[1-9][0-9]*").all(), f"Malformed identifier: {column}")


def _split_for(component):
    fraction = int.from_bytes(hashlib.sha256((SPLIT_SALT + component).encode()).digest()[:8], "big") / 2**64
    return "train" if fraction < .70 else ("validation" if fraction < .85 else "test")


def _validate_inputs(features, pairs, edges, labels):
    _ids(features, ("objID", "component_id"))
    _ids(pairs, ("target_id", "neighbor_id", "component_id"))
    _ids(edges, ("node_a", "node_b"))
    _ids(labels, ("objID", "component_id"))
    require(features.objID.is_unique and labels.objID.is_unique, "Duplicate target IDs")
    require(set(features.objID) == set(labels.objID) == set(pairs.target_id), "Target population mismatch")
    require(not pairs[["target_id", "neighbor_id"]].duplicated().any(), "Duplicate directed pairs")
    require((pairs.target_id != pairs.neighbor_id).all(), "Self pair detected")
    for name, frame in (("features", features), ("pairs", pairs), ("labels", labels)):
        _finite(frame.select_dtypes(include="number").to_numpy(), name)
    require(set(features.split) == {"train", "validation", "test"}, "Unexpected split")
    aligned = labels.set_index("objID").loc[features.objID]
    for column in ("split", "component_id"):
        require(np.array_equal(features[column], aligned[column]), f"Label {column} mismatch")
    require(features.component_id.map(_split_for).equals(features.split), "Frozen hash split mismatch")
    require(features.groupby("component_id").split.nunique().max() == 1, "Component split leakage")

    # Reconstruct every nontrivial component from the unchanged complete edge set.
    # Isolated nonparticipating catalogue nodes need not be bundled for this check.
    parent = {}

    def find(node):
        parent.setdefault(node, node)
        while node != parent[node]:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    require(not edges.duplicated().any(), "Duplicate graph edges")
    for a, b in zip(edges.node_a, edges.node_b):
        require(int(a) < int(b), "Graph IDs must use exact integer ordering")
        ra, rb = find(a), find(b)
        if ra != rb:
            smaller, larger = sorted((ra, rb), key=int)
            parent[larger] = smaller
    for obj_id, component in zip(features.objID, features.component_id):
        require(find(obj_id) == component, "Graph component identity mismatch")
    feature_index = features.set_index("objID")
    for row in pairs.itertuples():
        component = find(row.target_id)
        require(component == find(row.neighbor_id) == row.component_id, "Pair graph component leakage")
        require(_split_for(component) == row.split == feature_index.loc[row.target_id, "split"], "Pair split leakage")

    require(pairs.mass_target_solar.between(2.5e9, 4e10).all(), "Target mass outside training domain")
    require(pairs.mass_neighbor_solar.between(2.5e9, 4e10).all(), "Neighbour mass outside training domain")
    require(pairs.projected_sep_kpc.between(10, 150).all(), "Separation outside protocol domain")
    require(pairs.mass_ratio.between(.1, 10).all(), "Mass ratio outside protocol domain")
    require(pairs.delta_v_kms.between(0, 500).all(), "Velocity outside protocol domain")
    require((pairs.theta_arcsec >= 55).all(), "Angular cut violated")
    require((pairs.radius_target_kpc > 0).all(), "Nonpositive optical radius")
    require(features.z.between(.02, .06, inclusive="left").all(), "Target redshift outside protocol domain")
    require(pairs.primary_angular_cut.all() and pairs.in_pair_science_range.all(), "Pair flags disagree with selection")
    _max_error(pairs.east_unit**2 + pairs.north_unit**2, np.ones(len(pairs)), "unit directions", 1e-12)
    _max_error(pairs.mass_neighbor_solar / pairs.mass_target_solar, pairs.mass_ratio, "mass ratio", 1e-12)
    targets = feature_index.loc[pairs.target_id]
    _max_error(pairs.mass_target_solar, targets.mass_solar, "target mass alignment", 1e-4)
    _max_error(pairs.radius_target_kpc, targets.radius_kpc, "radius alignment", 1e-12)
    _max_error(features.log_mass, np.log10(features.mass_solar), "mass units", 1e-12)
    _max_error(features.log_radius, np.log10(features.radius_kpc), "radius units", 1e-12)
    return {
        "no_graph_split_leakage": True,
        "graph_edges_recomputed": len(edges),
        "graph_participating_nodes": len(parent),
        "identifiers_preserved_as_strings": True,
        "split_hash_verified": True,
        "input_units_and_selection_verified": True,
    }


def _load_helpers(path, expected_sha256, functions):
    source = path.read_bytes()
    require(hashlib.sha256(source).hexdigest() == expected_sha256, "Frozen executable source changed")
    tree = ast.parse(source, filename=str(path))
    selected = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in functions]
    require({node.name for node in selected} == set(functions), "Missing frozen inference helper")
    module = ast.Module(body=selected, type_ignores=[])
    scope = {"np": np, "pd": pd, "torch": torch}
    exec(compile(module, str(path), "exec"), scope)
    return scope


@contextlib.contextmanager
def _weights_only_checkpoints():
    """Force torch's restricted unpickler for checkpoints the frozen source loads.

    The hash-pinned ``physicsnet/compact_model.py`` requests ``weights_only=False``
    and its bytes must not change, so the safe mode is imposed around the call.
    The frozen checkpoint holds only tensors and plain Python containers.
    """
    original = torch.load

    def load(*args, **kwargs):
        kwargs["weights_only"] = True
        return original(*args, **kwargs)

    torch.load = load
    try:
        yield
    finally:
        torch.load = original


def _bridge(root, hashes):
    path = root / "coupling/src/newton_bridge.py"
    source = path.read_bytes()
    require(hashlib.sha256(source).hexdigest() == hashes["coupling/src/newton_bridge.py"], "Frozen bridge source changed")
    module = types.ModuleType("sa2_frozen_newton_bridge")
    module.__file__ = str(path)
    exec(compile(source, str(path), "exec"), module.__dict__)
    # The bridge re-hashes the model source and checkpoint before loading them.
    with _weights_only_checkpoints():
        return module.NewtonBridge(root / "physicsnet")


def _recompute_tides(bridge, features, pairs):
    direction = np.column_stack((pairs.east_unit, pairs.north_unit, np.zeros(len(pairs))))
    result = bridge.stellar_tidal_proxy(
        pairs.mass_target_solar.to_numpy(), pairs.mass_neighbor_solar.to_numpy(),
        pairs.projected_sep_kpc.to_numpy(), pairs.radius_target_kpc.to_numpy(), n_unit3=direction,
    )
    _finite(result, "gravity forward/autograd")
    require(result["in_original_training_domain"].all(), "Gravity input outside original training domain")
    require(result["in_declared_bridge_check_domain"].all(), "Gravity input outside bridge check domain")
    # Independent dimensionless analytic expression checks physical unit mapping.
    scale = (pairs.mass_neighbor_solar / pairs.mass_target_solar * (pairs.radius_target_kpc / pairs.projected_sep_kpc)**3).to_numpy()
    direct = scale[:, None, None] * (3 * direction[:, :, None] * direction[:, None, :] - np.eye(3))
    analytic = result["tensor_analytic_dimensionless"]
    relative = np.linalg.norm(direct - analytic, axis=(1, 2)) / np.linalg.norm(direct, axis=(1, 2))
    require(float(relative.max()) < 1e-12, "Analytic tensor unit conversion failed")
    fresh = features.copy()
    max_error = 0.0
    for label in ("analytic", "newtonnet"):
        tensor = result[f"tensor_{label}_dimensionless"]
        expected = pairs[[f"tensor_{label}_{i}{j}" for i in range(3) for j in range(3)]].to_numpy().reshape(-1, 3, 3)
        norm_error = np.linalg.norm(tensor - expected, axis=(1, 2)) / np.linalg.norm(expected, axis=(1, 2))
        require(float(norm_error.max()) < 1e-10, f"Frozen per-pair {label} tensor mismatch")
        frame = pd.DataFrame(tensor.reshape(len(pairs), 9))
        frame["objID"] = pairs.target_id.to_numpy()
        # Sum tensors first. Summing individual norms would alter the science.
        total = frame.groupby("objID", sort=True).sum().loc[features.objID].to_numpy()
        q = np.linalg.norm(total, axis=1)
        require(np.isfinite(q).all() and (q > 0).all(), "Invalid aggregated tidal proxy")
        log_q = np.log10(q)
        max_error = max(max_error, _max_error(log_q, features[f"log_tide_{label}"], f"{label} log tide", 1e-12))
        fresh[f"log_tide_{label}"] = log_q
        fresh[f"tide_Q_{label}"] = q
    gravity_difference = float(np.max(np.abs(fresh.tide_Q_newtonnet / fresh.tide_Q_analytic - 1)))
    require(gravity_difference < 1e-8, "Original analytic/network equivalence criterion failed")
    return fresh, {
        "all_pairs_in_original_training_domain": True,
        "original_forward_and_autograd_executed": True,
        "tidal_feature_max_abs_error_dex": max_error,
        "analytic_newtonnet_Q_max_relative_difference": gravity_difference,
        "analytic_tensor_units_max_relative_error": float(relative.max()),
        "aggregation": "Frobenius norm after summing the full dimensionless tidal tensors",
    }


def _tide_redundancy(fresh, frozen):
    """Measure how much of the tidal feature the ordinary C1 inputs already carry.

    With one neighbour the proxy is sqrt(6) * (Mn/Mt) * (R50/rp)^3, so its log
    is a fixed linear combination of three C1 inputs and C2/C3 add nothing new.
    """
    names = frozen["feature_groups"]["C1"]
    require("log_tide_analytic" not in names, "C1 baseline already contains the tidal feature")
    test = fresh.loc[fresh.split == "test"]
    single = test.loc[test.n_neighbors == 1]
    require(min(len(test), len(single)) > len(names) + 1, "Too few test targets for the redundancy diagnostic")

    def linear_r2(frame):
        target = frame["log_tide_analytic"].to_numpy(dtype=float)
        design = np.column_stack((np.ones(len(frame)), frame[names].to_numpy(dtype=float)))
        residual = target - design @ np.linalg.lstsq(design, target, rcond=None)[0]
        return 1 - float(residual @ residual) / float(((target - target.mean())**2).sum())

    identity = np.log10(np.sqrt(6)) + single.log_sum_massratio + 3 * single.log_radius - 3 * single.log_min_rp
    return {
        "feature": "log_tide_analytic",
        "baseline_features": list(names),
        "method": "in-sample ordinary least squares with intercept on the held-out test split",
        "test_targets": len(test),
        "test_linear_r2": linear_r2(test),
        "single_neighbour_test_targets": len(single),
        "single_neighbour_linear_r2": linear_r2(single),
        "single_neighbour_identity": "log10(sqrt(6)) + log_sum_massratio + 3*log_radius - 3*log_min_rp",
        "single_neighbour_identity_max_abs_error_dex": float(np.max(np.abs(identity - single.log_tide_analytic))),
    }


def _redundancy_limitation(redundancy):
    return (
        f"On the {redundancy['test_targets']}-target test split the analytic tidal feature is almost a linear function of the "
        f"{len(redundancy['baseline_features'])} C1 baseline inputs (in-sample least-squares R^2 = {redundancy['test_linear_r2']:.4f}); "
        f"for the {redundancy['single_neighbour_test_targets']} single-neighbour targets it equals a fixed linear combination of "
        f"log mass ratio, log radius and log separation (R^2 = {redundancy['single_neighbour_linear_r2']:.4f}, maximum deviation "
        f"{redundancy['single_neighbour_identity_max_abs_error_dex']:.1e} dex). The primary C1-versus-C2 comparison therefore has "
        "very little power to detect information added by the tidal feature; its null result is not evidence for or against a tidal dependence of SFR."
    )


def _predict(root, fresh, labels, frozen, hashes):
    helpers = _load_helpers(root / "coupling/src/train_coupled_models.py", hashes["coupling/src/train_coupled_models.py"],
                            {"expand", "ridge_predict", "make_mlp", "mlp_predict", "metrics"})
    test = fresh.loc[fresh.split == "test"].copy()
    columns = ["objID", "component_id", "split", "plate", "z", "Mr", "petro_snr", "fiber_fraction_r", "n_neighbors", "log_tide_analytic", "log_tide_newtonnet"]
    predictions = test[columns].copy()
    predictions["observed_log_sfr"] = labels.set_index("objID").loc[test.objID, "sfr_tot_p50"].to_numpy()
    metrics = {}
    for group, feature_names in frozen["feature_groups"].items():
        require(not any("sfr" in name.lower() for name in feature_names), "Outcome leakage in feature list")
        inputs = test[feature_names].to_numpy()
        alpha = frozen["selection"][group]["ridge_alpha"]
        ridge = read_json(root / f"coupling/models/ridge_{group}_alpha{alpha:g}.json")
        _finite(ridge, f"ridge {group}")
        require(ridge["features"] == feature_names and ridge["n_train"] == frozen["counts"]["train"], "Ridge training identity mismatch")
        predictions[f"ridge_{group}"] = helpers["ridge_predict"](ridge, inputs)
        if group != "B":
            names = []
            for seed in frozen["seeds"]:
                checkpoint = torch.load(root / f"coupling/models/mlp_{group}_seed{seed}.pt", map_location="cpu", weights_only=True)
                _finite(checkpoint, f"MLP {group} seed {seed}")
                config = checkpoint["config"]
                require(config["features"] == feature_names and config["seed"] == seed, "MLP frozen configuration mismatch")
                model = helpers["make_mlp"](len(feature_names))
                model.load_state_dict(checkpoint["state_dict"], strict=True)
                model.requires_grad_(False)
                name = f"mlp_{group}_seed{seed}"
                predictions[name] = helpers["mlp_predict"](model, config, inputs)
                names.append(name)
            predictions[f"mlp_{group}"] = predictions[names].to_numpy().mean(axis=1)
    _finite(predictions.select_dtypes(include="number").to_numpy(), "regenerated predictions")
    prediction_names = [name for name in predictions if name.startswith(("ridge_", "mlp_"))]
    for name in prediction_names:
        metrics[name] = helpers["metrics"](predictions.observed_log_sfr.to_numpy(), predictions[name].to_numpy())
    saved = pd.read_csv(root / "coupling/results/test_predictions.csv", dtype={"objID": str, "component_id": str})
    _ids(saved, ("objID", "component_id"))
    require(saved.objID.is_unique and set(saved.objID) == set(test.objID), "Frozen test population mismatch")
    saved = saved.set_index("objID").loc[test.objID]
    require(np.array_equal(saved.component_id, predictions.component_id), "Frozen prediction component mismatch")
    errors = {name: _max_error(predictions[name], saved[name], name) for name in prediction_names}
    _max_error(predictions.observed_log_sfr, saved.observed_log_sfr, "saved labels", 1e-12)
    historical = read_json(root / "coupling/results/model_metrics.json")["metrics"]
    metric_errors = [
        _max_error([value for value in metrics[name].values()], [historical[name][key] for key in metrics[name]], name)
        for name in prediction_names
    ]
    return predictions, metrics, {
        "predictions_match_frozen": True,
        "metrics_match_frozen": True,
        "prediction_max_abs_error_dex": max(errors.values()),
        "prediction_errors_by_model_dex": errors,
        "metric_max_abs_error": max(metric_errors),
        "predictors_executed": len(prediction_names),
    }


def _comparisons(root, predictions, metrics, hashes, frozen):
    helpers = _load_helpers(root / "coupling/src/evaluate_coupling.py", hashes["coupling/src/evaluate_coupling.py"], {"bootstrap"})
    bootstrap, components = helpers["bootstrap"](predictions, "component_id", 1000, 20261005, list(metrics))
    comparisons = {}
    expected = read_json(root / "coupling/results/coupling_evaluation.json")
    errors = []
    for family, a, b in COMPARISONS:
        left, right = f"{family}_{a}", f"{family}_{b}"
        key = f"{left}_minus_{b}"
        row = {}
        for metric in ("mae_dex", "rmse_dex"):
            row[metric] = {
                "difference": metrics[left][metric] - metrics[right][metric],
                "ci95": np.quantile(bootstrap[left][metric] - bootstrap[right][metric], [.025, .975]).tolist(),
            }
            historical = expected["comparisons"][key][metric]
            errors.append(_max_error([row[metric]["difference"], *row[metric]["ci95"]],
                                     [historical["difference"], *historical["ci95"]], key))
        comparisons[key] = row
    seed_differences = {str(seed): metrics[f"mlp_C1_seed{seed}"]["mae_dex"] - metrics[f"mlp_C2_seed{seed}"]["mae_dex"] for seed in frozen["seeds"]}
    primary = comparisons["ridge_C1_minus_C2"]["mae_dex"]
    secondary = comparisons["mlp_C1_minus_C2"]["mae_dex"]
    success = bool(primary["difference"] >= .01 and primary["ci95"][0] > 0
                   and secondary["difference"] > 0 and sum(value > 0 for value in seed_differences.values()) >= 2)
    require(success == expected["primary_success"], "Frozen acceptance decision changed")
    require(components == frozen["counts"]["test_components"], "Bootstrap component population changed")
    return comparisons, seed_differences, success, {
        "bootstrap_matches_frozen": True,
        "bootstrap_max_abs_error_dex": max(errors),
        "bootstrap_replicates": 1000,
        "bootstrap_seed": 20261005,
        "bootstrap_unit": "whole connected components sampled uniformly with replacement; metrics weight objects",
    }


def _direction(effect):
    """Classify a paired difference (first minus second error) by its interval."""
    low, high = effect["ci95"]
    # Differences below the replay's own agreement tolerance carry no sign.
    if max(abs(low), abs(high), abs(effect["difference"])) <= TOLERANCE:
        return "equal"
    if low > TOLERANCE:
        return "second_better"
    if high < -TOLERANCE:
        return "second_worse"
    return "inconclusive"


def _effect_cell(effect):
    return f"{effect['difference']:+.4g} [{effect['ci95'][0]:+.4g}, {effect['ci95'][1]:+.4g}]"


def _markdown(study):
    counts, verification = study["counts"], study["verification"]
    require(study["primary_success"] is False, "Report wording assumes the frozen primary criterion was not met")
    primary = study["comparisons"]["ridge_C1_minus_C2"]["mae_dex"]
    mlp = study["comparisons"]["mlp_C1_minus_C2"]["mae_dex"]
    metrics = study["metrics"]
    table = "\n".join(
        f"| {family} | {label} | {metrics[f'{family}_{group}']['mae_dex']:.9f} | {metrics[f'{family}_{group}']['rmse_dex']:.9f} |"
        for family in ("ridge", "mlp") for group, label in GROUP_LABELS.items() if f"{family}_{group}" in metrics)
    seeds = study["mlp_individual_seed_C1_minus_C2_mae_dex"]
    positive_seeds = sum(value > 0 for value in seeds.values())
    wording = {"equal": "数值等同（低于复算容差）", "second_better": "后者误差更小，区间不含零",
               "second_worse": "后者误差更大，区间不含零", "inconclusive": "区间含零，未显示差别"}
    comparison_rows, notable = [], []
    for family, first, second in COMPARISONS:
        row = study["comparisons"][f"{family}_{first}_minus_{second}"]
        role = COMPARISON_ROLES[first, second]
        if (first, second) == ("C1", "C2"):
            role = ("主要比较：" if family == "ridge" else "稳健性核查：") + role
        mae, rmse = row["mae_dex"], row["rmse_dex"]
        comparison_rows.append(f"| {family} | {first} − {second} | {role} | {_effect_cell(mae)} | {wording[_direction(mae)]} "
                               f"| {_effect_cell(rmse)} | {wording[_direction(rmse)]} |")
        if _direction(mae) == "second_worse":
            notable.append(f"- **后者更差（不利方向）**：{family} 的 {first} − {second}（{role}），ΔMAE = {_effect_cell(mae)} dex，"
                           f"区间整体小于零，即{GROUP_PHRASES[second]}，其测试 MAE 高于{GROUP_PHRASES[first]}。")
        elif _direction(mae) == "second_better":
            notable.append(f"- 后者更好：{family} 的 {first} − {second}（{role}），ΔMAE = {_effect_cell(mae)} dex，"
                           f"区间整体大于零，即{GROUP_PHRASES[second]}，其测试 MAE 低于{GROUP_PHRASES[first]}。")
    comparison_table = "\n".join(comparison_rows)
    notable_text = "\n".join(notable) if notable else "- 没有任何一项比较的 MAE 区间不含零。"
    redundancy = study["tidal_feature_redundancy"]
    return f"""# NewtonNet × SDSS：冻结实验复算报告

**已完成真实模型复算；主要收益判据未通过，尚未证明加入潮汐指标改善恒星形成率预测。** 本结果为后续探索实验内的分组留出评估（EXPLORATORY），不能作为独立确认或发表就绪的证据。

本次读取已冻结的模型权重，重新调用原14参数紧凑幂律网络的引力加速度前向计算和 autograd 空间导数，按目标先对完整潮汐张量求和再取范数。解析对照采用相同伴星、方向、单位及汇总。新算出的潮汐量输入磁盘权重中的 ridge 与全部固定种子的 SFR 多层感知机；没有训练或按测试结果选模型。

## 样本与误差

目标 {counts['targets']:,} 个，有向伴星对 {counts['pairs']:,} 条；训练 {counts['train']:,}、验证 {counts['validation']:,}、测试 {counts['test']:,} 个。测试集含 {counts['test_components']:,} 个连通组件。所有物体标识符作为字符串保留，已复核冻结哈希划分及完整已保存邻接图的组件隔离。

| SFR 预测器 | 输入 | MAE（dex） | RMSE（dex） |
|---|---|---:|---:|
{table}

B 只含 r 波段绝对星等 Mr，按协议仅拟合 ridge。C0 含目标光度、恒星质量、红移、半光径和光纤覆盖。C1 已包含目标光度、恒星质量、红移、半光径、光纤覆盖，以及普通邻居数量、距离、质量比和方向统计。C2 额外加入解析潮汐；C3 额外加入冻结网络潮汐。这里的 SFR MLP 与计算引力的14参数网络是两个不同模块。标签是目录中的 log10[SFR/(Msun/yr)]，未重复取对数。

## 主要比较与结论

按原协议，主要效应为 **ridge 的 C1 MAE − C2 MAE**，正数表示加入潮汐后误差下降。本次为 {primary['difference']:+.9f} dex；95% 组件配对 bootstrap 区间为 [{primary['ci95'][0]:+.9f}, {primary['ci95'][1]:+.9f}] dex。这未达到预定至少 +0.01 dex 且区间下限大于零的要求。

MLP 的同方向集成效应为 {mlp['difference']:+.9f} dex，其95%区间为 [{mlp['ci95'][0]:+.9f}, {mlp['ci95'][1]:+.9f}] dex；还保留了“至少两个固定初值方向为正”的稳健性要求，本次 {len(seeds)} 个固定初值中有 {positive_seeds} 个为正。全部比较使用原来的1,000次整组件配对重采样及种子20261005，没有重选阈值。

C2 与 C3 的近等价验证了两条引力计算路径的数值一致性，并不意味着额外的天体物理信息或预测提升。引力计算的数值误差不能解释为恒星形成率的真实精度，也不能沿用理想力学实验的0.0001%口径。

## 全部预定比较

下表列出本次结果中的全部 {len(comparison_rows)} 项预定配对比较，包括对加入邻居或潮汐不利的结果。差值为前者误差减后者误差，单位 dex；正值表示后者测试误差更小，负值表示后者误差更大。除 C2 − C3 的等价性检查外，后者是输入更多的一组。方括号内为同一组件配对 bootstrap 的95%区间。

| SFR 预测器 | 前者 − 后者 | 协议角色 | ΔMAE [95%区间] | MAE 方向 | ΔRMSE [95%区间] | RMSE 方向 |
|---|---|---|---:|---|---:|---|
{comparison_table}

MAE 区间不含零的比较：

{notable_text}

其余比较的 MAE 区间包含零或数值等同。这些比较没有做多重比较校正，属于同一探索性分组留出评估内的描述；任何一项区间不含零，都不构成因果证据、独立确认或发表依据。

## 统计功效限制：潮汐量与基线输入近乎共线

在 {redundancy['test_targets']} 个测试目标上，用 C1 的 {len(redundancy['baseline_features'])} 个基线输入对解析潮汐量 `log_tide_analytic` 做带截距的样本内最小二乘拟合，R² = {redundancy['test_linear_r2']:.4f}。其中 {redundancy['single_neighbour_test_targets']} 个目标只有一个伴星，其潮汐量等于 log10(√6) + log_sum_massratio + 3·log_radius − 3·log_min_rp，是三个 C1 输入的固定线性组合（R² = {redundancy['single_neighbour_linear_r2']:.4f}，最大偏差 {redundancy['single_neighbour_identity_max_abs_error_dex']:.1e} dex）。

因此主要比较（C1 − C2）几乎没有统计功效去发现潮汐量带来的额外信息。在这种冗余下本来就难以出现改善，所以未见改善既不能说明潮汐与恒星形成率无关，也不能作为两者有关的证据。以上数值由本次复算从冻结输入直接算出。

## 复算与来源验证

已核验 {verification['verified_bundle_files']} 个固定文件及其原始冻结清单。逐对象预测与原保存结果的最大绝对差为 {verification['prediction_max_abs_error_dex']:.3g} dex；重新生成的潮汐特征最大差为 {verification['tidal_feature_max_abs_error_dex']:.3g} dex；bootstrap比较最大差为 {verification['bootstrap_max_abs_error_dex']:.3g} dex。

数据包 SHA-256：`{verification['bundle_manifest_sha256']}`。原引力权重 SHA-256：`{verification['original_physics_weights_sha256']}`。

本次CPU环境：Python {verification['runtime']['python']}；NumPy {verification['runtime']['numpy']}；pandas {verification['runtime']['pandas']}；PyTorch {verification['runtime']['torch']}；Astropy {verification['runtime']['astropy']}；PyArrow {verification['runtime']['pyarrow']}。环境版本如与原训练不同，以已通过的逐对象数值一致性检验为本次可复算证据。

## 科学边界

- 原目录标签曾在此前研究中被查看；组件隔离只能避免本实验的邻接泄漏，不能消除历史信息暴露。
- 潮汐量使用投影距离、恒星质量点源和光学半光径，不能当作真实三维、含暗物质的总引力场，也不模拟气体或恒星形成过程。
- 当前光谱邻居不完整，55角秒限制不能恢复巡天完备性。目录 SFR 还含孔径修正、推断不确定性及与光度和质量共享的系统误差。
- 早期PhysicsNet已有中心力、交换对称与成对叠加结构，力幅值与惯性响应用较自由的 MLP 学习。原紧凑幂律网络保留这些物理结构，把可学习的力与惯性响应收窄为14参数模型；新增强先验是幂律函数族，而非首次加入中心力或对称性。
- 本次核验准备好的输入、已保存完整边集和模型；未重新获取母目录或重新审核全部原始天区选择。因此不宣称因果效应、独立观测确认或发表就绪。

观测来源：[SDSS DR12](https://www.sdss3.org/dr12/) 与 [MPA-JHU SFR 方法](https://wwwmpa.mpa-garching.mpg.de/SDSS/DR7/sfrs.html)。完整研究选择与原始参考文献保存在数据包的 `coupling/docs/FROZEN_PROTOCOL.md` 中。
"""


def run_replay(bundle_dir=BUNDLE_DIR):
    """Recompute fixed evidence, return finite JSON data, and write no artifacts."""
    root = Path(bundle_dir).resolve(strict=True)
    verification = verify_bundle(root)
    hashes = read_json(root / "manifest.json")["sha256"]
    frozen = read_json(root / "coupling/models/FROZEN.json")
    require(frozen["newtonnet_sfr_gradient"] is False and frozen["test_metrics_used_for_selection"] is False, "Frozen study design changed")
    torch.set_num_threads(1)
    features = pd.read_parquet(root / "coupling/data/coupling_features.parquet")
    pairs = pd.read_parquet(root / "coupling/data/primary_pairs_with_tensors.parquet")
    edges = pd.read_parquet(root / "coupling/data/group_graph_edges.parquet")
    labels = pd.read_csv(root / "coupling/data/training_labels_and_split.csv", dtype={"objID": str, "component_id": str})
    verification.update(_validate_inputs(features, pairs, edges, labels))
    counts = {name: int((features.split == name).sum()) for name in ("train", "validation", "test")}
    counts["test_components"] = int(features.loc[features.split == "test", "component_id"].nunique())
    require(counts == frozen["counts"], "Frozen sample counts changed")
    counts.update({"targets": len(features), "pairs": len(pairs)})
    bridge = _bridge(root, hashes)
    metadata = bridge.metadata()
    original_metadata = read_json(root / "coupling/results/feature_preparation.json")["original_newton_metadata"]
    for key in ("physical_G_kpc_km2_s2_Msun",):
        _max_error(metadata[key], original_metadata[key], key, 1e-15)
    require(metadata["default_units"]["mass_solar"] == 1e10 and metadata["default_units"]["length_kpc"] == 25, "Frozen physical scales changed")
    fresh, tide_verification = _recompute_tides(bridge, features, pairs)
    verification.update(tide_verification)
    redundancy = _tide_redundancy(fresh, frozen)
    limitations = [*LIMITATIONS, _redundancy_limitation(redundancy)]
    predictions, metrics, prediction_verification = _predict(root, fresh, labels, frozen, hashes)
    verification.update(prediction_verification)
    comparisons, seed_differences, success, bootstrap_verification = _comparisons(root, predictions, metrics, hashes, frozen)
    verification.update(bootstrap_verification)
    # Detect changes during replay as well as before reading any executable code.
    verify_bundle(root)
    verification.update({
        "no_training_performed": True,
        "runtime": {"python": platform.python_version(), "numpy": np.__version__, "pandas": pd.__version__,
                    "torch": str(torch.__version__), "astropy": astropy.__version__, "pyarrow": pyarrow.__version__},
        "original_training_runtime": frozen["runtime"],
        "raw_catalogue_selection_reaudited": False,
    })
    variants = {"C1": "baseline", "C2": "analytic", "C3": "neural"}
    rows = [{"key": f"{family}_{group}", "family": family, "variant": variants[group],
             "mae_dex": metrics[f"{family}_{group}"]["mae_dex"], "rmse_dex": metrics[f"{family}_{group}"]["rmse_dex"]}
            for family in ("ridge", "mlp") for group in variants]
    study = {
        "study_id": STUDY_ID, "counts": counts, "model_rows": rows,
        "metrics": metrics, "comparisons": comparisons, "primary_success": success,
        "primary_comparison": "ridge_C1_minus_C2", "primary_threshold_mae_dex": .01,
        "mlp_individual_seed_C1_minus_C2_mae_dex": seed_differences,
        "tidal_feature_redundancy": redundancy,
        "verification": verification, "limitations": limitations,
        "source": {"kind": "frozen_observational_exploratory_replay", "catalogue": "SDSS DR12 legacy MPA-JHU",
                   "gravity_model": "CompactPhysicsNet, 14-parameter power-law model, frozen seed 427",
                   "sfr_target": "catalogue sfr_tot_p50 = log10[SFR/(Msun/yr)]", "gravity_metadata": metadata,
                   "urls": ["https://www.sdss3.org/dr12/", "https://wwwmpa.mpa-garching.mpg.de/SDSS/DR7/sfrs.html"]},
    }
    result = {
        "success": True, "__tool_status__": "EXPLORATORY", "analysis_status": "exploratory",
        "publication_ready": False, "__do_not_claim__": True,
        "data_origin": "cached_real",
        "source_urls": study["source"]["urls"],
        "publication_gate_reasons": ["exploratory_internal_grouped_test", "historical_labels_already_exposed",
                                     "projected_stellar_mass_proxy", "no_external_validation"],
        "claim_scope": "Recomputed frozen derived local observational sample, not a fresh archive query. Post-primary exploratory internal grouped test; numerical replay only, no independent or causal confirmation.",
        "reasons": limitations, "newton_sfr": study, "markdown": _markdown(study),
        "predictions_csv": predictions.to_csv(index=False),
    }
    _finite(result, "output")
    return result
