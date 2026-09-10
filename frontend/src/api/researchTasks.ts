import api from "./client";

export type TaskStatus = "draft" | "pending" | "queued" | "running" | "completed" | "failed" | "cancel_requested" | "cancelled";
export type TaskWorkflow = "h0_anchor_comparison" | "desi_dr2_bao_lcdm";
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
export type TaskInputs = AnchorInputs | BaoInputs;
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
export interface ResearchTask {
  id: string;
  title: string;
  goal: string;
  status: TaskStatus;
  version: number;
  current_plan_version: number;
  workflow: TaskWorkflow;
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
export interface TaskResult {
  task_id: string;
  plan_version: number;
  job_id: string;
  read_only: true;
  new_turn_claim_trust: false;
  publication_ready: false;
  scientific_status: string;
  result: Record<string, unknown>;
  step_results?: Array<{ step_id: string; key: string; tool_name: string; job_id: string; result: Record<string, unknown> }>;
}

const base = "/api/research/tasks";
export async function listTasks(offset = 0): Promise<{ items: ResearchTask[]; total: number }> {
  return (await api.get(base, { params: { offset, limit: 50 } })).data;
}
export async function getTask(id: string): Promise<ResearchTask> {
  return (await api.get(`${base}/${encodeURIComponent(id)}`)).data;
}
export async function createTask(input: { title: string; goal: string; workflow: TaskWorkflow; inputs: TaskInputs; idempotency_key: string }): Promise<ResearchTask> {
  return (await api.post(base, input)).data;
}
export async function taskCommand(id: string, command: "start" | "cancel" | "retry", version: number): Promise<ResearchTask> {
  return (await api.post(`${base}/${encodeURIComponent(id)}/${command}`, { expected_version: version })).data;
}
export async function updateTaskPlan(id: string, version: number, inputs: TaskInputs): Promise<ResearchTask> {
  return (await api.post(`${base}/${encodeURIComponent(id)}/plans`, { expected_version: version, inputs })).data;
}
export async function getTaskEvents(id: string, after = 0): Promise<{ items: TaskEvent[]; next_seq: number }> {
  return (await api.get(`${base}/${encodeURIComponent(id)}/events`, { params: { after_seq: after, limit: 500 } })).data;
}
export async function getTaskResult(id: string, planVersion: number): Promise<TaskResult> {
  return (await api.get(`${base}/${encodeURIComponent(id)}/result`, { params: { plan_version: planVersion } })).data;
}

export function taskError(error: unknown, fallback: string): string {
  const detail = (error as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail;
  if (typeof detail === "string") return detail;
  if (detail && typeof detail === "object" && "message" in detail && typeof detail.message === "string") return detail.message;
  return error instanceof Error ? error.message : fallback;
}
