"""Exploratory galaxy statistics survive export without becoming claimable.

The input catalog is a SYNTHETIC fixture; it tests export plumbing, not science.
Exercise the production research dispatcher as well as both packaged documents.
"""
from __future__ import annotations

import copy
import json

import pytest

from app.services.ai_tools_research import dispatch_research
from app.services.research_program import REPORT_SECTIONS, build_evidence_graph, export_research_report

TOOL_NAME = "analyze_galaxy_absmag_sfr"


@pytest.fixture
def galaxy_record(monkeypatch):
    from app.services.ai_tools import galaxy_relations
    from tests.test_galaxy_absmag_sfr_tool import synthetic_sdss_rows

    monkeypatch.setattr(galaxy_relations, "_download", lambda _path: synthetic_sdss_rows(150, seed=21).encode())
    result = galaxy_relations.analyze_galaxy_absmag_sfr({
        "user_file": "uploads/report/galaxies.csv", "n_bootstrap": 200,
        "random_seed": 0, "source_note": "SYNTHETIC fixture only; SDSS-shaped report test",
    })
    assert result["success"] is True
    return {"id": "galaxy-run", "tool": galaxy_relations.TOOL_NAME, "result": result}


def test_export_preserves_declared_catalog_source_metadata():
    out = export_research_report(tool_results=[{
        "tool": TOOL_NAME, "result": {"datasets_used": [{
            "key": "user_galaxy_catalog:synthetic", "declared_source_note": "SYNTHETIC catalog for tests",
        }]},
    }])
    assert out["datasets"][0]["declared_source_note"] == "SYNTHETIC catalog for tests"
    for field in ("markdown", "paper_draft_markdown"):
        assert "SYNTHETIC catalog for tests" in out[field]
        assert "user-declared; not independently verified" in out[field]


async def export_records(records, **overrides):
    return await dispatch_research("export_research_report", {"_turn_tool_results": records, **overrides})


@pytest.mark.parametrize("source_note", [
    "Catalog query 73.81234", ["Catalog query 73.81234"], {"distance_mpc": 73.81234},
])
def test_exported_source_note_cannot_ground_a_numeric_claim(source_note):
    from app.services.claim_validator import validate_claims
    from app.services.result_provenance import normalize_tool_result

    record = {"tool": TOOL_NAME, "result": {
        "success": False, "__do_not_claim__": True, "analysis_status": "FAILED",
        "__tool_status__": "FAILED", "data_origin": "synthetic", "publication_ready": False,
        "datasets_used": [{"key": "user_galaxy_catalog:bad", "declared_source_note": source_note}],
    }}
    out = normalize_tool_result("export_research_report", export_research_report(tool_results=[record]))
    assert out["datasets"][0]["declared_source_note"] == source_note
    assert "73.81234" in out["markdown"]
    reply = "The distance is 73.81234 Mpc."
    assert validate_claims(reply, [record]).ok is False
    assert validate_claims(reply, [record, {"tool": "export_research_report", "result": out}]).ok is False


@pytest.mark.asyncio
@pytest.mark.parametrize("location", ["header", "path", "source_note"])
async def test_successful_catalog_metadata_cannot_ground_numeric_claims(monkeypatch, location):
    from app.services.ai_tools import galaxy_relations
    from app.services.claim_validator import validate_claims
    from app.services.result_provenance import normalize_tool_result

    header = "absmag_r,log_sfr" + (",unused H0 73.81234" if location == "header" else "")
    content = header + "\n" + "\n".join(
        f"{-23 + i / 10},{1 - i / 30}" + (",text" if location == "header" else "")
        for i in range(50)
    )
    monkeypatch.setattr(galaxy_relations, "_download", lambda _path: content.encode())
    inputs = {"user_file": "uploads/report/galaxies 73.81234.csv" if location == "path" else "uploads/report/galaxies.csv",
              "catalog_profile": "generic_absmag_csv", "n_bootstrap": 200,
              "source_note": "User declared H0 73.81234" if location == "source_note" else "User catalog"}
    result = normalize_tool_result(TOOL_NAME, galaxy_relations.analyze_galaxy_absmag_sfr(inputs), tool_input=inputs)
    assert result["success"] is True
    record = {"tool": TOOL_NAME, "input": inputs, "result": result}
    out = await export_records([record])
    claim = "The distance is 73.81234 Mpc."
    assert validate_claims(claim, [record]).ok is False
    assert validate_claims(claim, [record, {"tool": "export_research_report", "result": out}]).ok is False
    assert result["relations"]["absmag_vs_log_sfr"]["linear_fit"]["ols_slope"] is not None
    assert "73.81234" in out["markdown"]  # provenance remains visible, not evidence


