"""Task-report classification does not confuse preparation with failed science."""

from copy import deepcopy

import pytest

from app.services.research_program import export_research_report


def records():
    identity = {"task_id": "task-a", "plan_version": 1, "plan_hash": "plan-a", "runtime_manifest_hash": "runtime-a"}
    selected = {"model": "lcdm", "dataset_keys": ["desi_dr2_bao"]}
    return [
        {"tool": "build_cosmology_likelihood", "input": {**selected, "_task_execution_binding": {**identity, "step_key": "prepare_likelihood"}},
         "result": {"success": True, "__tool_status__": "PARTIAL", "analysis_status": "CONFIG_READY", "publication_ready": False, "execution_status": "not_run"}},
        {"tool": "run_cosmology_likelihood_chain", "input": {**selected, "_task_execution_binding": {**identity, "step_key": "run_likelihood"}},
         "result": {"success": True, "__tool_status__": "EXPLORATORY", "analysis_status": "EXPLORATORY", "chain_tier": "exploratory",
                    "publication_ready": False, "datasets_not_run": []}},
    ]


def failures(items):
    report = export_research_report(tool_results=items)
    assert report["publication_ready"] is False
    return report["markdown"].split("## Failed Attempts")[1].split("\n## ")[0]


def test_successful_preparation_followed_by_matching_task_run_is_not_a_failure():
    assert "tool build_cosmology_likelihood" not in failures(records())
    assert "tool build_cosmology_likelihood" in failures(records()[:1])


@pytest.mark.parametrize("change", ["plan", "owner_task", "model", "dataset", "blocked", "failed", "skipped", "no_binding"])
def test_nonmatching_or_failed_run_does_not_hide_configuration_only_attempt(change):
    items = deepcopy(records())
    run = items[1]
    if change == "plan":
        run["input"]["_task_execution_binding"]["plan_hash"] = "different-plan"
    elif change == "owner_task":
        run["input"]["_task_execution_binding"]["task_id"] = "different-task"
    elif change == "model":
        run["input"]["model"] = "wcdm"
    elif change == "dataset":
        run["input"]["dataset_keys"] = ["desi_dr1_bao"]
    elif change == "blocked":
        run["result"]["chain_tier"] = "blocked"
    elif change == "failed":
        run["result"]["success"] = False
    elif change == "skipped":
        run["result"]["datasets_not_run"] = [{"key": "desi_dr2_bao"}]
    elif change == "no_binding":
        run["input"].pop("_task_execution_binding")
    assert "tool build_cosmology_likelihood" in failures(items)
