"""galaxy_absmag_sfr research-task workflow (undergraduate semester adapter).

Uses the shared task_store fixture; the catalog is a SYNTHETIC fixture that
only exercises the task plumbing. Locks: strict server-owned inputs, the fixed
four-step plan over existing tools, a real end-to-end run on SQLite through the
production dispatcher with owner-scoped file access, the read-only exploratory
projection, plan revisions that re-run without touching the earlier version,
and refusal of another account's file.
"""
from __future__ import annotations

import pytest
from sqlalchemy import select

from app import storage
from app.models.schemas import DataFile
from app.models.task_records import ResearchTask, ResearchTaskPlan, ResearchTaskStep
from app.services.research_tasks import coordinator as tasks
from app.services.research_tasks.contracts import PlanCreate, TaskCreate
from app.services.research_tasks.workflows import GALAXY_SCOPE, step_definitions
from tests.test_galaxy_absmag_sfr_tool import TRUE_SLOPE, synthetic_sdss_rows
from tests.test_research_tasks import task_store as task_store  # shared fixture


def galaxy_command(path: str, **overrides) -> TaskCreate:
    inputs = {"user_file": path, "catalog_profile": "sdss_mpajhu_csv", "redshift_min": 0.02, "redshift_max": 0.05,
              "n_bootstrap": 200, "random_seed": 20261002, "source_note": "synthetic fixture for tests", **overrides}
    return TaskCreate(title="M_r vs SFR semester study", goal="Measure how r-band absolute magnitude relates to SFR",
                      workflow="galaxy_absmag_sfr", inputs=inputs, idempotency_key="galaxy-test-key-0001")


async def upload_catalog(factory, owner, monkeypatch, *, rows: int = 150, filename: str = "galaxies.csv") -> str:
    from app.models import database
    from app.services import code_executor

    monkeypatch.setattr(code_executor, "register_user_session", lambda *_a: None)
    monkeypatch.setattr(database, "async_session", factory)
    path = f"uploads/{str(owner.id)[:8]}/{filename}"
    content = synthetic_sdss_rows(rows, seed=21).splitlines()
    content[0] += ",unused H0 73.81234"
    content[1:] = [row + ",text" for row in content[1:]]
    storage.upload_fits(path, ("\n".join(content) + "\n").encode("utf-8"))
    async with factory() as db:
        db.add(DataFile(user_id=owner.id, source="upload", object_id=filename, fits_path=path, metadata_={}))
        await db.commit()
    return path


def test_plan_is_fixed_and_server_owned():
    steps = step_definitions("galaxy_absmag_sfr", {"user_file": "uploads/abcd1234/galaxies.csv"}, title="Study")
    assert [(step["key"], step["tool_name"]) for step in steps] == [
        ("analyze_relation", "analyze_galaxy_absmag_sfr"), ("evidence_graph", "build_evidence_graph"),
        ("verify_facts", "verify_research_facts"), ("export_report", "export_research_report")]
    assert steps[0]["inputs"]["redshift_max"] == 0.05 and steps[0]["inputs"]["n_bootstrap"] == 1000
    assert steps[2]["inputs"] == {"final_reply": GALAXY_SCOPE} and steps[3]["inputs"] == {"title": "Study"}
    assert not any(char.isdigit() for char in GALAXY_SCOPE.replace("K-correction", ""))


@pytest.mark.parametrize("inputs", [
    {"user_file": "data/astro.db"},
    {"user_file": "uploads/a/../secret.csv"},
    {"user_file": "uploads/a/./secret.csv"},
    {"user_file": "/uploads/a/secret.csv"},
    {"user_file": "uploads/a/secret\\\\file.csv"},
    {"user_file": "uploads/a/secret\nfile.csv"},
    {"user_file": "uploads/a/galaxies.csv.exe"},
    {"user_file": "uploads/a/b.csv", "redshift_min": 0.05, "redshift_max": 0.05},
    {"user_file": "uploads/a/b.csv", "n_bootstrap": 123},
    {"user_file": "uploads/a/b.csv", "max_rows": 99999},
    {"user_file": "uploads/a/b.csv", "sql": "SELECT 1"},
    {"baseline_cosmology": "planck18", "target_cosmology": "riess22_shoes"},
])
def test_strict_inputs_reject_free_form_or_out_of_range_choices(inputs):
    with pytest.raises(ValueError):
        TaskCreate(title="t", goal="g", workflow="galaxy_absmag_sfr", inputs=inputs, idempotency_key="galaxy-test-key-0002")


