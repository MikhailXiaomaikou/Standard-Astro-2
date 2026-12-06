"""The research matrix stops starting cells before the tool deadline.

Explicitly requested datasets add one coverage cell each, so the cell caps
alone do not bound the wall-clock time of ``run_research_matrix``. When the
120 s tool deadline fires, the whole matrix is lost, including the cells that
did run. The runner therefore keeps its own time budget: once it is spent, the
remaining cells are returned as ``config_only`` stubs and every requested
dataset whose cell did not run is listed in ``inputs_not_run``.
"""
from __future__ import annotations

from typing import Any

import pytest

from app.services import research_program as rp
from app.services.cosmology_likelihoods import get_cosmology_dataset

# pantheon_plus is literature context unless PANTHEON_PLUS_FULL_CHI2_ENABLED is
# set, so its cells are context-only whatever the time budget says.
_EXECUTABLE = ["desi_dr2_bao", "planck2018_compressed"]
_CONTEXT_ONLY = ["pantheon_plus"]
_DATASETS = [*_EXECUTABLE, *_CONTEXT_ONLY]
_TIME_WARNING = "Matrix time budget reached; this cell was not numerically run."


def _fake_run_likelihood_chain(calls: list[dict[str, Any]]):
    def _run(*, model, dataset_keys, **kwargs):  # noqa: ANN001, ANN003
        calls.append({"model": model, "dataset_keys": list(dataset_keys)})
        return {
            "success": True,
            "model": model,
            "publication_ready": False,
            "preliminary_ready": True,
            "chain_tier": "exploratory",
            "publication_gate": {"eligible": False, "reasons": ["test_double"]},
            "datasets_used": [get_cosmology_dataset(key).to_dict() for key in dataset_keys],
            "datasets_not_run": [],
            "chain_diagnostics": {"ess_bulk": 500.0},
            "parameters": {},
            "warnings": [],
        }

    return _run


@pytest.fixture()
def calls(monkeypatch) -> list[dict[str, Any]]:
    recorded: list[dict[str, Any]] = []
    monkeypatch.setattr(rp, "run_likelihood_chain", _fake_run_likelihood_chain(recorded))
    monkeypatch.setattr(rp, "compute_model_comparison", lambda *a, **k: None, raising=True)
    return recorded


def _time_stubbed(result: dict[str, Any]) -> list[dict[str, Any]]:
    return [cell for cell in result["matrix"] if _TIME_WARNING in (cell.get("warnings") or [])]


def test_spent_time_budget_runs_nothing_and_reports_every_requested_dataset(
    calls, monkeypatch
) -> None:
    monkeypatch.setattr(rp, "_MATRIX_TIME_BUDGET_SECONDS", 0.0)

    result = rp.run_research_matrix(dataset_keys=_DATASETS, models=["lcdm"])

    assert calls == []
    assert result["matrix"], "the cells must still be listed, as stubs"
    for cell in result["matrix"]:
        assert cell["publication_ready"] is False
        assert "result" not in cell
        if cell["dataset_keys"] == _CONTEXT_ONLY:
            assert cell["execution_level"] == "context_only"
        else:
            assert cell["execution_level"] == "config_only"
            assert _TIME_WARNING in cell["warnings"]
    not_run = {
        item["key"]: item["reason"]
        for item in result["inputs_not_run"]
        if item["kind"] == "dataset"
    }
    assert set(not_run) == set(_DATASETS)
    for key in _EXECUTABLE:
        assert not_run[key] == "matrix time budget reached before its cell ran"
    assert "literature context only" in not_run["pantheon_plus"]
    assert any("matrix time budget was reached" in warning for warning in result["warnings"])
    assert result["ready_cells"] == 0
    assert result["publication_ready"] is False


def test_cells_started_before_the_budget_keep_their_results(calls, monkeypatch) -> None:
    # A fake clock that advances 10 s per reading: with a 25 s budget the first
    # cells start, the later ones are stubbed.
    clock = {"now": 0.0}

    def _monotonic() -> float:
        clock["now"] += 10.0
        return clock["now"]

    monkeypatch.setattr(rp.time, "monotonic", _monotonic)
    monkeypatch.setattr(rp, "_MATRIX_TIME_BUDGET_SECONDS", 25.0)

    result = rp.run_research_matrix(dataset_keys=_DATASETS, models=["lcdm"])

    ran = [cell for cell in result["matrix"] if isinstance(cell.get("result"), dict)]
    stubbed = _time_stubbed(result)
    context_only = [
        cell for cell in result["matrix"] if cell["execution_level"] == "context_only"
    ]
    assert ran and stubbed
    assert len(calls) == len(ran)
    assert len(ran) + len(stubbed) + len(context_only) == len(result["matrix"])
    executed = {key for call in calls for key in call["dataset_keys"]} - set(_CONTEXT_ONLY)
    reported = {
        item["key"] for item in result["inputs_not_run"] if item["kind"] == "dataset"
    }
    # Every requested dataset is either numerically included or reported.
    assert executed | reported == set(_DATASETS)
    assert not (executed & reported)
    assert any(
        f"{len(stubbed)} cell(s) were not numerically run" in warning
        and "time budget" in warning
        for warning in result["warnings"]
    )


def test_default_budget_leaves_room_before_the_tool_deadline() -> None:
    # The per-tool deadline table is local to _execute_tool_calls, so the value
    # is read from its source. A cell that is already running still finishes
    # (an emcee cell takes up to ~30 s), hence the margin.
    import inspect
    import re

    from app.services.agent_runtime import tool_execution

    source = inspect.getsource(tool_execution._execute_tool_calls)
    match = re.search(r'"run_research_matrix":\s*([0-9.]+)', source)
    assert match is not None
    deadline = float(match.group(1))
    assert rp._MATRIX_TIME_BUDGET_SECONDS + 30 <= deadline


def test_unspent_budget_changes_nothing(calls) -> None:
    result = rp.run_research_matrix(dataset_keys=_DATASETS, models=["lcdm"])

    assert not _time_stubbed(result)
    assert calls
    assert not any("time budget" in warning for warning in result["warnings"])
