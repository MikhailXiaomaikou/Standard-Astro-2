"""Narrow, server-owned workflow contracts for the initial task coordinator."""

from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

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


class GalaxyAbsmagSfrInputs(StrictModel):
    """Undergraduate semester workflow: M_r versus SFR on an uploaded galaxy catalog.

    ``user_file`` is an owner-scoped general upload; the task layer never reads
    it directly, the analysis tool resolves ownership through the shared
    storage authorization. Every other field is a bounded analysis choice that
    is recorded verbatim in the plan and the result.
    """

    user_file: str = Field(min_length=12, max_length=512)
    catalog_profile: Literal["sdss_mpajhu_csv", "generic_absmag_csv"] = "sdss_mpajhu_csv"
    redshift_min: float = Field(default=0.02, ge=0.0, le=0.3)
    redshift_max: float = Field(default=0.05, gt=0.0, le=0.3)
    ssfr_split_log10: float = Field(default=-11.0, ge=-13.0, le=-9.0)
    n_bootstrap: Literal[200, 500, 1000, 2000, 5000] = 1000
    random_seed: int = Field(default=20260503, ge=0, le=4294967295)
    max_rows: Literal[2000, 5000, 20000, 50000] = 20000
    source_note: str = Field(default="", max_length=500)

    @field_validator("user_file")
    @classmethod
    def uploaded_csv_key(cls, value: str) -> str:
        from app.storage import normalize_storage_key

        key = normalize_storage_key(value)
        if not key.startswith("uploads/") or not key.lower().endswith(".csv"):
            raise ValueError("Choose a CSV file from the general upload endpoint")
        return key

    @model_validator(mode="after")
    def ordered_redshift_cuts(self):
        if self.redshift_max <= self.redshift_min:
            raise ValueError("redshift_max must be larger than redshift_min")
        return self


class TaskCreate(StrictModel):
    title: str = Field(min_length=1, max_length=180)
    goal: str = Field(min_length=1, max_length=4000)
    workflow: Literal["h0_anchor_comparison", "desi_dr2_bao_lcdm", "union3_registered", "galaxy_absmag_sfr", "newton_sfr_replay"] = "h0_anchor_comparison"
    inputs: "AnchorInputs | BaoInputs | Union3Inputs | GalaxyAbsmagSfrInputs | NewtonSfrInputs" = Field(default_factory=AnchorInputs)
    workspace_id: UUID | None = None
    chat_session_id: UUID | None = None
    idempotency_key: str = Field(min_length=8, max_length=128)

    @model_validator(mode="after")
    def matching_workflow(self):
        if self.workflow == "newton_sfr_replay" and not isinstance(self.inputs, NewtonSfrInputs):
            raise ValueError("NewtonNet replay requires its fixed frozen study inputs")
        if self.workflow == "union3_registered" and (not isinstance(self.inputs, Union3Inputs) or self.workspace_id is None):
            raise ValueError("Union3 requires its registered source inputs and an owned workspace")
        if self.workflow == "desi_dr2_bao_lcdm" and not isinstance(self.inputs, BaoInputs):
            raise ValueError("DESI workflow requires its own dataset and model inputs")
        if self.workflow == "h0_anchor_comparison" and not isinstance(self.inputs, AnchorInputs):
            raise ValueError("Anchor comparison requires cosmology preset inputs")
        if self.workflow == "galaxy_absmag_sfr" and not isinstance(self.inputs, GalaxyAbsmagSfrInputs):
            raise ValueError("The galaxy absolute magnitude vs SFR workflow requires an uploaded catalog and its analysis choices")
        return self


class BaoInputs(StrictModel):
    dataset: Literal["desi_dr2_bao"] = "desi_dr2_bao"
    model: Literal["lcdm"] = "lcdm"
    random_seed: int = Field(default=20260503, ge=0, le=4294967295)
    n_samples: Literal[4000] = 4000


class Union3Inputs(StrictModel):
    source_document_id: UUID
    candidate_id: str = Field(min_length=1, max_length=255)
    workflow_key: str = Field(min_length=1, max_length=255)


class NewtonSfrInputs(StrictModel):
    study: Literal["sdss_newton_sfr_20261004"]


class VersionCommand(StrictModel):
    expected_version: int = Field(ge=1)


class PlanCreate(VersionCommand):
    inputs: AnchorInputs | BaoInputs | Union3Inputs | GalaxyAbsmagSfrInputs | NewtonSfrInputs


class PlanView(BaseModel):
    version: int
    parent_version: int | None = None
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
    science_attempt_id: str | None = None
    previous_execution_ref_id: str | None = None
    disposition: str
    started_at: str
    completed_at: str | None


class ScientificSummary(BaseModel):
    status: str = "unverified"
    source_kind: Literal["audit", "tool_result", "none"] = "none"
    source_id: str | None = None
    scientific_verdict: str | None = None
    review_status: str | None = None
    machine_support_eligible: bool = False
    reproduction_ready: bool = False
    publication_ready: bool = False
    reasons: list[str] = Field(default_factory=list)


class RecordLinkView(BaseModel):
    kind: Literal["job", "audit", "attempt", "evidence_pack"]
    id: str
    plan_version: int | None = None
    status: str
    url: str | None = None


class TaskView(BaseModel):
    id: str
    title: str
    goal: str
    workflow: str
    status: str
    version: int
    current_plan_version: int
    scientific_status: str
    publication_ready: bool = False
    workspace_id: str | None = None
    chat_session_id: str | None = None
    mode: Literal["execute", "record_only"] = "execute"
    execution_protocol: str = "standard-astro-task/1"
    budget: dict[str, Any] = Field(default_factory=dict)
    pending_reason: str | None = None
    scientific_summary: ScientificSummary = Field(default_factory=ScientificSummary)
    linked_records: list[RecordLinkView] = Field(default_factory=list)
    text_release: Literal["pending", "released", "withheld"] = "pending"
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
    publication_ready: bool = False
    scientific_summary: ScientificSummary = Field(default_factory=ScientificSummary)
    linked_records: list[RecordLinkView] = Field(default_factory=list)
    text_release: Literal["pending", "released", "withheld"] = "pending"
    scientific_status: str
    result: dict[str, Any]
    step_results: list[StepResultView]


def tool_input(inputs: dict) -> dict:
    """Revalidate persisted inputs before executing; no arbitrary tool dispatch."""
    return {**AnchorInputs.model_validate(inputs).model_dump(), "comparison_mode": "h0_anchors"}


TaskCreate.model_rebuild()