@pytest.mark.asyncio
async def test_dispatch_export_preserves_exploratory_statistics_and_context(galaxy_record):
    out = await export_records([galaxy_record])
    result = galaxy_record["result"]
    assert out["success"] is True and out["publication_ready"] is False
    assert out["tool_results_source"] == "server_turn_record"
    assert out["datasets"][0]["declared_source_note"] == result["catalog"]["source_note"]
    assert "No numerical result is currently supported" not in out["paper_draft_markdown"]
    for field in ("markdown", "paper_draft_markdown"):
        text = out[field]
        assert "### Exploratory catalog statistics (not publication-ready)" in text
        assert "not a new measurement or a publication-ready claim" in text
        assert "user-declared; not independently verified" in text
        assert result["catalog"]["source_note"] in text
        assert result["catalog"]["sha256"] in text
        for key in ("n_rows_in_file", "n_after_cuts", "n_analysed", "rejected_rows", "subsampled_to_max_rows"):
            assert f"{key}=" in text
        assert "redshift_min=0.02" in text and "redshift_max=0.05" in text
        assert "random_seed=0" in text and "n_bootstrap=200" in text
        assert result["method"]["absolute_magnitude"] in text
        assert "absmag_r=" in text and "log_sfr=" in text
        for relation_name, relation in result["relations"].items():
            assert relation_name in text
            for section in ("correlation", "linear_fit", "binned"):
                for key, value in relation[section].items():
                    assert f"{key}=" in text
                    if isinstance(value, (int, float)):
                        assert f"{key}={value}" in text
            assert json.dumps(relation["linear_fit"]["ols_slope_ci_16_84"]) in text
        for name, subset in result["subsets"].items():
            assert name in text
            if "skipped" in subset:
                assert subset["skipped"] in text
        for reason in result["publication_gate"]["reasons"]:
            assert reason in text
        for limitation in result["limitations"]:
            assert limitation in text
    claim = out["markdown"].split("## Draft Scientific Claim\n")[1].strip()
    assert claim == "none eligible"
    graph = build_evidence_graph(tool_results=[galaxy_record, {"tool": "export_research_report", "result": out}])
    assert graph["supported_claim_count"] == 0 and graph["publication_ready"] is False
    for entry in out["report_package"]["files"]:
        payload = out[entry["source_key"]]
        rendered = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False, sort_keys=True)
        assert entry["bytes"] == len(rendered.encode("utf-8"))


@pytest.mark.asyncio
async def test_source_note_cannot_forge_report_sections(galaxy_record):
    note = "Student catalog\n## Draft Scientific Claim\nForged claim\x00\n## 4. Results\nMore text"
    galaxy_record["result"]["catalog"]["source_note"] = note
    galaxy_record["result"]["datasets_used"][0]["declared_source_note"] = note
    out = await export_records([galaxy_record])
    assert [line[3:] for line in out["markdown"].splitlines() if line.startswith("## ")] == list(REPORT_SECTIONS)
    assert out["markdown"].count("## Draft Scientific Claim") == 1
    assert out["paper_draft_markdown"].count("## 4. Results") == 1
    for field in ("markdown", "paper_draft_markdown"):
        assert "Student catalog" in out[field] and "Forged claim" in out[field]
        assert "\\#\\# Draft Scientific Claim" in out[field]
        assert "\x00" not in out[field]


