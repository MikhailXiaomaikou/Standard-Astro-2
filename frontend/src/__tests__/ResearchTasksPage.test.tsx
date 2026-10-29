import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useNavigate } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { ResearchTask } from "../api/researchTasks";
import ResearchTasksPage from "../pages/ResearchTasks/ResearchTasksPage";
import TaskResultView from "../pages/ResearchTasks/TaskResultView";
import { newtonSfrTranslations } from "../i18n/newtonSfr";

const mock = vi.hoisted(() => ({ user: { id: "owner-1" } as { id: string } | null, enabled: true, translate: (key: string) => key,
  list: vi.fn(), get: vi.fn(), events: vi.fn(), result: vi.fn(), create: vi.fn(), command: vi.fn(), plan: vi.fn(), upload: vi.fn() }));
vi.mock("../context/AuthContext", () => ({ useAuth: () => ({ user: mock.user, loading: false }) }));
vi.mock("../i18n", () => ({ useI18n: () => ({ t: mock.translate }) }));
vi.mock("../api/client", () => ({ getRuntimeConfig: async () => ({ research_tasks_enabled: mock.enabled }), uploadGeneralFile: mock.upload }));
vi.mock("../api/researchTasks", () => ({ listTasks: mock.list, getTask: mock.get, getTaskEvents: mock.events,
  getTaskResult: mock.result, createTask: mock.create, taskCommand: mock.command, updateTaskPlan: mock.plan,
  taskError: (_error: unknown, fallback: string) => fallback }));

function task(overrides: Partial<ResearchTask> = {}): ResearchTask {
  return { id: "task-a", title: "Private study A", goal: "Compare published anchors", workflow: "h0_anchor_comparison", status: "draft", version: 2,
    current_plan_version: 1, scientific_status: "unverified", publication_ready: false, can_start: true, can_cancel: false, can_retry: false, stop_confirmed: false, error: null,
    created_at: "2026-09-10T00:00:00Z", updated_at: "2026-09-10T00:00:00Z", executions: [],
    plans: [{ version: 1, inputs: { baseline_cosmology: "planck18", target_cosmology: "riess22_shoes" }, inputs_hash: "hash", created_at: "2026-09-10T00:00:00Z" }],
    steps: [{ id: "step-a", plan_version: 1, key: "compare_anchors", tool_name: "compare_luminosity_distances", inputs: {}, status: "pending", result_job_id: null, error: null }], ...overrides };
}
function app(path = "/tasks/task-a") {
  return <MemoryRouter initialEntries={[path]}><HistoryControls /><Routes><Route path="/tasks" element={<ResearchTasksPage />} /><Route path="/tasks/:taskId" element={<ResearchTasksPage />} /></Routes></MemoryRouter>;
}
function HistoryControls() {
  const navigate = useNavigate();
  return <button onClick={() => navigate(-1)}>Browser back</button>;
}
beforeEach(() => {
  vi.clearAllMocks(); mock.user = { id: "owner-1" }; mock.enabled = true; mock.translate = (key: string) => key;
  mock.list.mockResolvedValue({ items: [task()], total: 1 }); mock.get.mockResolvedValue(task());
  mock.events.mockResolvedValue({ items: [{ seq: 1, kind: "task.created", created_at: "2026-09-10T00:00:00Z" }], next_seq: 1 });
  mock.create.mockResolvedValue(task()); mock.command.mockResolvedValue(task({ status: "queued", version: 3, can_start: false, can_cancel: true }));
});

