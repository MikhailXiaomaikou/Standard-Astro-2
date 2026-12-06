import api, { expectItems } from "./client";

export type TaskStatus = "draft" | "pending" | "queued" | "running" | "completed" | "failed" | "cancel_requested" | "cancelled";
export type TaskWorkflow = "h0_anchor_comparison" | "desi_dr2_bao_lcdm" | "union3_registered" | "newton_sfr_replay";
export interface AnchorInputs {
  baseline_cosmology: string;
  target_cosmology: string;
}
export interface BaoInputs {
  dataset: "desi_dr2_bao";
  model: "lcdm";
  random_seed: number;
  n_samples: 4000;
}
export interface Union3Inputs {
  source_document_id: string;
  candidate_id: string;
  workflow_key: string;
}
export interface NewtonSfrInputs {
  study: "sdss_newton_sfr_20261004";
}
export type TaskInputs = AnchorInputs | BaoInputs | Union3Inputs | NewtonSfrInputs;
export interface TaskScientificSummary {
  status: string;
  source_kind: "audit" | "tool_result" | "none";
  source_id: string | null;
  scientific_verdict: string | null;
  review_status: string | null;
  machine_support_eligible: boolean;
  reproduction_ready: boolean;
  publication_ready: boolean;
  reasons: string[];
}
export interface TaskLinkedRecord {
  kind: "job" | "audit" | "attempt" | "evidence_pack";
  id: string;
  plan_version: number | null;
  status: string;
  url: string | null;
}
export type TaskTextRelease = "pending" | "released" | "withheld";
export interface TaskProjection {
  scientific_summary?: TaskScientificSummary;
  linked_records?: TaskLinkedRecord[];
  text_release?: TaskTextRelease;
}
export interface TaskPlan {
  version: number;
  inputs: TaskInputs;
  inputs_hash: string;
  runtime_manifest?: Record<string, unknown>;
  created_at: string;
}
export interface TaskStep {
  id: string;
  plan_version: number;
  key: string;
  tool_name: string;
  inputs: Record<string, unknown>;
  status: TaskStatus;
  result_job_id: string | null;
  error: unknown;
}
export interface TaskExecution {
  id: string;
  step_id: string;
  attempt: number;
  job_id: string | null;
  disposition: string;
  started_at: string;
  completed_at: string | null;
}
export interface ResearchTask extends TaskProjection {
  id: string;
  title: string;
  goal: string;
  status: TaskStatus;
  version: number;
  current_plan_version: number;
  workflow: string;
  workspace_id?: string | null;
  chat_session_id?: string | null;
  mode?: "execute" | "record_only";
  execution_protocol?: string;
  budget?: {
    limits: { max_attempts?: number; wall_time_seconds?: number; step_timeout_seconds?: number; model_calls?: number; tokens?: number;
      verification_max_attempts?: number; finalization_max_attempts?: number; control_timeout_seconds?: number; control_wall_time_seconds?: number };
    usage: { attempts?: number; elapsed_seconds?: number; model_calls?: number; tokens?: number;
      verification_attempts?: number; finalization_attempts?: number; control_elapsed_seconds?: number; primary_elapsed_seconds?: number };
  };
  pending_reason?: string | null;
  scientific_status: string;
  publication_ready: boolean;
  plans: TaskPlan[];
  steps: TaskStep[];
  executions: TaskExecution[];
  can_start: boolean;
  can_cancel: boolean;
  can_retry: boolean;
  stop_confirmed: boolean;
  error: string | null;
  created_at: string;
  updated_at: string;
}
export interface TaskEvent {
  seq: number;
  kind: string;
  state_version: number;
  payload: Record<string, unknown>;
  created_at: string;
}
export interface TaskResult extends TaskProjection {
  task_id: string;
  plan_version: number;
  job_id: string;
  read_only: true;
  new_turn_claim_trust: false;
  publication_ready: boolean;
  scientific_status: string;
  result: Record<string, unknown>;
  step_results?: Array<{ step_id: string; key: string; tool_name: string; job_id: string; result: Record<string, unknown> }>;
}

const base = "/api/research/tasks";
export async function listTasks(offset = 0, filters: { workspace_id?: string; chat_session_id?: string } = {}): Promise<{ items: ResearchTask[]; total: number }> {
  return expectItems<{ items: ResearchTask[]; total: number }>((await api.get<unknown>(base, { params: { offset, limit: 50, ...filters } })).data, base);
}
export async function getTask(id: string): Promise<ResearchTask> {
  return (await api.get(`${base}/${encodeURIComponent(id)}`)).data;
}
export interface TaskCreateInput { title: string; goal: string; workflow: TaskWorkflow; inputs: TaskInputs; idempotency_key: string; workspace_id?: string | null; chat_session_id?: string | null }
export async function createTask(input: TaskCreateInput): Promise<ResearchTask> {
  return (await api.post(base, input)).data;
}
export async function taskCommand(id: string, command: "start" | "cancel" | "retry", version: number): Promise<ResearchTask> {
  return (await api.post(`${base}/${encodeURIComponent(id)}/${command}`, { expected_version: version })).data;
}
export async function updateTaskPlan(id: string, version: number, inputs: TaskInputs): Promise<ResearchTask> {
  return (await api.post(`${base}/${encodeURIComponent(id)}/plans`, { expected_version: version, inputs })).data;
}
export async function getTaskEvents(id: string, after = 0): Promise<{ items: TaskEvent[]; next_seq: number }> {
  return expectItems<{ items: TaskEvent[]; next_seq: number }>((await api.get<unknown>(`${base}/${encodeURIComponent(id)}/events`, { params: { after_seq: after, limit: 500 } })).data, `${base}/:id/events`);
}
export async function getTaskResult(id: string, planVersion: number): Promise<TaskResult> {
  return (await api.get(`${base}/${encodeURIComponent(id)}/result`, { params: { plan_version: planVersion } })).data;
}

// FastAPI reports a refused request body as a list of pydantic errors, one per
// input shape it tried. Only an entry raised by a server validator
// ("value_error") carries the server's own explanation; the others just say
// that the other workflows' input shapes did not match.
function validatorMessage(detail: unknown[]): string | null {
  const messages = detail.flatMap((item) => {
    const entry = item as { type?: unknown; msg?: unknown } | null;
    return entry && entry.type === "value_error" && typeof entry.msg === "string" ? [entry.msg.replace(/^Value error,\s*/, "")] : [];
  });
  return messages.length > 0 ? [...new Set(messages)].join(" ") : null;
}

export function taskError(error: unknown, fallback: string): string {
  const detail = (error as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    const message = validatorMessage(detail);
    if (message) return message;
  }
  if (detail && typeof detail === "object" && "message" in detail && typeof detail.message === "string") return detail.message;
  return error instanceof Error ? error.message : fallback;
}
