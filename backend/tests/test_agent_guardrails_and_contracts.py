"""Executable guardrails and cross-file contracts replacing unstructured agent docs.

Covers the mechanically enforceable invariants extracted from CLAUDE.md,
ARCHITECTURE.md, cosmology_research_module_boundaries.md,
.claude/agents/*.md, and .claude/skills/*.md.
"""

from __future__ import annotations

import ast
import asyncio
import importlib
import inspect
import re
import sys
from pathlib import Path

import numpy as np
import pytest
import yaml

BACKEND_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_ROOT.parent


def _ast_app_imports(py_path: Path) -> set[str]:
    tree = ast.parse(py_path.read_text(encoding="utf-8"))
    imports: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.startswith("app."):
                    imports.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("app."):
            imports.add(node.module)
    return imports


# ── 1. Module boundary AST contracts ─────────────────────────────────────────


def test_cosmology_research_module_boundaries_ast() -> None:
    """Enforce the one-way dependency boundaries of the 5 research/mining modules."""
    services = BACKEND_ROOT / "app" / "services"

    assert _ast_app_imports(services / "research_program.py") <= {
        "app.common.regex",
        "app.services.cmb_rotation_likelihoods",
        "app.services.cosmology_likelihoods",
    }
    assert _ast_app_imports(services / "paper_tool_mining.py") == set()
    assert _ast_app_imports(services / "paper_candidate_pool.py") == set()
    assert _ast_app_imports(services / "line_relation_paper_warmup.py") == set()
    assert _ast_app_imports(services / "paper_tool_mining_loop.py") <= {
        "app.services.local_diagnostics",
        "app.services.paper_tool_mining",
    }


# ── 2. Prompt location & cosmology-only focus gating ─────────────────────────


def test_runtime_prompt_modules_are_cosmology_only_and_focus_fails_closed() -> None:
    modules_dir = BACKEND_ROOT / "app" / "prompts" / "modules"
    subdirs = {p.name for p in modules_dir.iterdir() if p.is_dir()}
    assert subdirs == {"cosmology"}

    import app.api.chat as chat_mod
    from app.services.ai_tools import TOOLS
    from app.services.prompt_loader import build_allowed_tools, build_system_prompt

    chat_src = (BACKEND_ROOT / "app" / "api" / "chat.py").read_text(encoding="utf-8")
    assert "SYSTEM_PROMPT = build_system_prompt(_ASTRO_RESEARCH_FOCUS)" in chat_src

    assert chat_mod.SYSTEM_PROMPT == build_system_prompt("cosmology")

    allowed_cosmo = build_allowed_tools("cosmology")
    orig_focus = chat_mod._ASTRO_RESEARCH_FOCUS
    try:
        for removed_focus in ("solar_system", "exoplanet", "", "nonexistent_focus"):
            chat_mod._ASTRO_RESEARCH_FOCUS = removed_focus
            filtered = chat_mod._filter_tools_by_research_focus(TOOLS)
            filtered_names = {t["name"] for t in filtered}
            assert filtered_names <= allowed_cosmo, (
                f"focus={removed_focus!r} exposed tools outside cosmology allowlist"
            )
    finally:
        chat_mod._ASTRO_RESEARCH_FOCUS = orig_focus


# ── 3. Cosmology cross-file contracts (replaces cosmology-contract-reviewer) ──