describe("persistent research workbench", () => {
  it("gates all private requests when signed out or disabled", async () => {
    mock.user = null;
    const view = render(app()); expect(screen.getByText("tasks.sign_in_body")).toBeInTheDocument(); expect(mock.get).not.toHaveBeenCalled();
    mock.user = { id: "owner-1" }; mock.enabled = false; view.rerender(app());
    expect(await screen.findByText("tasks.disabled")).toBeInTheDocument(); expect(mock.list).not.toHaveBeenCalled();
  });
  it("runs the saved server version and shows server-controlled actions", async () => {
    render(app()); fireEvent.click(await screen.findByRole("button", { name: "tasks.start" }));
    await waitFor(() => expect(mock.command).toHaveBeenCalledWith("task-a", "start", 2));
    expect(await screen.findByText("task.created")).toBeInTheDocument();
  });
  it("reuses the creation key after an uncertain failure", async () => {
    mock.create.mockRejectedValueOnce(new Error("response lost")).mockResolvedValueOnce(task());
    render(app("/tasks"));
    fireEvent.change(await screen.findByLabelText("tasks.name"), { target: { value: "DR2 study" } });
    fireEvent.change(screen.getByLabelText("tasks.goal"), { target: { value: "Inspect the real BAO likelihood" } });
    fireEvent.click(screen.getByRole("button", { name: "tasks.create" }));
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "tasks.create" }));
    await waitFor(() => expect(mock.create).toHaveBeenCalledTimes(2));
    const first = mock.create.mock.calls[0][0], second = mock.create.mock.calls[1][0];
    expect(first.idempotency_key).toBe(second.idempotency_key);
    expect(second).toMatchObject({ workflow: "desi_dr2_bao_lcdm", inputs: { dataset: "desi_dr2_bao", model: "lcdm", n_samples: 4000 } });
  });
  it("creates a fixed Newton–SFR replay without carrying parameters from another workflow", async () => {
    render(app("/tasks"));
    fireEvent.change(await screen.findByLabelText("tasks.name"), { target: { value: "Frozen gravity comparison" } });
    fireEvent.change(screen.getByLabelText("tasks.goal"), { target: { value: "Reproduce the saved SDSS experiment" } });
    fireEvent.change(screen.getByRole("spinbutton", { name: "tasks.seed" }), { target: { value: "123" } });
    fireEvent.change(screen.getByLabelText("tasks.workflow"), { target: { value: "newton_sfr_replay" } });
    expect(screen.getByText("tasks.newton.inputs_body")).toBeVisible();
    expect(screen.getByText("tasks.newton.scope")).toBeVisible();
    expect(screen.queryByRole("spinbutton")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("tasks.baseline")).not.toBeInTheDocument();
    expect(screen.getAllByRole("combobox")).toHaveLength(1);
    fireEvent.click(screen.getByRole("button", { name: "tasks.create" }));
    await waitFor(() => expect(mock.create).toHaveBeenCalledWith(expect.objectContaining({ workflow: "newton_sfr_replay", inputs: { study: "sdss_newton_sfr_20261004" } })));
    expect(mock.create.mock.calls[0][0]).not.toHaveProperty("workspace_id");
  });
  it("restores editable inputs after switching away from a frozen replay", async () => {
    render(app("/tasks"));
    const workflow = await screen.findByLabelText("tasks.workflow");
    fireEvent.change(workflow, { target: { value: "newton_sfr_replay" } });
    fireEvent.change(workflow, { target: { value: "h0_anchor_comparison" } });
    expect(screen.getByLabelText("tasks.baseline")).toHaveValue("planck18");
    expect(screen.queryByText("tasks.newton.inputs_body")).not.toBeInTheDocument();
  });
  it("keeps the frozen replay runnable without offering meaningless plan edits", async () => {
    mock.get.mockResolvedValue(task({ workflow: "newton_sfr_replay", plans: [{ ...task().plans[0], inputs: { study: "sdss_newton_sfr_20261004" } }] }));
    render(app());
    expect(await screen.findByText("tasks.newton.fixed_plan")).toBeVisible();
    expect(screen.queryByRole("button", { name: "tasks.revise" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "tasks.start" }));
    await waitFor(() => expect(mock.command).toHaveBeenCalledWith("task-a", "start", 2));
  });
  it("distinguishes successful numerical replay checks from an unperformed formal reproduction review", async () => {
    mock.translate = (key) => newtonSfrTranslations[key]?.en ?? key;
    const saved = task({ workflow: "newton_sfr_replay", status: "completed", text_release: "released", scientific_summary: {
      status: "exploratory", source_kind: "tool_result", source_id: "replay-job", scientific_verdict: null, review_status: null,
      machine_support_eligible: false, reproduction_ready: false, publication_ready: false, reasons: [],
    } });
    mock.get.mockResolvedValue(saved);
    mock.result.mockResolvedValue({ task_id: "task-a", plan_version: 1, job_id: "replay-job", read_only: true,
      new_turn_claim_trust: false, text_release: "released", publication_ready: false, scientific_status: "exploratory", result: {
        newton_sfr: { primary_success: false, counts: {}, model_rows: [], verification: { all_frozen_hashes_match: true,
          predictions_match_frozen: true, metrics_match_frozen: true, bootstrap_matches_frozen: true, no_graph_split_leakage: true } },
      } });
    render(app());
    expect(await screen.findByText(/Formal reproduction review: not performed/)).toBeVisible();
    expect(screen.getByText("This workflow checks the numerical replay of the frozen experiment. See the verification results below.")).toBeVisible();
    expect(screen.getByText(/tasks.channel.publication: tasks.channel.no/)).toBeVisible();
    expect(screen.queryByText(/tasks.channel.reproduction:/)).not.toBeInTheDocument();
    expect(await screen.findAllByText("Verified")).toHaveLength(3);
    expect(saved.scientific_summary?.reproduction_ready).toBe(false);
    expect(saved.scientific_summary?.publication_ready).toBe(false);
  });
  it("allows clearing and re-entering the largest supported seed without submitting an empty value", async () => {
    const errors = vi.spyOn(console, "error").mockImplementation(() => {});
    try {
      render(app("/tasks"));
      fireEvent.change(await screen.findByLabelText("tasks.name"), { target: { value: "Maximum seed study" } });
      fireEvent.change(screen.getByLabelText("tasks.goal"), { target: { value: "Explore the fixed DR2 BAO workflow" } });
      const seed = screen.getByRole("spinbutton", { name: "tasks.seed" });
      fireEvent.change(seed, { target: { value: "" } });
      expect(seed).toHaveValue(null);
      expect(seed).toBeInvalid();
      fireEvent.click(screen.getByRole("button", { name: "tasks.create" }));
      expect(mock.create).not.toHaveBeenCalled();
      fireEvent.change(seed, { target: { value: "4294967295" } });
      expect(seed).toBeValid();
      fireEvent.click(screen.getByRole("button", { name: "tasks.create" }));
      await waitFor(() => expect(mock.create).toHaveBeenCalledWith(expect.objectContaining({ inputs: expect.objectContaining({ random_seed: 4294967295 }) })));
      expect(errors).not.toHaveBeenCalled();
    } finally { errors.mockRestore(); }
  });
  it("preserves the largest supported seed in a new immutable plan", async () => {
    const inputs = { dataset: "desi_dr2_bao" as const, model: "lcdm" as const, n_samples: 4000 as const, random_seed: 1234 };
    const current = task({ workflow: "desi_dr2_bao_lcdm", plans: [{ ...task().plans[0], inputs }] });
    mock.get.mockResolvedValue(current); mock.plan.mockResolvedValue(current);
    render(app());
    fireEvent.click(await screen.findByRole("button", { name: "tasks.revise" }));
    const seed = screen.getByRole("spinbutton", { name: "tasks.seed" });
    fireEvent.change(seed, { target: { value: "4294967295" } });
    expect(seed).toBeValid();
    fireEvent.click(screen.getByRole("button", { name: "tasks.save_plan" }));
    await waitFor(() => expect(mock.plan).toHaveBeenCalledWith("task-a", 2, { ...inputs, random_seed: 4294967295 }));
  });
  it.each([-1, .5, 4294967296])("still rejects invalid seed %s before submitting a task", async (value) => {
    render(app("/tasks"));
    fireEvent.change(await screen.findByLabelText("tasks.name"), { target: { value: "Invalid seed study" } });
    fireEvent.change(screen.getByLabelText("tasks.goal"), { target: { value: "Explore the fixed DR2 BAO workflow" } });
    const seed = screen.getByRole("spinbutton", { name: "tasks.seed" });
    fireEvent.change(seed, { target: { value: String(value) } });
    expect(seed).toBeInvalid();
    fireEvent.click(screen.getByRole("button", { name: "tasks.create" }));
    expect(mock.create).not.toHaveBeenCalled();
  });
  it("discards private data and late requests on account change", async () => {
    let finish: (value: ResearchTask) => void = () => {};
    mock.get.mockImplementationOnce(() => new Promise<ResearchTask>((resolve) => { finish = resolve; }));
    const view = render(app()); await waitFor(() => expect(mock.get).toHaveBeenCalled());
    mock.user = { id: "owner-2" }; mock.list.mockResolvedValue({ items: [], total: 0 }); mock.get.mockRejectedValue(new Error("not found"));
    view.rerender(app()); await act(async () => { finish(task()); });
    await waitFor(() => expect(screen.queryByText("Private study A")).not.toBeInTheDocument());
    expect(screen.queryByText("Compare published anchors")).not.toBeInTheDocument();
  });
  it("keeps cancellation confirmation and server integrity errors visible", async () => {
    mock.get.mockResolvedValue(task({ status: "cancelled", stop_confirmed: false, error: "Execution lease expired", can_start: false, can_retry: true }));
    render(app());
    expect(await screen.findByText("tasks.stop_unconfirmed")).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("Execution lease expired");
    expect(screen.queryByText("tasks.stop_confirmed")).not.toBeInTheDocument();
  });
  it.each([409, 410, 503])("withdraws cached report after a failed %s result read and revalidates recovery", async (status) => {
    const output = { task_id: "task-a", plan_version: 1, job_id: "job-a", read_only: true, new_turn_claim_trust: false, text_release: "released", publication_ready: false, scientific_status: "partial", result: { markdown: "# Cached verified report" } };
    mock.get.mockResolvedValue(task({ status: "completed", can_start: false }));
    mock.result.mockResolvedValue(output);
    render(app());
    expect(await screen.findByRole("button", { name: "tasks.download_report" })).toBeInTheDocument();
    mock.result.mockRejectedValue({ response: { status, data: { detail: "Result evidence unavailable" } } });
    fireEvent.click(screen.getByRole("button", { name: "tasks.refresh" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(status === 410 ? "tasks.channel.unavailable" : "tasks.error");
    expect(screen.queryByRole("button", { name: "tasks.download_report" })).not.toBeInTheDocument();
    expect(screen.queryByText("Cached verified report")).not.toBeInTheDocument();
    mock.result.mockResolvedValue(output);
    fireEvent.click(screen.getByRole("button", { name: "tasks.refresh" }));
    expect(await screen.findByRole("button", { name: "tasks.download_report" })).toBeInTheDocument();
    expect(mock.result).toHaveBeenCalledTimes(3);
  });
  it.each([401, 403, 404])("clears cached private detail when an authoritative read returns %s", async (status) => {
    render(app());
    expect(await screen.findByText("Compare published anchors")).toBeInTheDocument();
    mock.get.mockRejectedValue({ response: { status } });
    fireEvent.click(screen.getByRole("button", { name: "tasks.refresh" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("tasks.channel.unavailable");
    expect(screen.queryByText("Compare published anchors")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "tasks.start" })).not.toBeInTheDocument();
    expect(screen.queryByText("task.created")).not.toBeInTheDocument();
  });
  it("preserves sidebar pagination when opening a task from page two", async () => {
    const second = task({ id: "task-b", title: "Page two research" });
    mock.list.mockImplementation(async (offset: number) => ({ items: offset === 50 ? [second] : [task()], total: 51 }));
    mock.get.mockResolvedValue(second);
    render(app("/tasks"));
    fireEvent.click(await screen.findByRole("button", { name: "tasks.next" }));
    await screen.findByText("2 / 2");
    fireEvent.click(screen.getByRole("button", { name: /Page two research/ }));
    expect(await screen.findByRole("heading", { name: "Page two research" })).toBeInTheDocument();
    expect(screen.getByText("2 / 2")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Page two research/ })).toHaveAttribute("aria-current", "page");
    expect(mock.list.mock.calls.at(-1)?.[0]).toBe(50);
  });
  it("ignores a delayed creation response after changing owners", async () => {
    let finish: (value: ResearchTask) => void = () => {};
    mock.create.mockImplementationOnce(() => new Promise<ResearchTask>((resolve) => { finish = resolve; }));
    const view = render(app("/tasks"));
    fireEvent.change(await screen.findByLabelText("tasks.name"), { target: { value: "Owner one study" } });
    fireEvent.change(screen.getByLabelText("tasks.goal"), { target: { value: "Scientific scope" } });
    fireEvent.click(screen.getByRole("button", { name: "tasks.create" }));
    await waitFor(() => expect(mock.create).toHaveBeenCalledTimes(1));
    mock.user = { id: "owner-2" }; mock.list.mockResolvedValue({ items: [], total: 0 });
    view.rerender(app("/tasks"));
    expect(await screen.findByLabelText("tasks.name")).toHaveValue("");
    await act(async () => { finish(task()); });
    expect(mock.get).not.toHaveBeenCalled();
    expect(screen.getByLabelText("tasks.name")).toHaveValue("");
  });
  it("resets historical selection and plan editing on task navigation and browser back", async () => {
    const first = task({ current_plan_version: 2, plans: [task().plans[0], { ...task().plans[0], version: 2 }] });
    const second = task({ id: "task-b", title: "Other study" });
    mock.list.mockResolvedValue({ items: [first, second], total: 2 });
    mock.get.mockImplementation(async (id: string) => id === "task-a" ? first : second);
    render(app());
    const version = await screen.findByLabelText("tasks.view_plan");
    fireEvent.change(version, { target: { value: "1" } });
    fireEvent.click(screen.getByRole("button", { name: "tasks.revise" }));
    expect(screen.getByRole("button", { name: "tasks.save_plan" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Other study/ }));
    expect(await screen.findByRole("heading", { name: "Other study" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "tasks.save_plan" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Browser back" }));
    expect(await screen.findByLabelText("tasks.view_plan")).toHaveValue("2");
    expect(screen.queryByRole("button", { name: "tasks.save_plan" })).not.toBeInTheDocument();
  });
  it.each(["start", "cancel", "retry"] as const)("uses the refreshed version after a stale %s conflict", async (action) => {
    const initial = task({ status: action === "cancel" ? "running" : action === "retry" ? "failed" : "draft",
      can_start: action === "start", can_cancel: action === "cancel", can_retry: action === "retry" });
    mock.get.mockResolvedValue(initial);
    mock.command.mockImplementationOnce(async () => {
      mock.get.mockResolvedValue({ ...initial, version: 9 });
      throw { response: { status: 409, data: { detail: "Task version changed" } } };
    }).mockResolvedValue({ ...initial, version: 10 });
    render(app());
    fireEvent.click(await screen.findByRole("button", { name: `tasks.${action}` }));
    expect(await screen.findByRole("alert")).toHaveTextContent("tasks.error");
    await waitFor(() => expect(mock.get).toHaveBeenCalledTimes(2));
    fireEvent.click(screen.getByRole("button", { name: `tasks.${action}` }));
    await waitFor(() => expect(mock.command).toHaveBeenNthCalledWith(2, "task-a", action, 9));
    expect(mock.command).toHaveBeenNthCalledWith(1, "task-a", action, 2);
  });
  it("loads every event page with the last sequence as its cursor", async () => {
    const events = Array.from({ length: 502 }, (_, index) => ({ seq: index + 1, kind: "task.created", state_version: index + 1,
      payload: {}, created_at: "2026-09-10T00:00:00Z" }));
    mock.events.mockImplementation(async (_id: string, after: number) => ({ items: events.slice(after, after + 500), next_seq: Math.min(after + 500, events.length) }));
    const view = render(app());
    await waitFor(() => expect(view.container.querySelectorAll(".task-events > li")).toHaveLength(502));
    expect(mock.events.mock.calls).toEqual([["task-a", 0], ["task-a", 500]]);
    const sequences = [...view.container.querySelectorAll(".task-events > li > span")].map((node) => node.textContent);
    expect(new Set(sequences).size).toBe(502);
    expect(sequences.at(-1)).toBe("502");
  });
  it("ignores late command responses after navigating to a different task", async () => {
    let finish: (value: ResearchTask) => void = () => {};
    const second = task({ id: "task-b", title: "Other study", goal: "Other scientific scope" });
    mock.list.mockResolvedValue({ items: [task(), second], total: 2 });
    mock.get.mockImplementation(async (id: string) => id === "task-a" ? task() : second);
    mock.command.mockImplementationOnce(() => new Promise<ResearchTask>((resolve) => { finish = resolve; }));
    render(app());
    fireEvent.click(await screen.findByRole("button", { name: "tasks.start" }));
    fireEvent.click(screen.getByRole("button", { name: /Other study/ }));
    expect(await screen.findByText("Other scientific scope")).toBeInTheDocument();
    await act(async () => { finish(task({ status: "queued", version: 3 })); });
    expect(screen.getByText("Other scientific scope")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "tasks.start" })).toBeEnabled();
  });
  it("renders real numeric fields and keeps unsupported publication status visible", () => {
    render(<TaskResultView result={{ task_id: "t", plan_version: 1, job_id: "j", read_only: true, new_turn_claim_trust: false, text_release: "released", publication_ready: false, scientific_status: "partial", result: { anchor_comparison: { baseline_H0_km_s_Mpc: 67.36, baseline_H0_err: .54, target_H0_km_s_Mpc: 73.04, target_H0_err: 1.04 } } }} />);
    expect(screen.getByText("67.36")).toBeInTheDocument(); expect(screen.getByText("73.04")).toBeInTheDocument();
    expect(screen.getByText("tasks.result_scope")).toBeInTheDocument(); expect(screen.getByText("tasks.anchor_caveat")).toBeInTheDocument();
  });
  it("renders report as escaped Markdown and uses actual 94-percent interval fields", () => {
    render(<TaskResultView result={{ task_id: "t", plan_version: 1, job_id: "j", read_only: true, new_turn_claim_trust: false, text_release: "released", publication_ready: false, scientific_status: "partial", result: { markdown: "# Exploratory report\n<script>alert(1)</script>" }, step_results: [{ step_id: "s", key: "run_likelihood", job_id: "c", tool_name: "run_cosmology_likelihood_chain", result: { chain_tier: "exploratory", posterior_summary: { omegam: { median: .3, hdi_low_94: .2, hdi_high_94: .4 } } } }] }} />);
    expect(screen.getByText("0.2 – 0.4")).toBeInTheDocument(); expect(document.querySelector("script")).toBeNull();
    expect(screen.getByRole("button", { name: "tasks.download_report" })).toBeInTheDocument();
  });
  it.each([false, true])("keeps matrix diagnostics separate from independently supported results when a cell readiness flag is %s", (cellReady) => {
    const cell = { label: "BAO only", model: "lcdm", dataset_keys: ["desi_dr2_bao"], execution_level: "executed_not_ready", runnable: false,
      publication_ready: cellReady, config_hash: "matrix-config", warnings: ["Original cell restriction"], result: { publication_ready: cellReady,
        chain_tier: "exploratory", posterior_summary: { omegam: { median: .3, hdi_low_94: .2, hdi_high_94: .4 } },
        publication_gate: { eligible: false, reasons: ["fewer_than_four_independent_chains"] } } };
    render(<TaskResultView result={{ task_id: "matrix-task", plan_version: 1, job_id: "matrix-report", read_only: true, new_turn_claim_trust: false,
      text_release: "released", publication_ready: false, scientific_status: "exploratory", result: { markdown: "Original restricted matrix report" },
      step_results: [{ step_id: "matrix-step", key: "run_matrix", tool_name: "run_research_matrix", job_id: "matrix-job", result: {
        analysis_status: "partial", __tool_status__: "PARTIAL", claim_scope: "research_matrix_diagnostic", publication_ready: false, __do_not_claim__: true,
        do_not_claim_reasons: ["The aggregate is diagnostic only"], matrix: [cell], failure_categories: ["hallucination"] } }] }} />);
    expect(screen.getByRole("table", { name: "tasks.matrix.title" })).toHaveTextContent("desi_dr2_bao");
    expect(screen.getByText("executed not ready")).toBeInTheDocument();
    expect(screen.getByText("tasks.matrix.scope")).toBeVisible();
    expect(screen.queryByText("tasks.posterior")).not.toBeInTheDocument();
    expect(screen.queryByText("tasks.chain_tier")).not.toBeInTheDocument();
    expect(screen.queryByText("hallucination")).not.toBeInTheDocument();
    expect(screen.getByText("0.2 – 0.4")).not.toBeVisible();
    fireEvent.click(screen.getByText("BAO only · tasks.matrix.inspect"));
    expect(screen.getByText("0.2 – 0.4")).toBeVisible();
    expect(screen.getByText("Original cell restriction")).toBeVisible();
    expect(screen.getByRole("table", { name: "tasks.matrix.posterior" })).toBeVisible();
  });
  it("does not expose a matrix or its nested numbers before server text release", () => {
    render(<TaskResultView result={{ task_id: "matrix-task", plan_version: 1, job_id: "matrix-report", read_only: true, new_turn_claim_trust: false,
      text_release: "withheld", publication_ready: false, scientific_status: "unverified", result: {}, step_results: [{ step_id: "matrix-step",
        key: "run_matrix", tool_name: "run_research_matrix", job_id: "matrix-job", result: { matrix: [{ label: "UNRELEASED MATRIX CELL",
          result: { posterior_summary: { H0: { median: 71.234 } } } }] } }] }} />);
    expect(screen.getByText("tasks.channel.withheld")).toBeInTheDocument();
    expect(screen.queryByText(/UNRELEASED MATRIX CELL|71.234/)).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "tasks.download" })).not.toBeInTheDocument();
  });
});

