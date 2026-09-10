"""Frozen single-cell matrix scope and pre-matrix historical compatibility."""
import copy
import uuid

import pytest
from sqlalchemy import select

from app.models.research_records import ResearchJob
from app.models.task_records import ResearchTask, ResearchTaskExecutionRef, ResearchTaskStep
from app.services.research_tasks import coordinator as tasks, workflows
from app.services.research_tasks.contracts import PlanCreate
from app.services.server_evidence import build_research_job_attestation
from tests.test_research_tasks import task_store as task_store, bao_command, queued_bao, success


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["second_cell", "extended_model", "comparison_anchor", "rotation_question", "probe"])
async def test_verified_planner_cannot_expand_the_registered_matrix(task_store, change):
    factory, owner, _ = task_store
    task = await queued_bao(factory, owner)

    async def changed_planner(claim):
        result = await success(claim)
        plan = result["research_plan"]
        if change == "second_cell":
            plan["proposed_experiment_matrix"].append({"label": "SN only", "dataset_keys": ["pantheon_plus"], "model": "lcdm"})
        elif change == "extended_model":
            plan["proposed_experiment_matrix"][0]["model"] = "w0wa"
        elif change == "comparison_anchor":
            plan["proposed_experiment_matrix"][0]["comparison_anchor"] = True
        elif change == "rotation_question":
            plan["research_question"] = "Study CMB polarization rotation"
        else:
            plan["required_probes"] = ["BAO", "CMB"]
        return result

    await tasks.run_pending_once(factory, executor=changed_planner)
    await tasks.run_pending_once(factory, executor=success)

    async def forbidden(_):
        pytest.fail("A broadened planner result cannot reach matrix dispatch")

    assert await tasks.run_pending_once(factory, executor=forbidden) == 0
    async with factory() as db:
        current = await db.get(ResearchTask, task.id)
        assert current.status == "failed" and "exactly the registered" in current.error
        assert not list(await db.scalars(select(ResearchJob).where(ResearchJob.tool_name == "run_research_matrix")))


def legacy_definitions(count):
    current = workflows.step_definitions

    def build(workflow, inputs, *, title=None):
        items = copy.deepcopy(current(workflow, inputs, title=title))
        normalized = workflows.normalize_inputs(workflow, inputs)
        for row in items:
            if row["key"] == "run_matrix":
                row.update(key="run_likelihood", tool_name="run_cosmology_likelihood_chain", inputs={
                    "model": "lcdm", "dataset_keys": ["desi_dr2_bao"],
                    "random_seed": normalized["random_seed"], "n_samples": normalized["n_samples"]})
        if count == 5:
            items = [row for row in items if row["key"] != "plan_research"]
            items[-1]["inputs"]["research_plan"] = {"research_question": "Frozen earlier BAO scope",
                "model_families": ["lcdm"], "candidate_dataset_keys": ["desi_dr2_bao"]}
        for position, row in enumerate(items):
            row["position"] = position
            row["dependencies"] = [prior["key"] for prior in items[:position]]
        return items
    return build


@pytest.mark.asyncio
@pytest.mark.parametrize("step_count", [5, 6])
async def test_old_signed_five_and_six_step_results_survive_new_matrix_definition(task_store, monkeypatch, step_count):
    factory, owner, _ = task_store
    # Construct historical, signed test records using the old persisted shapes.
    # This is read-compatibility evidence, not a claim that old code executed now.
    with monkeypatch.context() as old:
        old.setattr(tasks, "step_definitions", legacy_definitions(step_count))
        async with factory() as db:
            task = await tasks.create_task(db, owner.id, bao_command())
            steps = list(await db.scalars(select(ResearchTaskStep).where(ResearchTaskStep.task_id == task.id).order_by(ResearchTaskStep.position)))
            predecessors = []
            for step in steps:
                args = await tasks._bound_input(db, task, step, copy.deepcopy(predecessors))
                result = await success({"tool_name": step.tool_name, "args": args})
                if step.key == "export_report":
                    result["markdown"] = "Frozen historical limited report"
                job = ResearchJob(job_id="history-" + uuid.uuid4().hex, user_id=owner.id, tool_name=step.tool_name,
                    args=args, args_replayable=True, inputs_hash=tasks.digest(args), status="completed",
                    background_backend="task_inline", created_at=tasks.now(), started_at=tasks.now(), completed_at=tasks.now(), result=result)
                job.attestation = build_research_job_attestation(**tasks.job_attestation_args(job))
                db.add(job)
                await db.flush()
                db.add(ResearchTaskExecutionRef(step_id=step.id, attempt=1, job_id=job.job_id,
                    lease_token="test-only-historical-lease", disposition="completed", started_at=job.started_at, completed_at=job.completed_at))
                step.status, step.result_job_id = "completed", job.job_id
                predecessors.append({"id": job.job_id, "tool": job.tool_name, "input": args, "result": result})
            task.status, task.execution_protocol = "completed", "standard-astro-task/1"
            await db.commit()
            before = await tasks.historical_result(db, owner.id, task.id, 1)
    async with factory() as db:
        restored = await tasks.historical_result(db, owner.id, task.id, 1)
        assert restored == before and len(restored["step_results"]) == step_count
        assert restored["read_only"] is True and restored["new_turn_claim_trust"] is False
        current = await db.get(ResearchTask, task.id)
        await tasks.add_plan(db, owner.id, task.id, PlanCreate(expected_version=current.version, inputs=bao_command().inputs))
        new_steps = list(await db.scalars(select(ResearchTaskStep).where(ResearchTaskStep.task_id == task.id,
            ResearchTaskStep.plan_version == 2).order_by(ResearchTaskStep.position)))
        assert len(new_steps) == 6 and new_steps[2].tool_name == "run_research_matrix"
        assert (await tasks.historical_result(db, owner.id, task.id, 1)) == before