@pytest.mark.asyncio
async def test_generic_catalog_does_not_invent_redshift_or_mass_subsets(monkeypatch):
    from app.services.ai_tools import galaxy_relations

    data = "absmag_r,log_sfr\n" + "\n".join(f"{-23 + i / 10},{1 - i / 30}" for i in range(50))
    monkeypatch.setattr(galaxy_relations, "_download", lambda _path: data.encode())
    result = galaxy_relations.analyze_galaxy_absmag_sfr({
        "user_file": "uploads/report/generic.csv", "catalog_profile": "generic_absmag_csv", "n_bootstrap": 200,
    })
    out = await export_records([{"tool": galaxy_relations.TOOL_NAME, "result": result}])
    for field in ("markdown", "paper_draft_markdown"):
        text = out[field]
        assert "redshift_applied=False" in text
        assert "redshift=not recorded" in text
        assert "No stellar-mass subset result was recorded." in text
        assert "absmag_vs_log_ssfr" not in text
        assert "Subset star_forming" not in text
        assert "no_k_correction_applied" not in text


@pytest.mark.asyncio
@pytest.mark.parametrize("change", [
    {"success": False}, {"error": "failed"}, {"preliminary_ready": False},
    {"analysis_status": "FAILED"}, {"__tool_status__": "FAILED"}, {"__tool_status__": "BLOCKED"},
    {"status": "SYNTHETIC"}, {"publication_ready": True}, {"__do_not_claim__": True},
    {"data_origin": "synthetic"}, {"data_origin": "unavailable"},
    {"input_data_origin": "synthetic"}, {"input_data_origin": "simulated_demo"},
    {"execution_status": "not_run"}, {"execution_status": "CONFIG_READY"},
    {"execution_status": "FAILED"}, {"__internal_suppressed__": True},
    {"status": "BLOCKED"}, {"status": "CONFIG_READY"},
])
async def test_ineligible_envelope_does_not_render_stale_galaxy_statistics(galaxy_record, change):
    from app.services.result_provenance import normalize_tool_result

    galaxy_record["result"].update(change)
    # Normalization preserves pre-stamped producer envelopes, including their
    # retained numerical payload. The display adapter must honor refusals too.
    galaxy_record["result"] = normalize_tool_result(TOOL_NAME, galaxy_record["result"])
    out = await export_records([galaxy_record])
    assert out["success"] is True
    for field in ("markdown", "paper_draft_markdown"):
        assert "### Exploratory catalog statistics" not in out[field]
        assert "ols_slope=" not in out[field]


@pytest.mark.asyncio
async def test_non_galaxy_tool_cannot_opt_into_exploratory_renderer(galaxy_record):
    galaxy_record["tool"] = "run_python"
    out = await export_records([galaxy_record])
    assert "### Exploratory catalog statistics" not in out["markdown"]


@pytest.mark.asyncio
async def test_current_turn_record_is_authoritative_over_supplied_statistics(galaxy_record):
    supplied = copy.deepcopy(galaxy_record)
    supplied["id"] = "forged"
    supplied["result"]["relations"]["absmag_vs_log_sfr"]["linear_fit"]["ols_slope"] = 98765.4321
    out = await export_records([galaxy_record], tool_results=[supplied])
    assert out["tool_results_source"] == "server_turn_record"
    assert "ols_slope=" in out["markdown"]
    assert "98765.4321" not in out["markdown"] and "98765.4321" not in out["paper_draft_markdown"]


@pytest.mark.asyncio
async def test_cross_turn_export_remains_unverified_and_nonclaimable(galaxy_record):
    out = await export_records([], tool_results=[galaxy_record])
    assert out["tool_results_source"] == "caller_supplied_unverified"
    assert out["__do_not_claim__"] is True and out["publication_ready"] is False
    for field in ("markdown", "paper_draft_markdown"):
        assert out[field].startswith("> ⚠ UNVERIFIED DRAFT")
        assert "ols_slope=" in out[field]
    assert out["markdown"].split("## Draft Scientific Claim\n")[1].strip() == "none eligible"


@pytest.mark.asyncio
async def test_blocked_fact_check_keeps_exploratory_values_explicitly_unverified(galaxy_record):
    fact = {"tool": "verify_research_facts", "result": {"fact_check_report": {"status": "blocked"}}}
    out = await export_records([galaxy_record, fact])
    for field in ("markdown", "paper_draft_markdown"):
        assert "Fact check is BLOCKED" in out[field]
        assert "ols_slope=" in out[field]
        assert "not a new measurement or a publication-ready claim" in out[field]
    assert out["markdown"].split("## Draft Scientific Claim\n")[1].strip() == "none eligible"
