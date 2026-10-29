"""Closed workflow definitions; every scientific operation uses existing tools."""

from __future__ import annotations

import hashlib
import importlib.metadata
from pathlib import Path

from app.services.research_tasks.contracts import AnchorInputs, BaoInputs, GalaxyAbsmagSfrInputs, NewtonSfrInputs, Union3Inputs, tool_input

WORKFLOWS = {"h0_anchor_comparison", "desi_dr2_bao_lcdm", "union3_registered", "galaxy_absmag_sfr", "newton_sfr_replay"}
GALAXY_SCOPE = (
    "Exploratory relation between r-band absolute magnitude and star-formation rate on a "
    "user-uploaded galaxy catalog. The catalog provenance is user-declared, the sample is "
    "magnitude limited rather than volume limited, and derived absolute magnitudes carry no "
    "K-correction. No new measurement or publication-ready claim is made."
)
BAO_SCOPE = (
    "DESI DR2 BAO-only flat LCDM study using the registered released mean vector "
    "and covariance. No independent H0 measurement is claimed. "
    "Numerical results remain exploratory unless the original complete publication gate passes."
)


def normalize_inputs(workflow: str, inputs: dict) -> dict:
    if workflow == "newton_sfr_replay":
        return NewtonSfrInputs.model_validate(inputs).model_dump()
    if workflow == "h0_anchor_comparison":
        return AnchorInputs.model_validate(inputs).model_dump()
    if workflow == "desi_dr2_bao_lcdm":
        return BaoInputs.model_validate(inputs).model_dump()
    if workflow == "union3_registered":
        return Union3Inputs.model_validate(inputs).model_dump(mode="json")
    if workflow == "galaxy_absmag_sfr":
        return GalaxyAbsmagSfrInputs.model_validate(inputs).model_dump()
    raise ValueError("Unsupported research task workflow")


def step_definitions(workflow: str, inputs: dict, *, title: str | None = None) -> list[dict]:
    normalized = normalize_inputs(workflow, inputs)
    if workflow == "newton_sfr_replay":
        return [{"key": "replay_newton_sfr", "tool_name": "replay_newton_sfr",
                 "inputs": normalized, "dependencies": [], "position": 0}]
    if workflow == "union3_registered":
        items = [("submit_registered", "union3_registered_audit", normalized),
                 ("primary_compute", "union3_primary_worker", normalized),
                 ("independent_verification", "union3_independent_verification", {}),
                 ("review_and_pack", "union3_review_and_evidence_pack", {})]
        return [{"key": key, "tool_name": tool, "inputs": args,
                 "dependencies": [previous[0] for previous in items[:position]], "position": position}
                for position, (key, tool, args) in enumerate(items)]
    if workflow == "h0_anchor_comparison":
        return [{"key": "compare_anchors", "tool_name": "compare_luminosity_distances",
                 "inputs": tool_input(normalized), "dependencies": [], "position": 0}]
    if workflow == "galaxy_absmag_sfr":
        items = [
            ("analyze_relation", "analyze_galaxy_absmag_sfr", dict(normalized)),
            ("evidence_graph", "build_evidence_graph", {}),
            ("verify_facts", "verify_research_facts", {"final_reply": GALAXY_SCOPE}),
            ("export_report", "export_research_report", {"title": title or "Galaxy absolute magnitude vs SFR research record"}),
        ]
        return [{"key": key, "tool_name": tool, "inputs": args,
                 "dependencies": [previous[0] for previous in items[:position]], "position": position}
                for position, (key, tool, args) in enumerate(items)]
    selected = {"model": normalized["model"], "dataset_keys": [normalized["dataset"]]}
    items = [
        ("plan_research", "plan_research_program", {"question": "Study DESI DR2 BAO only with flat LCDM; produce an exploratory report."}),
        ("prepare_likelihood", "build_cosmology_likelihood", selected),
        ("run_matrix", "run_research_matrix", {"random_seed": normalized["random_seed"], "n_samples": normalized["n_samples"]}),
        ("evidence_graph", "build_evidence_graph", {}),
        ("verify_facts", "verify_research_facts", {"final_reply": BAO_SCOPE}),
        ("export_report", "export_research_report", {"title": title or "DESI DR2 BAO-only LCDM research record"}),
    ]
    return [{"key": key, "tool_name": tool, "inputs": args,
             "dependencies": [previous[0] for previous in items[:position]], "position": position}
            for position, (key, tool, args) in enumerate(items)]


