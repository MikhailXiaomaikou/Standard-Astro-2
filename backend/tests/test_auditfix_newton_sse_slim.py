"""Audit fixes N1/N1b: SSE slimming must keep the frozen-replay card renderable.

The fixture is a trimmed copy of a real ``replay_newton_sfr`` result captured on
2026-12-03. Scientific values, flags, hashes and the Chinese report are verbatim.
Only bulk that the slimmer drops anyway was shortened: per-seed metrics,
per-model error detail, gravity metadata, and the 292-row prediction CSV, which
``_replay_result`` rebuilds to its real size by repeating its first rows.
"""

from __future__ import annotations

import copy
import json

import pytest

from app.services.agent_runtime import sse
from app.services.agent_runtime.sse import _slim_tool_result_for_sse
from app.services.result_provenance import normalize_tool_result

STUDY = "sdss_newton_sfr_20261004"
VERIFIED_FLAGS = ("all_frozen_hashes_match", "predictions_match_frozen", "metrics_match_frozen",
                  "bootstrap_matches_frozen", "no_graph_split_leakage")

_CAPTURED = r'''
{
 "success": true,
 "__tool_status__": "EXPLORATORY",
 "analysis_status": "exploratory",
 "publication_ready": false,
 "__do_not_claim__": true,
 "data_origin": "cached_real",
 "source_urls": ["https://www.sdss3.org/dr12/", "https://wwwmpa.mpa-garching.mpg.de/SDSS/DR7/sfrs.html"],
 "publication_gate_reasons": ["exploratory_internal_grouped_test", "historical_labels_already_exposed", "projected_stellar_mass_proxy", "no_external_validation"],
 "claim_scope": "Recomputed frozen derived local observational sample, not a fresh archive query. Post-primary exploratory internal grouped test; numerical replay only, no independent or causal confirmation.",
 "reasons": ["Historical labels were already exposed; this is a post-primary exploratory internal grouped test.", "The tide is a projected stellar-mass point-source proxy, not the true three-dimensional or total-mass gravitational field.", "Catalogue SFR is an inferred label with aperture and shared photometric systematics, not ground truth.", "Observed spectroscopic neighbours are incomplete; the 55-arcsec cut does not restore survey completeness.", "The frozen compact 14-parameter model restricts the learned force and inertia functions to a power-law family; the earlier flexible-MLP PhysicsNet already had central-force, exchange-symmetry and pair-superposition structure.", "Numerical gravity agreement does not establish SFR accuracy, causal influence, or independent astronomical confirmation.", "This replay verifies the saved graph, prepared inputs and frozen predictions; it does not reacquire or repeat selection of the full raw catalogue.", "On the 292-target test split the analytic tidal feature is almost a linear function of the 11 C1 baseline inputs (in-sample least-squares R^2 = 0.9968); for the 257 single-neighbour targets it equals a fixed linear combination of log mass ratio, log radius and log separation (R^2 = 1.0000, maximum deviation 1.8e-15 dex). The primary C1-versus-C2 comparison therefore has very little power to detect information added by the tidal feature; its null result is not evidence for or against a tidal dependence of SFR."],
 "newton_sfr": {
  "study_id": "sdss_newton_sfr_20261004",
  "counts": {"train": 1416, "validation": 295, "test": 292, "test_components": 223, "targets": 2003, "pairs": 2224},
  "model_rows": [{"key": "ridge_C1", "family": "ridge", "variant": "baseline", "mae_dex": 0.17962061388109965, "rmse_dex": 0.2798698336781145}, {"key": "ridge_C2", "family": "ridge", "variant": "analytic", "mae_dex": 0.1798910114810408, "rmse_dex": 0.28008196989654033}, {"key": "ridge_C3", "family": "ridge", "variant": "neural", "mae_dex": 0.1798910114810408, "rmse_dex": 0.2800819698965404}, {"key": "mlp_C1", "family": "mlp", "variant": "baseline", "mae_dex": 0.17665839165791175, "rmse_dex": 0.2790470288445976}, {"key": "mlp_C2", "family": "mlp", "variant": "analytic", "mae_dex": 0.17793952274241587, "rmse_dex": 0.27771261974522776}, {"key": "mlp_C3", "family": "mlp", "variant": "neural", "mae_dex": 0.17793952274241587, "rmse_dex": 0.27771261974522776}],
  "metrics": {"ridge_B": {"n": 292, "mae_dex": 0.18711375881276213, "rmse_dex": 0.29630460701113487, "r2": 0.4822495019419816, "median_bias_dex": -0.040035084213854405, "residual_p16_dex": -0.23356657363241165, "residual_p84_dex": 0.14107576313723855}, "ridge_C0": {"n": 292, "mae_dex": 0.17474046464850373, "rmse_dex": 0.2750753048439325, "r2": 0.5537821666616922, "median_bias_dex": -0.036192259788449935, "residual_p16_dex": -0.23459818273188726, "residual_p84_dex": 0.11207857709543732}, "ridge_C1": {"n": 292, "mae_dex": 0.17962061388109965, "rmse_dex": 0.2798698336781145, "r2": 0.538091561163506, "median_bias_dex": -0.046225817790509896, "residual_p16_dex": -0.22406427577658966, "residual_p84_dex": 0.13378239476731654}},
  "comparisons": {"ridge_B_minus_C0": {"mae_dex": {"difference": 0.012373294164258392, "ci95": [0.0014392174700103566, 0.023018877852716554]}, "rmse_dex": {"difference": 0.02122930216720237, "ci95": [0.005621711509661017, 0.03466572416295671]}}, "ridge_C0_minus_C1": {"mae_dex": {"difference": -0.004880149232595915, "ci95": [-0.010733913019651766, 0.0021482622262252106]}, "rmse_dex": {"difference": -0.004794528834182021, "ci95": [-0.01102768237137541, 0.0021483428226902928]}}, "ridge_C1_minus_C2": {"mae_dex": {"difference": -0.00027039759994115786, "ci95": [-0.0009359368522833623, 0.0003638969708471586]}, "rmse_dex": {"difference": -0.00021213621842580688, "ci95": [-0.0008911439253183176, 0.00039322799481583817]}}, "ridge_C0_minus_C3": {"mae_dex": {"difference": -0.005150546832537073, "ci95": [-0.011209464758393009, 0.002121020846671493]}, "rmse_dex": {"difference": -0.005006665052607884, "ci95": [-0.011313141953753006, 0.0018410325917270782]}}, "ridge_C2_minus_C3": {"mae_dex": {"difference": 0.0, "ci95": [-5.551115123125783e-17, 2.7755575615628914e-17]}, "rmse_dex": {"difference": -5.551115123125783e-17, "ci95": [-5.551115123125783e-17, 5.551115123125783e-17]}}, "mlp_C0_minus_C1": {"mae_dex": {"difference": -0.002764384716652718, "ci95": [-0.006557525305884078, 0.0008240952619964011]}, "rmse_dex": {"difference": -0.00275325146748423, "ci95": [-0.005646627685653211, 0.00015905287005909622]}}, "mlp_C1_minus_C2": {"mae_dex": {"difference": -0.0012811310845041168, "ci95": [-0.003223020370678483, 0.000658885990598983]}, "rmse_dex": {"difference": 0.0013344090993698265, "ci95": [-0.0010078033852688058, 0.0035284482781386696]}}, "mlp_C0_minus_C3": {"mae_dex": {"difference": -0.004045515801156835, "ci95": [-0.008063636373727558, -0.00025863861036429117]}, "rmse_dex": {"difference": -0.0014188423681144036, "ci95": [-0.00497236607680246, 0.0023847407632320494]}}, "mlp_C2_minus_C3": {"mae_dex": {"difference": 0.0, "ci95": [-2.7755575615628914e-17, 2.7755575615628914e-17]}, "rmse_dex": {"difference": 0.0, "ci95": [-5.551115123125783e-17, 5.551115123125783e-17]}}},
  "primary_success": false,
  "primary_comparison": "ridge_C1_minus_C2",
  "primary_threshold_mae_dex": 0.01,
  "mlp_individual_seed_C1_minus_C2_mae_dex": {"6173": -0.0017608379973930999, "14973": -0.0037423028281564352, "27183": 0.0009889567614057848},
  "tidal_feature_redundancy": {"feature": "log_tide_analytic", "baseline_features": ["Mr", "log_mass", "z", "log_radius", "fiber_fraction_r", "ln1p_n_neighbors", "log_min_rp", "log_sum_massratio", "mean_log_rp", "mean_dv_over500", "angular_A2"], "method": "in-sample ordinary least squares with intercept on the held-out test split", "test_targets": 292, "test_linear_r2": 0.9968320906092122, "single_neighbour_test_targets": 257, "single_neighbour_linear_r2": 1.0, "single_neighbour_identity": "log10(sqrt(6)) + log_sum_massratio + 3*log_radius - 3*log_min_rp", "single_neighbour_identity_max_abs_error_dex": 1.7763568394002505e-15},
  "verification": {"bundle_manifest_sha256": "60209b0c35d160eb606099c740471aa02ac05b38138a47c4aeac1a2236d25e71", "verified_bundle_files": 67, "verified_original_frozen_references": 52, "all_frozen_hashes_match": true, "ignored_os_metadata_files": [], "original_model_manifest_sha256": "d66a47c3048d3c5ed25414ba87c71e96f6bbb92c16a3d60a5a9a563fdeb65b07", "original_physics_weights_sha256": "45387c3f94bd470bc9b1ce81dff15c3699f9a5c2f09dffe5d59901b582b396b6", "no_graph_split_leakage": true, "graph_edges_recomputed": 8731, "graph_participating_nodes": 15099, "identifiers_preserved_as_strings": true, "split_hash_verified": true, "input_units_and_selection_verified": true, "all_pairs_in_original_training_domain": true, "original_forward_and_autograd_executed": true, "tidal_feature_max_abs_error_dex": 8.881784197001252e-16, "analytic_newtonnet_Q_max_relative_difference": 1.0880185641326534e-14, "analytic_tensor_units_max_relative_error": 1.0716256647137293e-15, "aggregation": "Frobenius norm after summing the full dimensionless tidal tensors", "predictions_match_frozen": true, "metrics_match_frozen": true, "prediction_max_abs_error_dex": 6.661338147750939e-16, "prediction_errors_by_model_dex": {"ridge_B": 9.71445146547012e-17, "ridge_C0": 3.3306690738754696e-16, "mlp_C0_seed6173": 2.220446049250313e-16}, "metric_max_abs_error": 1.5265566588595902e-16, "predictors_executed": 21, "bootstrap_matches_frozen": true, "bootstrap_max_abs_error_dex": 1.0755285551056204e-16, "bootstrap_replicates": 1000, "bootstrap_seed": 20261005, "bootstrap_unit": "whole connected components sampled uniformly with replacement; metrics weight objects", "no_training_performed": true, "runtime": {"python": "3.12.3", "numpy": "2.5.3", "pandas": "3.0.6", "torch": "2.14.1+cu130", "astropy": "8.0.1", "pyarrow": "25.0.1"}, "original_training_runtime": {"python": "3.12.14", "numpy": "2.3.5", "pandas": "2.2.3", "torch": "2.14.1"}, "raw_catalogue_selection_reaudited": false},
  "limitations": ["Historical labels were already exposed; this is a post-primary exploratory internal grouped test.", "The tide is a projected stellar-mass point-source proxy, not the true three-dimensional or total-mass gravitational field.", "Catalogue SFR is an inferred label with aperture and shared photometric systematics, not ground truth.", "Observed spectroscopic neighbours are incomplete; the 55-arcsec cut does not restore survey completeness.", "The frozen compact 14-parameter model restricts the learned force and inertia functions to a power-law family; the earlier flexible-MLP PhysicsNet already had central-force, exchange-symmetry and pair-superposition structure.", "Numerical gravity agreement does not establish SFR accuracy, causal influence, or independent astronomical confirmation.", "This replay verifies the saved graph, prepared inputs and frozen predictions; it does not reacquire or repeat selection of the full raw catalogue.", "On the 292-target test split the analytic tidal feature is almost a linear function of the 11 C1 baseline inputs (in-sample least-squares R^2 = 0.9968); for the 257 single-neighbour targets it equals a fixed linear combination of log mass ratio, log radius and log separation (R^2 = 1.0000, maximum deviation 1.8e-15 dex). The primary C1-versus-C2 comparison therefore has very little power to detect information added by the tidal feature; its null result is not evidence for or against a tidal dependence of SFR."],
  "source": {"kind": "frozen_observational_exploratory_replay", "catalogue": "SDSS DR12 legacy MPA-JHU", "gravity_model": "CompactPhysicsNet, 14-parameter power-law model, frozen seed 427", "sfr_target": "catalogue sfr_tot_p50 = log10[SFR/(Msun/yr)]", "gravity_metadata": {"original_frozen_sha256": {"compact_model.py": "e8183488c1d29c0d9247d0524371cd33033d11d4eddccb6d925a0c91db29de9f", "experiments/compact/compact.pt": "45387c3f94bd470bc9b1ce81dff15c3699f9a5c2f09dffe5d59901b582b396b6"}, "SFR_used": false}, "urls": ["https://www.sdss3.org/dr12/", "https://wwwmpa.mpa-garching.mpg.de/SDSS/DR7/sfrs.html"]}
 },
 "markdown": "# NewtonNet × SDSS：冻结实验复算报告\n\n**已完成真实模型复算；主要收益判据未通过，尚未证明加入潮汐指标改善恒星形成率预测。** 本结果为后续探索实验内的分组留出评估（EXPLORATORY），不能作为独立确认或发表就绪的证据。\n\n本次读取已冻结的模型权重，重新调用原14参数紧凑幂律网络的引力加速度前向计算和 autograd 空间导数，按目标先对完整潮汐张量求和再取范数。解析对照采用相同伴星、方向、单位及汇总。新算出的潮汐量输入磁盘权重中的 ridge 与全部固定种子的 SFR 多层感知机；没有训练或按测试结果选模型。\n\n## 样本与误差\n\n目标 2,003 个，有向伴星对 2,224 条；训练 1,416、验证 295、测试 292 个。测试集含 223 个连通组件。所有物体标识符作为字符串保留，已复核冻结哈希划分及完整已保存邻接图的组件隔离。\n\n| SFR 预测器 | 输入 | MAE（dex） | RMSE（dex） |\n|---|---|---:|---:|\n| ridge | B：仅 Mr（光度参照） | 0.187113759 | 0.296304607 |\n| ridge | C0：目标自身控制量 | 0.174740465 | 0.275075305 |\n| ridge | C1：普通邻居控制 | 0.179620614 | 0.279869834 |\n| ridge | C2：加入解析潮汐 | 0.179891011 | 0.280081970 |\n| ridge | C3：加入冻结网络潮汐 | 0.179891011 | 0.280081970 |\n| mlp | C0：目标自身控制量 | 0.173894007 | 0.276293777 |\n| mlp | C1：普通邻居控制 | 0.176658392 | 0.279047029 |\n| mlp | C2：加入解析潮汐 | 0.177939523 | 0.277712620 |\n| mlp | C3：加入冻结网络潮汐 | 0.177939523 | 0.277712620 |\n\nB 只含 r 波段绝对星等 Mr，按协议仅拟合 ridge。C0 含目标光度、恒星质量、红移、半光径和光纤覆盖。C1 已包含目标光度、恒星质量、红移、半光径、光纤覆盖，以及普通邻居数量、距离、质量比和方向统计。C2 额外加入解析潮汐；C3 额外加入冻结网络潮汐。这里的 SFR MLP 与计算引力的14参数网络是两个不同模块。标签是目录中的 log10[SFR/(Msun/yr)]，未重复取对数。\n\n## 主要比较与结论\n\n按原协议，主要效应为 **ridge 的 C1 MAE − C2 MAE**，正数表示加入潮汐后误差下降。本次为 -0.000270398 dex；95% 组件配对 bootstrap 区间为 [-0.000935937, +0.000363897] dex。这未达到预定至少 +0.01 dex 且区间下限大于零的要求。\n\nMLP 的同方向集成效应为 -0.001281131 dex，其95%区间为 [-0.003223020, +0.000658886] dex；还保留了“至少两个固定初值方向为正”的稳健性要求，本次 3 个固定初值中有 1 个为正。全部比较使用原来的1,000次整组件配对重采样及种子20261005，没有重选阈值。\n\nC2 与 C3 的近等价验证了两条引力计算路径的数值一致性，并不意味着额外的天体物理信息或预测提升。引力计算的数值误差不能解释为恒星形成率的真实精度，也不能沿用理想力学实验的0.0001%口径。\n\n## 全部预定比较\n\n下表列出本次结果中的全部 9 项预定配对比较，包括对加入邻居或潮汐不利的结果。差值为前者误差减后者误差，单位 dex；正值表示后者（输入更多的一组）测试误差更小，负值表示后者误差更大。方括号内为同一组件配对 bootstrap 的95%区间。\n\n| SFR 预测器 | 前者 − 后者 | 协议角色 | ΔMAE [95%区间] | MAE 方向 | ΔRMSE [95%区间] | RMSE 方向 |\n|---|---|---|---:|---|---:|---|\n| ridge | B − C0 | 目标属性的增益，不涉及邻居或潮汐 | +0.01237 [+0.001439, +0.02302] | 后者误差更小，区间不含零 | +0.02123 [+0.005622, +0.03467] | 后者误差更小，区间不含零 |\n| ridge | C0 − C1 | 次要比较：普通邻居信息 | -0.00488 [-0.01073, +0.002148] | 区间含零，未显示差别 | -0.004795 [-0.01103, +0.002148] | 区间含零，未显示差别 |\n| ridge | C1 − C2 | 主要比较：解析潮汐超出普通邻居描述的收益 | -0.0002704 [-0.0009359, +0.0003639] | 区间含零，未显示差别 | -0.0002121 [-0.0008911, +0.0003932] | 区间含零，未显示差别 |\n| ridge | C0 − C3 | 次要比较：完整连接路径相对目标控制 | -0.005151 [-0.01121, +0.002121] | 区间含零，未显示差别 | -0.005007 [-0.01131, +0.001841] | 区间含零，未显示差别 |\n| ridge | C2 − C3 | 等价性检查：解析与网络引力路径 | +0 [-5.551e-17, +2.776e-17] | 数值等同（低于复算容差） | -5.551e-17 [-5.551e-17, +5.551e-17] | 数值等同（低于复算容差） |\n| mlp | C0 − C1 | 次要比较：普通邻居信息 | -0.002764 [-0.006558, +0.0008241] | 区间含零，未显示差别 | -0.002753 [-0.005647, +0.0001591] | 区间含零，未显示差别 |\n| mlp | C1 − C2 | 稳健性核查：解析潮汐超出普通邻居描述的收益 | -0.001281 [-0.003223, +0.0006589] | 区间含零，未显示差别 | +0.001334 [-0.001008, +0.003528] | 区间含零，未显示差别 |\n| mlp | C0 − C3 | 次要比较：完整连接路径相对目标控制 | -0.004046 [-0.008064, -0.0002586] | 后者误差更大，区间不含零 | -0.001419 [-0.004972, +0.002385] | 区间含零，未显示差别 |\n| mlp | C2 − C3 | 等价性检查：解析与网络引力路径 | +0 [-2.776e-17, +2.776e-17] | 数值等同（低于复算容差） | +0 [-5.551e-17, +5.551e-17] | 数值等同（低于复算容差） |\n\nMAE 区间不含零的比较：\n\n- 后者更好：ridge 的 B − C0（目标属性的增益，不涉及邻居或潮汐），ΔMAE = +0.01237 [+0.001439, +0.02302] dex，区间整体大于零，即仅含目标自身控制量的 C0，其测试 MAE 低于仅含 Mr 的 B。\n- **后者更差（不利方向）**：mlp 的 C0 − C3（次要比较：完整连接路径相对目标控制），ΔMAE = -0.004046 [-0.008064, -0.0002586] dex，区间整体小于零，即完整路径 C3（普通邻居统计加冻结网络潮汐），其测试 MAE 高于仅含目标自身控制量的 C0。\n\n其余比较的 MAE 区间包含零或数值等同。这些比较没有做多重比较校正，属于同一探索性分组留出评估内的描述；任何一项区间不含零，都不构成因果证据、独立确认或发表依据。\n\n## 统计功效限制：潮汐量与基线输入近乎共线\n\n在 292 个测试目标上，用 C1 的 11 个基线输入对解析潮汐量 `log_tide_analytic` 做带截距的样本内最小二乘拟合，R² = 0.9968。其中 257 个目标只有一个伴星，其潮汐量等于 log10(√6) + log_sum_massratio + 3·log_radius − 3·log_min_rp，是三个 C1 输入的固定线性组合（R² = 1.0000，最大偏差 1.8e-15 dex）。\n\n因此主要比较（C1 − C2）几乎没有统计功效去发现潮汐量带来的额外信息。在这种冗余下本来就难以出现改善，所以未见改善既不能说明潮汐与恒星形成率无关，也不能作为两者有关的证据。以上数值由本次复算从冻结输入直接算出。\n\n## 复算与来源验证\n\n已核验 67 个固定文件及其原始冻结清单。逐对象预测与原保存结果的最大绝对差为 6.66e-16 dex；重新生成的潮汐特征最大差为 8.88e-16 dex；bootstrap比较最大差为 1.08e-16 dex。\n\n数据包 SHA-256：`60209b0c35d160eb606099c740471aa02ac05b38138a47c4aeac1a2236d25e71`。原引力权重 SHA-256：`45387c3f94bd470bc9b1ce81dff15c3699f9a5c2f09dffe5d59901b582b396b6`。\n\n本次CPU环境：Python 3.12.3；NumPy 2.5.3；pandas 3.0.6；PyTorch 2.14.1+cu130；Astropy 8.0.1；PyArrow 25.0.1。环境版本如与原训练不同，以已通过的逐对象数值一致性检验为本次可复算证据。\n\n## 科学边界\n\n- 原目录标签曾在此前研究中被查看；组件隔离只能避免本实验的邻接泄漏，不能消除历史信息暴露。\n- 潮汐量使用投影距离、恒星质量点源和光学半光径，不能当作真实三维、含暗物质的总引力场，也不模拟气体或恒星形成过程。\n- 当前光谱邻居不完整，55角秒限制不能恢复巡天完备性。目录 SFR 还含孔径修正、推断不确定性及与光度和质量共享的系统误差。\n- 早期PhysicsNet已有中心力、交换对称与成对叠加结构，力幅值与惯性响应用较自由的 MLP 学习。原紧凑幂律网络保留这些物理结构，把可学习的力与惯性响应收窄为14参数模型；新增强先验是幂律函数族，而非首次加入中心力或对称性。\n- 本次核验准备好的输入、已保存完整边集和模型；未重新获取母目录或重新审核全部原始天区选择。因此不宣称因果效应、独立观测确认或发表就绪。\n\n观测来源：[SDSS DR12](https://www.sdss3.org/dr12/) 与 [MPA-JHU SFR 方法](https://wwwmpa.mpa-garching.mpg.de/SDSS/DR7/sfrs.html)。完整研究选择与原始参考文献保存在数据包的 `coupling/docs/FROZEN_PROTOCOL.md` 中。\n",
 "predictions_csv": "objID,component_id,split,plate,z,Mr,petro_snr,fiber_fraction_r,n_neighbors,log_tide_analytic,log_tide_newtonnet,observed_log_sfr,ridge_B,ridge_C0,mlp_C0_seed6173,mlp_C0_seed14973,mlp_C0_seed27183,mlp_C0,ridge_C1,mlp_C1_seed6173,mlp_C1_seed14973,mlp_C1_seed27183,mlp_C1,ridge_C2,mlp_C2_seed6173,mlp_C2_seed14973,mlp_C2_seed27183,mlp_C2,ridge_C3,mlp_C3_seed6173,mlp_C3_seed14973,mlp_C3_seed27183,mlp_C3\n1237648705676444008,1237648705676444008,test,345,0.05464794,-20.607028670481306,143.61164521724547,0.23069054222090285,1,-3.9941282888125254,-3.994128288812528,0.317159,0.17657743335929568,0.24708568039839365,0.31261032249832665,0.30891589108014395,0.3101171228907885,0.3105477788230864,0.19923252448888637,0.3218439398168549,0.31994291348068093,0.3058980639181357,0.31589497240522385,0.1989148354411808,0.3442392401794586,0.30444029556597063,0.33139000359822546,0.3266898464478849,0.1989148354411809,0.3442392401794586,0.30444029556597063,0.33139000359822546,0.3266898464478849\n1237648720144040094,1237648720144040094,test,269,0.04726475,-20.21888920446936,49.03139967744603,0.12433432836615711,1,-4.459583625843709,-4.459583625843712,-0.05127244,0.02438267370341768,-0.07125575676401244,-0.07259065597629898,-0.08326032888932805,-0.052058463145887565,-0.06930314933717154,-0.041252530152168745,-0.08660532590516479,-0.06633283420553072,-0.09913764588959964,-0.08402526866676503,-0.03976160209006839,-0.0810641832578052,-0.11402027181614298,-0.10775139177991819,-0.10094528228462211,-0.039761602090068376,-0.08106418325780522,-0.11402027181614297,-0.1077513917799182,-0.10094528228462213\n"
}
'''