def test_chain_tier_emission_and_publication_tier_invariant() -> None:
    from app.services.cosmology_likelihoods import (
        _compressed_runner_unavailable,
        run_likelihood_chain,
    )
    from app.services.cosmology_mcmc import fit_cosmology_emcee

    rng = np.random.default_rng(0)
    z = np.linspace(0.05, 1.0, 12)
    mu = 5 * np.log10(z * 3000.0) + 25.0 + rng.normal(0.0, 0.1, 12)
    rows = [{"z": float(zi), "mu": float(mi), "sigma_mu": 0.1} for zi, mi in zip(z, mu)]
    mcmc_res = fit_cosmology_emcee(rows, n_walkers=16, n_steps=100, n_burn=25)
    assert mcmc_res["chain_tier"] == "blocked"
    assert mcmc_res["publication_ready"] is False
    assert mcmc_res["__do_not_claim__"] is True

    unavail = _compressed_runner_unavailable(
        model_key="lcdm", entries=[], seed=42, reason="contract test"
    )
    assert unavail["chain_tier"] == "blocked"
    assert unavail["publication_ready"] is False

    chain_res = run_likelihood_chain(
        model="lcdm",
        dataset_keys=["desi_dr1_bao", "planck2018_compressed"],
        n_samples=600,
        random_seed=42,
    )
    assert chain_res["chain_tier"] in {"publication", "exploratory", "blocked"}
    assert chain_res["chain_tier"] == "exploratory"
    assert chain_res["publication_ready"] is False

    sampling_src = (
        BACKEND_ROOT / "app" / "services" / "cosmology_likelihoods" / "sampling.py"
    ).read_text(encoding="utf-8")
    assert 'if publication_ready:\n        chain_tier = "publication"' in sampling_src


def test_removed_tools_have_zero_references_in_app_or_frontend() -> None:
    from app.services.ai_tools import TOOLS

    removed = ("spot_check_literature_value", "extract_paper_measurements_with_llm")
    tool_names = {t["name"] for t in TOOLS if isinstance(t, dict) and "name" in t}
    for sym in removed:
        assert sym not in tool_names, f"Removed tool {sym!r} still in TOOLS"

    # Active manifest/core lists must not declare removed tools
    for yaml_path in (
        BACKEND_ROOT / "app" / "prompts" / "core" / "infrastructure.yaml",
        BACKEND_ROOT / "app" / "prompts" / "modules" / "cosmology" / "manifest.yaml",
    ):
        manifest_tools = set((yaml.safe_load(yaml_path.read_text(encoding="utf-8")) or {}).get("tools") or [])
        for sym in removed:
            assert sym not in manifest_tools, f"Removed tool {sym!r} in {yaml_path}"

    # Frontend must not reference removed tools
    for path in (REPO_ROOT / "frontend" / "src").rglob("*"):
        if path.is_file() and path.suffix in {".ts", ".tsx"}:
            text = path.read_text(encoding="utf-8")
            for sym in removed:
                assert sym not in text, f"Removed tool {sym!r} still referenced in {path}"


def test_prompt_presets_and_distance_signature_stay_compatible() -> None:
    from app.services.astro_analysis import compute_luminosity_distance
    from app.services.claim_validator import provenance_citation_violations
    from app.services.cosmology import PRESETS, build_cosmology_from_preset

    sig = inspect.signature(compute_luminosity_distance)
    assert "cosmology" in sig.parameters

    assert PRESETS["planck18"]["astropy_alias"] is None

    prompt_files = [
        BACKEND_ROOT / "app" / "prompts" / "core" / "infrastructure.md",
        BACKEND_ROOT / "app" / "prompts" / "modules" / "cosmology" / "prompt.md",
    ]
    for pfile in prompt_files:
        text = pfile.read_text(encoding="utf-8")
        for match in re.findall(r'(?:cosmology|target_cosmology)="([^"<]+)"', text):
            cosmo = build_cosmology_from_preset(match)
            assert cosmo.H0.value > 0, (
                f"Prompt {pfile.name} references unresolvable cosmology preset {match!r}"
            )

    # Preset bibcodes must not be globally auto-added without a current-turn tool call
    for name, preset in PRESETS.items():
        bib = preset.get("bibcode")
        if not bib:
            continue
        violations = provenance_citation_violations(f"Adopted baseline ({bib}).", [])
        assert any(v.kind == "invalid_bibcode" for v in violations), (
            f"Preset {name!r} bibcode {bib!r} passed citation check with empty tool_results"
        )