describe("galaxy absolute magnitude vs SFR workflow", () => {
  async function openGalaxyComposer() {
    render(app("/tasks"));
    fireEvent.change(await screen.findByLabelText("tasks.name"), { target: { value: "M_r vs SFR semester study" } });
    fireEvent.change(screen.getByLabelText("tasks.goal"), { target: { value: "How does r-band luminosity relate to star formation?" } });
    fireEvent.change(screen.getByLabelText("tasks.workflow"), { target: { value: "galaxy_absmag_sfr" } });
    expect(screen.getByText("tasks.galaxy_scope")).toBeInTheDocument();
    return screen.getByRole("button", { name: "tasks.create" });
  }
  it("uploads a catalog, fills the owned path and saves the fixed plan", async () => {
    mock.upload.mockResolvedValue({ id: "f1", filename: "galaxies.csv", path: "uploads/owner-1/abc_galaxies.csv", size_bytes: 42 });
    const create = await openGalaxyComposer();
    expect(create).toBeDisabled();
    const file = new File(["z,modelMag_r,sfr_tot_p50\n0.03,17.0,0.1\n"], "galaxies.csv", { type: "text/csv" });
    fireEvent.change(screen.getByLabelText("tasks.galaxy.upload"), { target: { files: [file] } });
    await waitFor(() => expect(screen.getByLabelText("tasks.galaxy.user_file")).toHaveValue("uploads/owner-1/abc_galaxies.csv"));
    expect(mock.upload).toHaveBeenCalledWith(file);
    expect(screen.getByRole("status")).toHaveTextContent("galaxies.csv");
    fireEvent.change(screen.getByLabelText("tasks.galaxy.redshift_max"), { target: { value: "0.08" } });
    fireEvent.change(screen.getByLabelText("tasks.galaxy.source_note"), { target: { value: "SDSS DR17 SkyServer export" } });
    expect(create).toBeEnabled();
    fireEvent.click(create);
    await waitFor(() => expect(mock.create).toHaveBeenCalledTimes(1));
    expect(mock.create.mock.calls[0][0]).toMatchObject({ workflow: "galaxy_absmag_sfr", inputs: {
      user_file: "uploads/owner-1/abc_galaxies.csv", catalog_profile: "sdss_mpajhu_csv", redshift_min: 0.02, redshift_max: 0.08,
      ssfr_split_log10: -11, n_bootstrap: 1000, max_rows: 20000, random_seed: 20260503, source_note: "SDSS DR17 SkyServer export" } });
  });
  it("keeps the plan unsaved after a failed upload or reversed redshift cuts", async () => {
    mock.upload.mockRejectedValueOnce(new Error("413"));
    const create = await openGalaxyComposer();
    const file = new File(["z\n0.03\n"], "too-big.csv", { type: "text/csv" });
    fireEvent.change(screen.getByLabelText("tasks.galaxy.upload"), { target: { files: [file] } });
    expect(await screen.findByRole("alert")).toHaveTextContent("tasks.galaxy.upload_failed");
    expect(screen.getByLabelText("tasks.galaxy.user_file")).toHaveValue("");
    expect(create).toBeDisabled();
    fireEvent.change(screen.getByLabelText("tasks.galaxy.user_file"), { target: { value: "uploads/owner-1/manual.csv" } });
    expect(create).toBeEnabled();
    fireEvent.change(screen.getByLabelText("tasks.galaxy.redshift_min"), { target: { value: "0.1" } });
    expect(create).toBeDisabled();
    fireEvent.click(create);
    expect(mock.create).not.toHaveBeenCalled();
  });
  it("preserves current parameters when an upload finishes after edits", async () => {
    let completeUpload!: (value: { filename: string; path: string }) => void;
    mock.upload.mockReturnValue(new Promise((resolve) => { completeUpload = resolve; }));
    const create = await openGalaxyComposer();
    fireEvent.change(screen.getByLabelText("tasks.galaxy.upload"), { target: { files: [new File(["absmag_r,log_sfr\n-20,0.1"], "catalog.csv")] } });
    fireEvent.change(screen.getByLabelText("tasks.galaxy.catalog_profile"), { target: { value: "generic_absmag_csv" } });
    fireEvent.change(screen.getByLabelText("tasks.galaxy.redshift_max"), { target: { value: "0.08" } });
    fireEvent.change(screen.getByLabelText("tasks.seed"), { target: { value: "20261029" } });
    fireEvent.change(screen.getByLabelText("tasks.galaxy.source_note"), { target: { value: "Updated while uploading" } });
    completeUpload({ filename: "catalog.csv", path: "uploads/owner-1/catalog.csv" });
    await waitFor(() => expect(screen.getByLabelText("tasks.galaxy.user_file")).toHaveValue("uploads/owner-1/catalog.csv"));
    expect(screen.getByLabelText("tasks.galaxy.catalog_profile")).toHaveValue("generic_absmag_csv");
    expect(screen.getByLabelText("tasks.galaxy.redshift_max")).toHaveValue(0.08);
    expect(screen.getByLabelText("tasks.seed")).toHaveValue(20261029);
    expect(screen.getByLabelText("tasks.galaxy.source_note")).toHaveValue("Updated while uploading");
    fireEvent.click(create);
    await waitFor(() => expect(mock.create).toHaveBeenCalledTimes(1));
    expect(mock.create.mock.calls[0][0].inputs).toMatchObject({ catalog_profile: "generic_absmag_csv", redshift_max: 0.08,
      random_seed: 20261029, source_note: "Updated while uploading", user_file: "uploads/owner-1/catalog.csv" });
  });
  it("accepts uploaded CSV names containing spaces and uppercase extensions", async () => {
    mock.upload.mockResolvedValue({ filename: "galaxy sample.CSV", path: "uploads/owner-1/abc_galaxy sample.CSV" });
    const create = await openGalaxyComposer();
    fireEvent.change(screen.getByLabelText("tasks.galaxy.upload"), { target: { files: [new File(["absmag_r,log_sfr\n-20,0.1"], "galaxy sample.CSV")] } });
    await waitFor(() => expect(screen.getByLabelText("tasks.galaxy.user_file")).toHaveValue("uploads/owner-1/abc_galaxy sample.CSV"));
    expect(screen.getByLabelText("tasks.galaxy.user_file")).toBeValid();
    expect(create).toBeEnabled();
    fireEvent.click(create);
    await waitFor(() => expect(mock.create).toHaveBeenCalledTimes(1));
    expect(mock.create.mock.calls[0][0].inputs.user_file).toBe("uploads/owner-1/abc_galaxy sample.CSV");
  });
  it.each(["create", "revise"])("waits for a replacement catalog upload before %s saves", async (mode) => {
    let completeUpload!: (value: { filename: string; path: string }) => void;
    mock.upload.mockReturnValue(new Promise((resolve) => { completeUpload = resolve; }));
    const previous = { user_file: "uploads/owner-1/previous.csv", catalog_profile: "sdss_mpajhu_csv" as const,
      redshift_min: 0.02, redshift_max: 0.05, ssfr_split_log10: -11, n_bootstrap: 1000 as const,
      random_seed: 20260503, max_rows: 20000 as const, source_note: "Previous catalog" };
    if (mode === "create") {
      await openGalaxyComposer();
      fireEvent.change(screen.getByLabelText("tasks.galaxy.user_file"), { target: { value: previous.user_file } });
    } else {
      const saved = task({ workflow: "galaxy_absmag_sfr", plans: [{ ...task().plans[0], inputs: previous }] });
      mock.get.mockResolvedValue(saved); mock.plan.mockResolvedValue(saved);
      render(app());
      fireEvent.click(await screen.findByRole("button", { name: "tasks.revise" }));
    }
    const save = screen.getByRole("button", { name: mode === "create" ? "tasks.create" : "tasks.save_plan" });
    expect(save).toBeEnabled();
    const path = screen.getByLabelText("tasks.galaxy.user_file");
    const upload = screen.getByLabelText("tasks.galaxy.upload");
    fireEvent.change(upload, { target: { files: [new File(["absmag_r,log_sfr\n-20,0.1"], "replacement.csv")] } });
    expect(path).toHaveValue("");
    expect(path).toBeDisabled();
    expect(upload).toBeDisabled();
    expect(save).toBeDisabled();
    fireEvent.click(save);
    expect(mock.create).not.toHaveBeenCalled();
    expect(mock.plan).not.toHaveBeenCalled();
    fireEvent.change(screen.getByLabelText("tasks.galaxy.source_note"), { target: { value: "Replacement catalog" } });
    completeUpload({ filename: "replacement.csv", path: "uploads/owner-1/replacement.csv" });
    await waitFor(() => expect(path).toHaveValue("uploads/owner-1/replacement.csv"));
    expect(path).toBeEnabled();
    expect(save).toBeEnabled();
    fireEvent.click(save);
    const request = mode === "create" ? mock.create : mock.plan;
    await waitFor(() => expect(request).toHaveBeenCalledTimes(1));
    const inputs = mode === "create" ? request.mock.calls[0][0].inputs : request.mock.calls[0][2];
    expect(inputs).toMatchObject({ user_file: "uploads/owner-1/replacement.csv", source_note: "Replacement catalog" });
  });
  it("renders the exploratory relation, its subsets and its limits", () => {
    const relation = {
      relations: { absmag_vs_log_sfr: { correlation: { n: 150, spearman_rho: -0.82, spearman_p: 0, pearson_r: -0.8, pearson_p: 0 },
        linear_fit: { ols_slope: -0.41, ols_slope_ci_16_84: [-0.44, -0.38] },
        binned: { bins: [{ absmag_low: -22, absmag_high: -21, n: 40, median: 0.5, p16: 0.3, p84: 0.7 }] } } },
      sample: { n: 150 }, catalog: { user_file: "uploads/owner-1/x.csv", sha256: "abc", n_rows_in_file: 152, n_after_cuts: 150 },
      subsets: { star_forming: { n: 100, correlation: { spearman_rho: -0.9 }, linear_fit: { ols_slope: -0.45 } } },
      limitations: ["No K-correction was applied to the derived absolute magnitudes."],
      publication_gate: { reasons: ["no_k_correction_applied"] },
    };
    render(<TaskResultView result={{ task_id: "task-a", plan_version: 1, job_id: "task-1", read_only: true, new_turn_claim_trust: false, publication_ready: false,
      scientific_status: "exploratory", text_release: "released", result: {},
      step_results: [{ step_id: "s1", key: "analyze_relation", tool_name: "analyze_galaxy_absmag_sfr", job_id: "task-1", result: relation }] }} />);
    expect(screen.getByRole("region", { name: "tasks.galaxy.result_title" })).toBeInTheDocument();
    expect(screen.getByText("-0.82")).toBeInTheDocument();
    expect(screen.getByText("-0.41")).toBeInTheDocument();
    expect(screen.getByRole("table", { name: "tasks.galaxy.bins_title" })).toHaveTextContent("40");
    expect(screen.getByRole("table", { name: "tasks.galaxy.subsets_title" })).toHaveTextContent("star_forming");
    expect(screen.getByText("No K-correction was applied to the derived absolute magnitudes.")).toBeInTheDocument();
    expect(screen.getAllByText(/no_k_correction_applied/).length).toBeGreaterThan(0);
  });
});