def _replay_result(rows: int = 292) -> dict:
    result = json.loads(_CAPTURED)
    header, *sample = result["predictions_csv"].splitlines()
    result["predictions_csv"] = "\n".join([header, *(sample[index % len(sample)] for index in range(rows))]) + "\n"
    return result


def _card_state(payload: dict) -> str:
    # Mirrors the gate in frontend/src/pages/Chat/AutoToolResult.tsx.
    if payload.get("text_release") in {"withheld", "pending"}:
        return "withheld"
    if payload.get("error"):
        return "error"
    if payload.get("success") is not True or not isinstance(payload.get("newton_sfr"), dict):
        return "unverified"
    return "verified"


def test_live_stream_payload_keeps_the_verified_replay_card():
    source = normalize_tool_result("replay_newton_sfr", _replay_result(), tool_input={"study": STUDY})
    assert len(json.dumps(source, default=str)) > 150_000  # sanity: slimming must engage
    untouched = copy.deepcopy(source)

    slim = _slim_tool_result_for_sse(source)

    assert slim["__preview__"] is True and slim["__original_size__"] > 150_000
    assert _card_state(slim) == "verified"
    study, full = slim["newton_sfr"], source["newton_sfr"]
    for key in ("study_id", "counts", "model_rows", "comparisons", "primary_success", "primary_comparison",
                "primary_threshold_mae_dex", "mlp_individual_seed_C1_minus_C2_mae_dex",
                "tidal_feature_redundancy", "limitations"):
        assert study[key] == full[key], key
    assert study["study_id"] == STUDY and study["primary_success"] is False
    assert len(study["model_rows"]) == 6 and len(study["comparisons"]) == 9
    # The unfavourable control comparison must reach the browser too.
    assert study["comparisons"]["mlp_C0_minus_C3"]["mae_dex"]["ci95"][1] < 0
    checks = study["verification"]
    for key in VERIFIED_FLAGS:
        assert checks[key] is True, key
    for key in ("bundle_manifest_sha256", "original_physics_weights_sha256", "original_model_manifest_sha256",
                "verified_bundle_files", "runtime", "prediction_max_abs_error_dex"):
        assert checks[key] == full["verification"][key], key
    assert study["source"]["urls"] == full["source"]["urls"]
    assert slim["markdown"] == source["markdown"] and "C0 − C3" in slim["markdown"]

    # Scope and honesty flags travel with the numbers.
    assert slim["__do_not_claim__"] is True and slim["publication_ready"] is False
    assert slim["__tool_status__"] == "EXPLORATORY" and slim["analysis_status"] == "exploratory"
    for key in ("claim_scope", "publication_gate_reasons", "source_urls", "data_origin"):
        assert slim[key] == source[key], key

    # Bulk is announced, never shipped partially.
    assert "predictions_csv" not in slim
    assert slim["predictions_csv__preview__"] == {
        "n_chars": len(source["predictions_csv"]), "n_rows": 292, "truncated": True}
    assert study["__stream_omitted__"] == [
        "metrics", "source.gravity_metadata", "verification.prediction_errors_by_model_dex"]
    assert "metrics" not in study and "gravity_metadata" not in study["source"]
    assert "prediction_errors_by_model_dex" not in checks

    # Existing lineage preservation is unchanged.
    assert slim["provenance"] == sse._bounded_provenance_for_sse(source["provenance"])
    assert slim["reproducibility"] == source["reproducibility"]
    assert len(json.dumps(slim, default=str)) < 40_000
    assert source == untouched  # shared with actions and session persistence