@pytest.mark.parametrize("filename", ["galaxy sample.csv", "GALAXIES.CSV"])
def test_uploaded_csv_names_are_accepted_in_create_and_plan(filename):
    path = f"uploads/abcd1234/{filename}"
    command = galaxy_command(path)
    assert command.inputs.user_file == path
    plan = PlanCreate(expected_version=1, inputs=command.inputs.model_dump())
    assert plan.inputs.user_file == path


@pytest.mark.asyncio
@pytest.mark.parametrize("filename", ["galaxies.csv", "galaxy sample.CSV"])
async def test_end_to_end_run_releases_an_exploratory_read_only_record(task_store, monkeypatch, filename):
    factory, owner, _ = task_store
    path = await upload_catalog(factory, owner, monkeypatch, filename=filename)
    async with factory() as db:
        task = await tasks.create_task(db, owner.id, galaxy_command(path))
        assert task.budget_limits["max_attempts"] >= 4
        await tasks.start_task(db, owner.id, task.id, task.version)
    for _ in range(4):
        assert await tasks.run_pending_once(factory) == 1
    assert await tasks.run_pending_once(factory) == 0
    async with factory() as db:
        row = await db.get(ResearchTask, task.id)
        assert row.status == "completed"
        view = await tasks.serialize_task(db, row)
        assert view["scientific_status"] == "exploratory" and view["publication_ready"] is False
        assert view["text_release"] == "released"
        assert "no_k_correction_applied" in view["scientific_summary"]["reasons"]
        output = await tasks.historical_result(db, owner.id, task.id)
        assert output["read_only"] is True and output["new_turn_claim_trust"] is False
        assert output["publication_ready"] is False and output["scientific_status"] == "exploratory"
        results = {item["key"]: item["result"] for item in output["step_results"]}
        relation = results["analyze_relation"]
        assert relation["catalog"]["user_file"] == path and relation["catalog"]["n_analysed"] == 150
        assert abs(relation["relations"]["absmag_vs_log_sfr"]["linear_fit"]["ols_slope"] - TRUE_SLOPE) < 0.05
        assert relation["reproducibility"]["random_seed"] == 20261002
        graph = results["evidence_graph"]
        assert graph["publication_ready"] is False and graph["supported_claim_count"] == 0
        assert any(node["type"] == "dataset" and node["key"].startswith("user_galaxy_catalog:") for node in graph["evidence_graph"]["nodes"])
        assert results["verify_facts"]["publication_ready"] is True  # scope statement only, no numbers
        report = results["export_report"]
        from app.services.claim_validator import validate_claims

        assert validate_claims("The distance is 73.81234 Mpc.", [
            {"tool": "analyze_galaxy_absmag_sfr", "result": relation},
            {"tool": "export_research_report", "result": report},
        ]).ok is False
        assert report["publication_ready"] is False
        assert report["markdown"].startswith("# M_r vs SFR semester study")
        assert "user_declared_catalog_provenance_unverified" in report["markdown"]
        assert "analyze_galaxy_absmag_sfr" in report["markdown"]
        assert report["tool_results_source"] == "server_turn_record"
        assert report["datasets"][0]["declared_source_note"] == "synthetic fixture for tests"
        for field in ("markdown", "paper_draft_markdown"):
            document = report[field]
            assert "### Exploratory catalog statistics (not publication-ready)" in document
            assert "synthetic fixture for tests" in document
            assert "redshift_min=0.02" in document and "redshift_max=0.05" in document
            assert "n_analysed=150" in document
            assert "random_seed=20261002" in document and "n_bootstrap=200" in document
            for key in ("pearson_r", "spearman_rho", "kendall_tau"):
                value = relation["relations"]["absmag_vs_log_sfr"]["correlation"][key]
                assert f"{key}={value}" in document
            slope = relation["relations"]["absmag_vs_log_sfr"]["linear_fit"]["ols_slope"]
            assert f"ols_slope={slope}" in document and "ols_slope_ci_16_84=" in document
        assert report["markdown"].split("## Draft Scientific Claim\n")[1].strip() == "none eligible"
        assert "## Failed Attempts" in report["markdown"]
        failures = report["markdown"].split("## Failed Attempts")[1].split("\n## ")[0]
        assert "analyze_galaxy_absmag_sfr" not in failures
        plan = await db.scalar(select(ResearchTaskPlan).where(ResearchTaskPlan.task_id == task.id))
        assert "app/services/ai_tools/galaxy_relations.py" in plan.runtime_manifest["files"]
        assert plan.inputs["user_file"] == path and plan.inputs["source_note"] == "synthetic fixture for tests"


