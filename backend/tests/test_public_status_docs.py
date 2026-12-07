"""Workflow and evaluation-instrument configuration invariants.

Verifies the scheduled daily and weekly scientific validation workflows and
pre-registered evaluation task artifacts directly rather than checking handbook prose.
"""

from __future__ import annotations

import json
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_scheduled_workflows_keep_cosmology_and_instrument_contracts() -> None:
    daily = yaml.safe_load((REPO_ROOT / ".github" / "workflows" / "daily.yml").read_text(encoding="utf-8"))
    # YAML 1.1 parses bare `on:` as boolean True
    daily_on = daily.get("on") or daily.get(True)
    assert "schedule" in daily_on
    module_inputs = daily_on["workflow_dispatch"]["inputs"]["module"]
    assert module_inputs["default"] == "cosmology"
    assert module_inputs["options"] == ["cosmology"]

    weekly_text = (REPO_ROOT / ".github" / "workflows" / "scientific-validation.yml").read_text(encoding="utf-8")
    weekly = yaml.safe_load(weekly_text)
    assert weekly["name"] == "Weekly Scientific Validation"
    assert "audit_registry.py" in weekly_text
    assert "run_cosmology_benchmarks.py" in weekly_text


def test_preregistered_evaluation_artifacts_remain_valid_json() -> None:
    v02 = json.loads(
        (REPO_ROOT / "docs" / "research" / "standard_astro_v02_preregistered_tasks.json").read_text(encoding="utf-8")
    )
    v03 = json.loads(
        (REPO_ROOT / "docs" / "research" / "standard_astro_v03_exploration_tasks.json").read_text(encoding="utf-8")
    )
    assert v02.get("tasks")
    assert v03.get("tasks")
    assert v03.get("conditions")