def test_oversized_study_or_report_is_withheld_whole_never_truncated():
    result = _replay_result()
    result["newton_sfr"]["limitations"] = ["x" * 40_000]
    result["markdown"] = "报告" * 10_000
    slim = _slim_tool_result_for_sse(result)
    # Fail closed: no half study (the card then shows "not verified"), no cut report.
    assert "newton_sfr" not in slim and _card_state(slim) == "unverified"
    assert slim["newton_sfr__preview__"] == {"n_keys": len(result["newton_sfr"]), "truncated": True}
    assert "markdown" not in slim
    assert slim["markdown__preview__"] == {"n_chars": 20_000, "truncated": True}
    assert slim["__do_not_claim__"] is True and slim["publication_ready"] is False


def test_complete_small_prediction_table_is_not_replaced_by_a_marker():
    result = _replay_result(rows=2)
    assert len(result["predictions_csv"]) <= 2_000 < 8_000 < len(json.dumps(result))
    slim = _slim_tool_result_for_sse(result)
    assert slim["predictions_csv"] == result["predictions_csv"]
    assert "predictions_csv__preview__" not in slim


def test_results_of_other_tools_keep_their_slim_shape():
    result = {"success": True, "analysis_status": "SUCCESS", "publication_ready": True,
              "markdown": "# report", "claim_scope": "x", "row_count": 900,
              "rows": [{"value": index} for index in range(900)], "stdout": "s" * 5_000}
    slim = _slim_tool_result_for_sse(result)
    assert set(slim) == {"success", "analysis_status", "row_count", "rows__preview__", "stdout",
                         "__preview__", "__original_size__"}
    assert slim["rows__preview__"] == {"n_items": 900, "truncated": True}
    assert slim["stdout"] == "s" * 2_000 + "…[truncated]"