@pytest.mark.asyncio
async def test_plan_revision_reruns_with_new_cuts_and_keeps_the_first_record(task_store, monkeypatch):
    factory, owner, _ = task_store
    path = await upload_catalog(factory, owner, monkeypatch, rows=400)
    async with factory() as db:
        task = await tasks.create_task(db, owner.id, galaxy_command(path))
        await tasks.start_task(db, owner.id, task.id, task.version)
    for _ in range(4):
        assert await tasks.run_pending_once(factory) == 1
    async with factory() as db:
        first = await tasks.historical_result(db, owner.id, task.id, 1)
        current = await db.get(ResearchTask, task.id)
        revised = galaxy_command(path, redshift_min=0.03, redshift_max=0.045, random_seed=5).inputs
        await tasks.add_plan(db, owner.id, task.id, PlanCreate(expected_version=current.version, inputs=revised))
        current = await db.get(ResearchTask, task.id)
        assert current.current_plan_version == 2
        await tasks.start_task(db, owner.id, task.id, current.version)
    for _ in range(4):
        assert await tasks.run_pending_once(factory) == 1
    async with factory() as db:
        second = await tasks.historical_result(db, owner.id, task.id, 2)
        again = await tasks.historical_result(db, owner.id, task.id, 1)
        assert again == first
        n_first = first["step_results"][0]["result"]["catalog"]["n_analysed"]
        n_second = second["step_results"][0]["result"]["catalog"]["n_analysed"]
        assert n_second < n_first
        assert second["step_results"][0]["result"]["selection"]["redshift_min"] == 0.03
        steps = list(await db.scalars(select(ResearchTaskStep).where(ResearchTaskStep.task_id == task.id)))
        assert len(steps) == 8 and all(step.status == "completed" for step in steps)


@pytest.mark.asyncio
async def test_another_accounts_catalog_cannot_be_analysed(task_store, monkeypatch):
    factory, owner, other = task_store
    path = await upload_catalog(factory, owner, monkeypatch)
    async with factory() as db:
        task = await tasks.create_task(db, other.id, galaxy_command(path))
        await tasks.start_task(db, other.id, task.id, task.version)
    # The scan processes the step, but the owner-scoped storage check refuses
    # the file and the task fails closed without any numbers.
    assert await tasks.run_pending_once(factory) == 1
    assert await tasks.run_pending_once(factory) == 0
    async with factory() as db:
        row = await db.get(ResearchTask, task.id)
        assert row.status == "failed" and "not owned by the current user" in (row.error or "")
        steps = list(await db.scalars(select(ResearchTaskStep).where(ResearchTaskStep.task_id == task.id)))
        assert steps[0].status == "failed" and "not owned by the current user" in (steps[0].error or "")
        view = await tasks.serialize_task(db, row)
        assert view["text_release"] != "released" and view["publication_ready"] is False
        with pytest.raises(tasks.TaskError):
            await tasks.historical_result(db, other.id, task.id)