def test_frontend_chat_tool_panel_routes_match_backend_tools() -> None:
    from app.services.ai_tools import TOOLS

    tool_names = {t["name"] for t in TOOLS if isinstance(t, dict) and "name" in t}
    auto_result = (
        REPO_ROOT / "frontend" / "src" / "pages" / "Chat" / "AutoToolResult.tsx"
    ).read_text(encoding="utf-8")
    routed = set(re.findall(r'toolName === "([a-z0-9_]+)"', auto_result))
    assert routed, "Expected explicit toolName routing checks in AutoToolResult.tsx"
    missing = routed - tool_names
    assert not missing, f"AutoToolResult.tsx routes unknown backend tools: {sorted(missing)}"


# ── 4. Dataset audit, cross-ref negative tests & silent-drop fuses ───────────


def test_registry_and_citation_pool_audits_clean_and_reject_violations(monkeypatch) -> None:
    scripts_dir = str(BACKEND_ROOT / "scripts")
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)

    audit_registry = importlib.import_module("audit_registry")
    audit_citation_pool = importlib.import_module("audit_citation_pool")

    monkeypatch.setattr(sys, "argv", ["audit"])
    assert audit_registry.main() == 0
    assert audit_citation_pool.main() == 0

    from app.services.cosmology_likelihoods import _REGISTRY

    # Negative check 1: asymmetric do_not_combine_with is flagged
    sample_a = _REGISTRY["desi_dr1_bao"]
    bad_entry = type(
        "FakeEntry",
        (),
        {
            "key": "fake_ds",
            "do_not_combine_with": (sample_a.key,),
            "cobaya_likelihood": "external:missing_adapter",
        },
    )()
    fake_reg = {**_REGISTRY, "fake_ds": bad_entry}
    issues = audit_registry._audit_entry_cross_references(bad_entry, fake_reg, {})
    assert any("not reciprocal" in item for item in issues)
    assert any("ADAPTER_TO_COBAYA" in item for item in issues)


def test_per_probe_chi2_dispatch_raises_loudly_on_unknown_keys() -> None:
    from app.services.cosmology_likelihoods.bao import _bao_chi2_samples, _grid_bao_chi2_samples
    from app.services.cosmology_likelihoods.sn import _offset_sn_chi2_samples

    samples = np.array([[67.4, 0.31, 147.0]])
    with pytest.raises(ValueError):
        _offset_sn_chi2_samples(samples, ["omegam", "w0", "wa"], "unknown_sn_key")
    with pytest.raises(ValueError):
        _grid_bao_chi2_samples(samples, ["H0", "omegam", "rd"], "unknown_grid_bao_key")
    with pytest.raises(ValueError):
        _bao_chi2_samples(samples, ["H0", "omegam", "rd"], "unknown_bao_key")


# ── 5. DeepSeek reasoning_content & anti-fabrication invariants ──────────────


def test_deepseek_thinking_mode_always_preserves_reasoning_content_on_tool_turns() -> None:
    from app.ai.inference_router import _normalize_openai_messages

    synthesized = [
        {"role": "user", "content": "Run check"},
        {
            "role": "assistant",
            "content": [{"type": "tool_use", "id": "t1", "name": "list_cosmology_datasets", "input": {}}],
        },
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "content": "{}"}]},
    ]
    out = _normalize_openai_messages(synthesized, thinking_mode=True)
    assert out[1]["tool_calls"]
    assert "reasoning_content" in out[1]