def runtime_manifest(workflow: str) -> dict:
    """Pin code, scientific defaults, vendored data and numerical library versions.

    These are replay pins, not scientific attestations. Source validation and
    scientific gates still run inside the existing executors.
    """
    backend = Path(__file__).resolve().parents[3]
    services = backend / "app" / "services"
    paths = [services / "cosmology.py", services / "result_provenance.py",
             services / "ai_tools" / "__init__.py", services / "ai_tools" / "sample_export.py",
             Path(__file__), services / "research_tasks" / "contracts.py",
             services / "research_tasks" / "coordinator.py"]
    if workflow == "desi_dr2_bao_lcdm":
        paths.extend(sorted((services / "cosmology_likelihoods").glob("*.py")))
        paths.extend([services / "ai_tools_cosmology.py", services / "ai_tools_research.py",
                      services / "research_program.py",
                      backend / "data" / "cosmology" / "desi_dr2_bao" / "mean.txt",
                      backend / "data" / "cosmology" / "desi_dr2_bao" / "cov.txt"])
    if workflow == "galaxy_absmag_sfr":
        paths.extend([services / "ai_tools" / "galaxy_relations.py", services / "astro_statistics.py",
                      services / "ai_tools_research.py", services / "research_program.py",
                      backend / "app" / "storage.py"])
    if workflow == "union3_registered":
        paths.extend([services / "union3_research_loop.py", services / "worker_protocol.py",
                      services / "research_tasks" / "formal.py", services / "research_tasks" / "budgets.py",
                      services / "research_tasks" / "control.py"])
    if workflow == "newton_sfr_replay":
        paths.extend(sorted((services / "newton_sfr").glob("*.py")))
        paths.extend([services / "ai_tools" / "newton_sfr.py",
                      services / "research_tasks" / "projection.py",
                      backend / "requirements-newton-sfr.txt"])
    files = {str(path.relative_to(backend)): hashlib.sha256(path.read_bytes()).hexdigest() for path in paths}
    versions = {}
    for name in ("numpy", "scipy", "astropy", "emcee"):
        try:
            versions[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            versions[name] = "unavailable"
    manifest = {"protocol": "standard-astro-task/2", "workflow": workflow, "files": files, "libraries": versions}
    if workflow == "newton_sfr_replay":
        from app.services.ai_tools.newton_sfr import replay_runtime_manifest
        manifest["newton_sfr"] = replay_runtime_manifest()
    return manifest


def execution_input(step, predecessors: list[dict]) -> dict:
    args = dict(step.inputs)
    if step.tool_name == "run_research_matrix":
        # The coordinator supplies only verified predecessors from this exact
        # immutable plan. Do not let a planner change the registered preset's
        # probe scope, add another cell or enable an extended-model sampler.
        plans = [entry for entry in predecessors
                 if entry.get("tool") == "plan_research_program" and isinstance(entry.get("result"), dict)]
        plan = plans[0]["result"].get("research_plan") if len(plans) == 1 else None
        expected_matrix = [{"label": "BAO only", "dataset_keys": ["desi_dr2_bao"], "model": "lcdm", "baseline_only": False}]
        if (not isinstance(plan, dict) or plan.get("candidate_dataset_keys") != ["desi_dr2_bao"]
                or plan.get("model_families") != ["lcdm"] or plan.get("required_probes") != ["BAO"]
                or plan.get("research_question") != plans[0].get("input", {}).get("question")
                or plan.get("proposed_experiment_matrix") != expected_matrix):
            raise ValueError("Verified research plan must contain exactly the registered DESI DR2 BAO-only LCDM matrix cell")
        args["research_plan"] = plan
    if step.tool_name in {"build_evidence_graph", "verify_research_facts", "export_research_report"}:
        # This accumulator contains only verified jobs from this exact task
        # plan, never caller payload or old chat messages. It is not exposed
        # as a new chat turn's evidence.
        args["_turn_tool_results"] = predecessors
    return args