@pytest.mark.asyncio
async def test_queued_old_plan_is_not_hot_switched_to_matrix(task_store, monkeypatch):
    factory, owner, _ = task_store
    with monkeypatch.context() as old:
        old.setattr(tasks, "step_definitions", legacy_definitions(6))
        task = await queued_bao(factory, owner)
    async def forbidden(_):
        pytest.fail("An old queued definition cannot be switched into a matrix execution")
    assert await tasks.run_pending_once(factory, executor=forbidden) == 0
    async with factory() as db:
        task = await db.get(ResearchTask, task.id)
        assert task.status == "failed" and "integrity" in task.error
        steps = list(await db.scalars(select(ResearchTaskStep).where(ResearchTaskStep.task_id == task.id)))
        assert any(step.tool_name == "run_cosmology_likelihood_chain" for step in steps)
        assert not any(step.tool_name == "run_research_matrix" for step in steps)


@pytest.mark.parametrize("change", [None, "different_plan", "different_runtime", "missing_binding", "blocked", "changed_result_plan", "wrong_cell"])
def test_matrix_only_marks_preparation_executed_for_matching_task_cell(change):
    from app.services.research_program import _task_preparation_has_matching_run
    binding = {"task_id": "same-task", "plan_version": 1, "plan_hash": "same-plan", "runtime_manifest_hash": "same-runtime"}
    item = {"tool": "build_cosmology_likelihood", "input": {"model": "lcdm", "dataset_keys": ["desi_dr2_bao"], "_task_execution_binding": binding}}
    config = {"success": True, "analysis_status": "CONFIG_READY"}
    planned = {"proposed_experiment_matrix": [{"model": "lcdm", "dataset_keys": ["desi_dr2_bao"]}]}
    cell = {"model": "lcdm", "dataset_keys": ["desi_dr2_bao"], "execution_level": "executed_not_ready",
            "result": {"success": True, "chain_tier": "exploratory", "datasets_not_run": [], "publication_ready": False}}
    record = {"tool": "run_research_matrix", "input": {"research_plan": planned, "_task_execution_binding": dict(binding)},
              "result": {"success": True, "research_plan": copy.deepcopy(planned), "matrix": [cell], "publication_ready": False}}
    if change == "different_plan":
        record["input"]["_task_execution_binding"]["plan_version"] = 2
    elif change == "different_runtime":
        record["input"]["_task_execution_binding"]["runtime_manifest_hash"] = "other-runtime"
    elif change == "missing_binding":
        record["input"].pop("_task_execution_binding")
    elif change == "blocked":
        cell["result"]["chain_tier"] = "blocked"
    elif change == "changed_result_plan":
        record["result"]["research_plan"] = {}
    elif change == "wrong_cell":
        cell["dataset_keys"] = ["planck2018_compressed"]
    assert _task_preparation_has_matching_run(item, config, [record]) is (change is None)


@pytest.mark.asyncio
async def test_signed_matrix_container_cannot_promote_whole_task_publication(task_store):
    factory, owner, _ = task_store
    task = await queued_bao(factory, owner)

    async def future_matrix(claim):
        if claim["tool_name"] == "run_research_matrix":
            # Even a server-signed matrix container is not a direct scientific
            # result. A future or malformed ready flag must not cross that boundary.
            return {"success": True, "publication_ready": True, "__do_not_claim__": True,
                    "claim_scope": "research_matrix_diagnostic", "matrix": [{"publication_ready": True}]}
        return await success(claim)

    for _ in range(6):
        await tasks.run_pending_once(factory, executor=future_matrix)
    async with factory() as db:
        task = await db.get(ResearchTask, task.id)
        view = await tasks.serialize_task(db, task)
        assert view["publication_ready"] is False
        result = await tasks.historical_result(db, owner.id, task.id)
        assert result["publication_ready"] is False
        assert next(row for row in result["step_results"] if row["key"] == "run_matrix")["result"]["publication_ready"] is True
