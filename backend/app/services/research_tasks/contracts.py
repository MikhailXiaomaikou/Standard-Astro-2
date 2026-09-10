"""Narrow, server-owned workflow contracts for the initial task coordinator."""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Preset = Literal["planck18", "planck18_bao", "freedman21_trgb", "riess22_shoes"]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class AnchorInputs(StrictModel):
    baseline_cosmology: Preset = "planck18"
    target_cosmology: Preset = "riess22_shoes"

    @model_validator(mode="after")
    def distinct_presets(self):
        if self.baseline_cosmology == self.target_cosmology:
            raise ValueError("Choose two different published cosmology anchors")
        return self


class TaskCreate(StrictModel):
    title: str = Field(min_length=1, max_length=180)
    goal: str = Field(min_length=1, max_length=4000)
    workflow: Literal["h0_anchor_comparison", "desi_dr2_bao_lcdm"] = "h0_anchor_comparison"
    inputs: "AnchorInputs | BaoInputs" = Field(default_factory=AnchorInputs)
    idempotency_key: str = Field(min_length=8, max_length=128)

    @model_validator(mode="after")
    def matching_workflow(self):
        if self.workflow == "desi_dr2_bao_lcdm" and not isinstance(self.inputs, BaoInputs):
            raise ValueError("DESI workflow requires its own dataset and model inputs")
        if self.workflow == "h0_anchor_comparison" and not isinstance(self.inputs, AnchorInputs):
            raise ValueError("Anchor comparison requires cosmology preset inputs")
        return self


class BaoInputs(StrictModel):
    dataset: Literal["desi_dr2_bao"] = "desi_dr2_bao"
    model: Literal["lcdm"] = "lcdm"
    random_seed: int = Field(default=20260503, ge=0, le=4294967295)
    n_samples: Literal[4000] = 4000


class VersionCommand(StrictModel):
    expected_version: int = Field(ge=1)


class PlanCreate(VersionCommand):
    inputs: AnchorInputs | BaoInputs


class PlanView(BaseModel):
    version: int
    inputs: dict[str, Any]
    inputs_hash: str
    runtime_manifest: dict[str, Any]
    created_at: str


class StepView(BaseModel):
    id: str
    plan_version: int
    key: str
    tool_name: str
    position: int
    dependencies: list[str]
    inputs: dict[str, Any]
    status: str
    result_job_id: str | None
    error: str | None


class ExecutionView(BaseModel):
    id: str
    step_id: str
    attempt: int
    job_id: str
    disposition: str
    started_at: str
    completed_at: str | None


class TaskView(BaseModel):
    id: str
    title: str
    goal: str
    workflow: str
    status: str
    version: int
    current_plan_version: int
    scientific_status: str
    publication_ready: Literal[False] = False
    can_start: bool
    can_cancel: bool
    can_retry: bool
    stop_confirmed: bool
    error: str | None
    created_at: str
    updated_at: str
    plans: list[PlanView] = Field(default_factory=list)
    steps: list[StepView] = Field(default_factory=list)
    executions: list[ExecutionView] = Field(default_factory=list)


class TaskList(BaseModel):
    items: list[TaskView]
    total: int


class TaskEventView(BaseModel):
    seq: int
    state_version: int
    kind: str
    payload: dict[str, Any]
    created_at: str


class TaskEventList(BaseModel):
    items: list[TaskEventView]
    next_seq: int


class StepResultView(BaseModel):
    step_id: str
    key: str
    tool_name: str
    job_id: str
    input: dict[str, Any]
    result: dict[str, Any]


class TaskResultView(BaseModel):
    task_id: str
    plan_version: int
    job_id: str
    read_only: Literal[True] = True
    new_turn_claim_trust: Literal[False] = False
    publication_ready: Literal[False] = False
    scientific_status: str
    result: dict[str, Any]
    step_results: list[StepResultView]


def tool_input(inputs: dict) -> dict:
    """Revalidate persisted inputs before executing; no arbitrary tool dispatch."""
    return {**AnchorInputs.model_validate(inputs).model_dump(), "comparison_mode": "h0_anchors"}


TaskCreate.model_rebuild()