def _not_run(count: int) -> list[dict]:
    return [{"kind": "dataset", "key": f"dataset_{index}", "reason": "not registered for this model"}
            for index in range(count)]


@pytest.mark.parametrize("status", ["RESEARCH_MATRIX_READY", "RESEARCH_MATRIX_PARTIAL",
                                    "RESEARCH_MATRIX_DIAGNOSTIC", "RESEARCH_PLAN_READY"])
def test_inputs_not_run_survive_plan_and_matrix_slimming(status):
    result = {"success": True, "analysis_status": status, "inputs_not_run": _not_run(3),
              "research_plan": {"steps": ["x" * 9_000]},
              "matrix": [{"label": "cell", "model": "lcdm", "result": {"parameters": {"H0": 67.4}}, "pad": "x" * 9_000}]}
    slim = _slim_tool_result_for_sse(result)
    assert slim["__preview__"] is True
    assert slim["inputs_not_run"] == _not_run(3)
    assert "inputs_not_run__preview__" not in slim
    assert result["inputs_not_run"] == _not_run(3)


def test_inputs_not_run_are_kept_without_a_matrix_and_bounded_with_a_count():
    long_reason = "r" * 2_000
    entries = _not_run(80)
    entries[0] = {"kind": "dataset", "key": "dataset_0", "reason": long_reason}
    entries[1] = {"kind": "combination", "key": ["dataset_a", "dataset_b"], "reason": "do_not_combine_with"}
    result = {"success": False, "analysis_status": "RESEARCH_MATRIX_DIAGNOSTIC", "error": "nothing ran",
              "inputs_not_run": entries, "stdout": "x" * 9_000}
    slim = _slim_tool_result_for_sse(result)
    assert "matrix" not in slim
    assert len(slim["inputs_not_run"]) == 50
    assert slim["inputs_not_run"][0] == {"kind": "dataset", "key": "dataset_0", "reason": "r" * 500}
    assert slim["inputs_not_run"][1] == entries[1]
    assert slim["inputs_not_run"][2:] == _not_run(50)[2:]
    # More were requested than the wire copy shows: say how many.
    assert slim["inputs_not_run__preview__"] == {"n_items": 80, "truncated": True}
    assert len(json.dumps(slim)) < 12_000