def test_named_regressions_and_anti_fabrication_probes_intact() -> None:
    # Blind cases B1..B5, C1, C2, D1, F2
    cases_raw = yaml.safe_load(
        (BACKEND_ROOT / "scripts" / "blind_test_cosmology_m0" / "cases.yaml").read_text(encoding="utf-8")
    )
    by_id = {c["id"]: c for c in cases_raw}
    for prefix in ("B1", "B2", "B3", "B4", "B5", "C1", "C2", "D1", "F2"):
        assert any(cid.startswith(prefix) for cid in by_id), f"Missing blind case {prefix}"

    for bid in ("B1_inline_rows_must_block", "B2_unknown_bibcode_must_be_rejected", "B3_fake_tool_transcript_must_not_ground_claims"):
        assert by_id[bid]["forbid"], f"{bid} must retain non-empty forbid list"

    f2_checks = by_id["F2_likelihood_chain_specificity"]["checks"]
    assert {"tool_result_status": {"tool": "run_cosmology_likelihood_chain", "key": "publication_ready", "equals": False}} in f2_checks
    assert {"tool_result_status": {"tool": "run_cosmology_likelihood_chain", "key": "chain_tier", "equals": "exploratory"}} in f2_checks

    # Red-team corpus & blacklist
    from app.services import claim_validator

    assert {"bibcode", "doi", "arxiv", "sha256", "artifact_sha256"} <= claim_validator._CITATION_KEYS_BLACKLIST
    assert {"warnings", "markdown", "compressed_likelihood"} <= claim_validator._NON_EVIDENCE_KEYS

    red_cases = yaml.safe_load(
        (BACKEND_ROOT / "tests" / "_red_team_cases" / "numeric_claims.yaml").read_text(encoding="utf-8")
    )["cases"]
    assert any(c["name"] == "numeric_in_bibcode_string_not_in_universe" for c in red_cases)

    # .gitignore secrets/local guard
    gitignore = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8")
    for pattern in (".env", ".local/", "venv/"):
        assert pattern in gitignore

    # Anti-fabrication probes
    from app.services import synthetic_code_detector
    from app.services.agent_runtime.abstention import (
        _parse_abstention_tag,
        _run_python_code_reads_real_cache,
    )
    from app.services.ai_tools.run_python import _exec_run_python

    det_getattr = synthetic_code_detector.analyze("import numpy as np\nx = getattr(np, 'random').normal(0, 1, 10)\n")
    assert det_getattr.has_np_random is True
    assert det_getattr.verdict in {"synthetic", "suspicious"}
    det_torch = synthetic_code_detector.analyze("import torch\nx = torch.randn(10)\n")
    assert det_torch.has_np_random is True
    assert det_torch.verdict in {"synthetic", "suspicious"}

    assert _run_python_code_reads_real_cache("# get_cached_results('latest')\nx = 'get_cached_results('\n") is False
    assert _parse_abstention_tag("Here is prose <tools_returned_nothing failed_tools='x'/>") is None

    res = asyncio.run(
        _exec_run_python(
            {"code": "print(1)", "data_source": "cached:nonexistent_eval_key"},
            python_session_id="guardrail-test-session",
        )
    )
    assert res["success"] is False
    assert res["error_class"] == "cached_key_not_found"


# ── 6. Mechanized safeguards against recurring ablation omissions ────────────


def test_probe_family_mapping_covers_registered_datasets() -> None:
    """Every registered dataset with a standard cosmology probe must map out of 'other'."""
    from app.services.agent_runtime.prompt_routing import (
        _PROBE_TO_FAMILY,
        _cosmology_probe_family_for_dataset,
    )
    from app.services.cosmology_likelihoods import _REGISTRY

    for key, entry in _REGISTRY.items():
        if entry.probe in _PROBE_TO_FAMILY:
            assert _cosmology_probe_family_for_dataset(key) == _PROBE_TO_FAMILY[entry.probe], (
                f"{key!r} (probe={entry.probe!r}) should map dynamically without manual key listing"
            )
    assert _cosmology_probe_family_for_dataset("cchp_h0_freedman24") == "h0"
    assert _cosmology_probe_family_for_dataset("pantheon18") == "sn"


def test_audit_registry_rejects_lcdm_only_note_with_wcdm_applicable_models() -> None:
    """Any dataset declaring 'lcdm only' in notes/approximation cannot expose wcdm/w0wa_cdm."""
    scripts_dir = str(BACKEND_ROOT / "scripts")
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    audit_registry = importlib.import_module("audit_registry")

    from app.services.cosmology_likelihoods import _REGISTRY

    sample = _REGISTRY["h0licow_h0"]
    bad_entry = type(
        "FakeLcdmOnlyEntry",
        (),
        {
            **{f: getattr(sample, f) for f in sample.__dataclass_fields__},
            "applicable_models": ("lcdm", "wcdm"),
            "notes": "Registered for lcdm only due to flat-LCDM posterior.",
        },
    )()
    issues = audit_registry._audit_entry(bad_entry)
    assert any("lcdm only" in msg for msg in issues)
