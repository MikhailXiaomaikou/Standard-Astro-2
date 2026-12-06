"""A rejected plan revision tells the user why its inputs were refused.

``_add_plan`` replaced every validator message with one generic sentence, so
the scientific reason (two anchors fitted from the same publication) never
reached the person revising the plan.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.services.research_tasks import coordinator as tasks

CORRELATED = {"baseline_cosmology": "planck18", "target_cosmology": "planck18_bao"}


async def test_plan_revision_reports_the_validator_reason():
    task = SimpleNamespace(workflow="h0_anchor_comparison", title="Anchors")

    with pytest.raises(tasks.TaskError) as refused:
        await tasks._add_plan(None, task, dict(CORRELATED), 2)

    assert refused.value.status_code == 422
    message = refused.value.message
    assert message.startswith("Inputs do not match this task's scientific workflow")
    assert "share data" in message and "2020A&A...641A...6P" in message


async def test_unsupported_workflow_keeps_the_generic_refusal():
    task = SimpleNamespace(workflow="not_a_workflow", title="x")

    with pytest.raises(tasks.TaskError) as refused:
        await tasks._add_plan(None, task, {}, 2)

    assert refused.value.message == "Inputs do not match this task's scientific workflow"


def test_reason_is_bounded():
    class _Huge(ValueError):
        def errors(self):
            return [{"msg": "Value error, " + "x" * 5000}]

    assert len(tasks._input_error_message(_Huge())) < 500
