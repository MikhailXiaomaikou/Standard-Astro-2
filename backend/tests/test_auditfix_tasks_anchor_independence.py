"""Audit fix T11: no independent-Gaussian H0 tension between anchors that share data.

Source note: ``planck18`` and ``planck18_bao`` are two columns of the same
table (Planck Collaboration VI 2020, A&A 641 A6, Table 2: "TT,TE,EE+lowE+lensing"
and "+BAO"); both carry bibcode 2020A&A...641A...6P in ``cosmology.PRESETS``.
The second fit contains the full CMB likelihood of the first, so their H0
posteriors are strongly correlated and |dH0| / hypot(err1, err2) is not a tension.
"""

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError
from sqlalchemy import select

from app.api.research_tasks import router as task_router
from app.auth import get_current_user
from app.models.database import get_db
from app.models.research_records import ResearchJob
from app.models.task_records import ResearchTask, ResearchTaskPlan, ResearchTaskStep
from app.services.cosmology import PRESETS
from app.services.research_tasks import coordinator as tasks
from app.services.research_tasks.contracts import AnchorInputs, PlanCreate, TaskCreate, tool_input
from tests.test_research_tasks import task_store as task_store  # fixture

CORRELATED = {"baseline_cosmology": "planck18", "target_cosmology": "planck18_bao"}


def test_registry_still_declares_the_shared_planck_source():
    assert PRESETS["planck18"]["bibcode"] == PRESETS["planck18_bao"]["bibcode"] == "2020A&A...641A...6P"
    assert len({PRESETS[name]["bibcode"] for name in ("planck18", "freedman21_trgb", "riess22_shoes")}) == 3


@pytest.mark.parametrize("baseline,target", [("planck18", "planck18_bao"), ("planck18_bao", "planck18")])
def test_anchor_inputs_refuse_presets_fitted_from_the_same_publication(baseline, target):
    with pytest.raises(ValidationError) as refused:
        AnchorInputs(baseline_cosmology=baseline, target_cosmology=target)
    message = str(refused.value)
    assert "share data" in message and "2020A&A...641A...6P" in message and "independent" in message
    with pytest.raises(ValueError):
        tool_input({"baseline_cosmology": baseline, "target_cosmology": target})


@pytest.mark.parametrize("baseline,target", [
    ("planck18", "riess22_shoes"), ("planck18_bao", "riess22_shoes"), ("planck18", "freedman21_trgb"),
    ("planck18_bao", "freedman21_trgb"), ("riess22_shoes", "planck18"),
])
def test_anchor_inputs_accept_separately_published_anchors(baseline, target):
    inputs = AnchorInputs(baseline_cosmology=baseline, target_cosmology=target)
    assert tool_input(inputs.model_dump())["comparison_mode"] == "h0_anchors"


@pytest.mark.parametrize("baseline,target", [
    ("freedman21_trgb", "riess22_shoes"), ("riess22_shoes", "freedman21_trgb"),
])
def test_anchor_inputs_refuse_ladders_that_share_supernovae(baseline, target):
    # Different publications, but the dataset registry declares the SH0ES and
    # CCHP TRGB anchors non-independent (shared SN Ia samples), so the
    # independent-Gaussian tension this workflow reports is not defined.
    with pytest.raises(ValidationError) as refused:
        AnchorInputs(baseline_cosmology=baseline, target_cosmology=target)
    message = str(refused.value)
    assert "not independent" in message and "SN Ia" in message
    with pytest.raises(ValueError):
        tool_input({"baseline_cosmology": baseline, "target_cosmology": target})


@pytest.mark.asyncio
async def test_api_and_new_plans_refuse_the_correlated_pair_with_a_clear_message(task_store):
    factory, owner, _ = task_store
    app = FastAPI()
    app.include_router(task_router)

    async def _db():
        async with factory() as db:
            yield db

    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[get_current_user] = lambda: owner
    body = {"title": "Planck vs Planck+BAO", "goal": "g", "idempotency_key": "correlated-0001", "inputs": CORRELATED}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        refused = await client.post("/api/research/tasks", json=body)
        accepted = await client.post("/api/research/tasks", json={**body, "inputs": {"baseline_cosmology": "planck18"}})
        replanned = await client.post(f"/api/research/tasks/{accepted.json()['id']}/plans",
                                      json={"expected_version": 1, "inputs": CORRELATED})
    assert refused.status_code == 422 and "share data" in refused.text
    assert accepted.status_code == 200
    assert replanned.status_code == 422 and "share data" in replanned.text
    with pytest.raises(ValidationError):
        TaskCreate(title="t", goal="g", idempotency_key="correlated-0002", inputs=CORRELATED)
    with pytest.raises(ValidationError):
        PlanCreate(expected_version=1, inputs=CORRELATED)


@pytest.mark.asyncio
async def test_stored_correlated_plan_is_withheld_and_never_emits_a_tension(task_store):
    """A plan persisted before the fix must fail closed instead of running the tool."""
    factory, owner, _ = task_store
    stored_inputs = {**CORRELATED, "comparison_mode": "h0_anchors"}
    async with factory() as db:
        task = await tasks.create_task(db, owner.id, TaskCreate(title="Legacy pair", goal="g", idempotency_key="correlated-0003"))
        task = await tasks.start_task(db, owner.id, task.id, task.version)
        plan = await db.scalar(select(ResearchTaskPlan).where(ResearchTaskPlan.task_id == task.id))
        step = await db.scalar(select(ResearchTaskStep).where(ResearchTaskStep.task_id == task.id))
        plan.inputs = dict(CORRELATED)
        plan.steps = [{**plan.steps[0], "inputs": stored_inputs}]
        step.inputs, step.inputs_hash = stored_inputs, tasks.digest(stored_inputs)
        plan.inputs_hash = tasks._plan_hash(task, plan.version, plan.inputs, plan.runtime_manifest, plan.steps)
        await db.commit()

    async def forbidden(_claim):
        pytest.fail("A correlated anchor pair must not reach the comparison tool")

    assert await tasks.run_pending_once(factory, executor=forbidden) == 0
    async with factory() as db:
        row = await db.get(ResearchTask, task.id)
        assert row.status == "failed" and "integrity check failed" in row.error
        assert list(await db.scalars(select(ResearchJob))) == []
