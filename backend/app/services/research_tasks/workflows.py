"""Two closed workflow definitions; every scientific operation uses existing tools."""

from __future__ import annotations

import hashlib
import importlib.metadata
from pathlib import Path

from app.services.research_tasks.contracts import AnchorInputs, BaoInputs, tool_input

WORKFLOWS = {"h0_anchor_comparison", "desi_dr2_bao_lcdm"}
BAO_SCOPE = (
    "DESI DR2 BAO-only flat LCDM study using the registered released mean vector "
    "and covariance. No independent H0 measurement is claimed. "
    "Numerical results remain exploratory unless the original complete publication gate passes."
)


def normalize_inputs(workflow: str, inputs: dict) -> dict:
    if workflow == "h0_anchor_comparison":
        return AnchorInputs.model_validate(inputs).model_dump()
    if workflow == "desi_dr2_bao_lcdm":
        return BaoInputs.model_validate(inputs).model_dump()
    raise ValueError("Unsupported research task workflow")


def step_definitions(workflow: str, inputs: dict, *, title: str | None = None) -> list[dict]:
    normalized = normalize_inputs(workflow, inputs)
    if workflow == "h0_anchor_comparison":
        return [{"key": "compare_anchors", "tool_name": "compare_luminosity_distances",
                 "inputs": tool_input(normalized), "dependencies": [], "position": 0}]
    selected = {"model": normalized["model"], "dataset_keys": [normalized["dataset"]]}
    items = [
        ("plan_research", "plan_research_program", {"question": "Study DESI DR2 BAO only with flat LCDM; produce an exploratory report."}),
        ("prepare_likelihood", "build_cosmology_likelihood", selected),
        ("run_likelihood", "run_cosmology_likelihood_chain", {**selected, "random_seed": normalized["random_seed"], "n_samples": normalized["n_samples"]}),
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
    files = {str(path.relative_to(backend)): hashlib.sha256(path.read_bytes()).hexdigest() for path in paths}
    versions = {}
    for name in ("numpy", "scipy", "astropy", "emcee"):
        try:
            versions[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            versions[name] = "unavailable"
    return {"protocol": "standard-astro-task/1", "workflow": workflow, "files": files, "libraries": versions}


def execution_input(step, predecessors: list[dict]) -> dict:
    args = dict(step.inputs)
    if step.tool_name in {"build_evidence_graph", "verify_research_facts", "export_research_report"}:
        # This accumulator contains only verified jobs from this exact task
        # plan, never caller payload or old chat messages. It is not exposed
        # as a new chat turn's evidence.
        args["_turn_tool_results"] = predecessors
    return args
