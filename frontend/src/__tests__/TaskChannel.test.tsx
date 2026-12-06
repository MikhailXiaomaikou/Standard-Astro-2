import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ChatTaskContext } from "../pages/Chat/ChatTaskContext";
import TaskResultView from "../pages/ResearchTasks/TaskResultView";
import TaskBudgetView from "../pages/ResearchTasks/TaskBudgetView";
import type { ResearchTask, TaskResult } from "../api/researchTasks";

const mock = vi.hoisted(() => ({ get: vi.fn(), events: vi.fn(), result: vi.fn(), create: vi.fn(), command: vi.fn(), list: vi.fn(), persist: vi.fn(),
  originalGet: vi.fn(), audit: vi.fn(), workspaces: vi.fn(), sources: vi.fn(), registry: vi.fn(), translate: (key: string) => key }));
vi.mock("../i18n", () => ({ useI18n: () => ({ lang: "en", t: mock.translate }) }));
// Audit fix: the composer now offers the Union3 workflow only when the server
// reports research_tasks_union3_enabled, so the config used by the Union3
// creation test below carries that flag.
vi.mock("../api/client", () => ({ getRuntimeConfig: async () => ({ research_tasks_enabled: true, research_tasks_union3_enabled: true }), default: { get: mock.originalGet },
  getClaimAudit: mock.audit, listResearchWorkspaces: mock.workspaces, listSourceDocuments: mock.sources, listRegisteredWorkflows: mock.registry }));
vi.mock("../api/researchTasks", () => ({ getTask: mock.get, getTaskEvents: mock.events, getTaskResult: mock.result,
  createTask: mock.create, taskCommand: mock.command, listTasks: mock.list, taskError: (_error: unknown, fallback: string) => fallback }));

const task = { id: "same-task", title: "Saved question", goal: "Compare anchors", workflow: "h0_anchor_comparison",
  status: "draft", version: 7, current_plan_version: 1, scientific_status: "unverified", publication_ready: false,
  can_start: true, can_cancel: false, can_retry: false, stop_confirmed: false, error: null,
  created_at: "2026-09-10T00:00:00Z", updated_at: "2026-09-10T00:00:00Z", plans: [], steps: [], executions: [],
  mode: "execute", text_release: "pending", linked_records: [] } as unknown as ResearchTask;

beforeEach(() => {
  vi.clearAllMocks(); mock.get.mockResolvedValue(task); mock.events.mockResolvedValue({ items: [], next_seq: 0 });
  mock.list.mockResolvedValue({ items: [], total: 0 }); mock.create.mockResolvedValue(task); mock.persist.mockResolvedValue("session-owned");
  mock.command.mockImplementation(async () => {
    const updated = { ...task, status: "running", version: 8, can_start: false, can_cancel: true };
    mock.get.mockResolvedValue(updated);
    return updated;
  });
});
afterEach(() => { cleanup(); vi.useRealTimers(); });

describe("shared persisted research channel", () => {
  it("keeps calculation, verification and finalization budgets separate without private scheduler state", () => {
    const budget = { limits: { max_attempts: 4, verification_max_attempts: 6, finalization_max_attempts: 6 },
      usage: { attempts: 1, verification_attempts: 2, finalization_attempts: 3, elapsed_seconds: 12,
        control_state: { private_checkpoint: "PRIVATE_SCHEDULER_STATE" } } };
    render(<TaskBudgetView budget={budget} />);
    for (const [key, text] of [["attempts", "1 / 4"], ["verification_attempts", "2 / 6"], ["finalization_attempts", "3 / 6"]]) {
      expect(screen.getByText(`tasks.channel.budget.${key}`).parentElement).toHaveTextContent(text);
    }
    expect(screen.queryByText(/PRIVATE_SCHEDULER_STATE/)).not.toBeInTheDocument();
    expect(screen.queryByText("tasks.channel.budget.primary_elapsed_seconds")).not.toBeInTheDocument();
  });
  it("creates an actual task in chat with a persisted owned session", async () => {
    render(<MemoryRouter><ChatTaskContext ownerId="owner" authLoading={false} latestUserMessage="Compare anchors"
      ensureSession={mock.persist} chatSessionId={null} /></MemoryRouter>);
    fireEvent.click(await screen.findByRole("button", { name: "tasks.channel.create_here" }));
    fireEvent.change(await screen.findByLabelText("tasks.name"), { target: { value: "A saved comparison" } });
    fireEvent.click(screen.getByRole("button", { name: "tasks.create" }));
    await waitFor(() => expect(mock.create).toHaveBeenCalledWith(expect.objectContaining({ title: "A saved comparison", goal: "Compare anchors", chat_session_id: "session-owned" })));
    expect(mock.persist).toHaveBeenCalledTimes(1);
    expect(await screen.findByText("Saved question")).toBeInTheDocument();
  });

  it("starts and cancels the same server task directly from chat", async () => {
    render(<MemoryRouter initialEntries={["/chat?task=same-task"]}><ChatTaskContext ownerId="owner" authLoading={false} latestUserMessage="" /></MemoryRouter>);
    fireEvent.click(await screen.findByRole("button", { name: "tasks.start" }));
    await waitFor(() => expect(mock.command).toHaveBeenCalledWith("same-task", "start", 7));
    mock.get.mockResolvedValue({ ...task, status: "running", version: 8, can_start: false, can_cancel: true });
    fireEvent.click(await screen.findByRole("button", { name: "tasks.cancel" }));
    await waitFor(() => expect(mock.command).toHaveBeenCalledWith("same-task", "cancel", 8));
  });

  it("withholds report text and downloads until the server explicitly releases it", () => {
    const result = { task_id: "same-task", plan_version: 1, job_id: "job", read_only: true, new_turn_claim_trust: false,
      publication_ready: false, scientific_status: "blocked", text_release: "withheld", result: { markdown: "UNRELEASED SCIENTIFIC CLAIM" } } as unknown as TaskResult;
    render(<TaskResultView result={result} />);
    expect(screen.queryByText("UNRELEASED SCIENTIFIC CLAIM")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "tasks.download" })).not.toBeInTheDocument();
    expect(screen.getByText("tasks.channel.withheld")).toBeInTheDocument();
  });

  it("keeps a verified WITHHELD scientific verdict visible without promoting it", () => {
    const result = { task_id: "same-task", plan_version: 1, job_id: "job", read_only: true, new_turn_claim_trust: false,
      publication_ready: false, scientific_status: "withheld", text_release: "released", result: { markdown: "WITHHELD: reproduction and review remain incomplete." } } as TaskResult;
    render(<TaskResultView result={result} />);
    expect(screen.getByText("WITHHELD: reproduction and review remain incomplete.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "tasks.download_report" })).toBeInTheDocument();
  });

  it("loads an earlier plan's server-released WITHHELD report even with withheld steps", async () => {
    mock.get.mockResolvedValue({ ...task, current_plan_version: 2, plans: [{ version: 1 }, { version: 2 }],
      steps: [{ id: "past-verification", plan_version: 1, tool_name: "independent_verification", status: "withheld" }] });
    mock.result.mockResolvedValue({ task_id: "same-task", plan_version: 1, job_id: "job", read_only: true, new_turn_claim_trust: false,
      text_release: "released", scientific_status: "withheld", publication_ready: false, result: { markdown: "Historical WITHHELD report" } });
    render(<MemoryRouter initialEntries={["/chat?task=same-task"]}><ChatTaskContext ownerId="owner" authLoading={false} latestUserMessage="" /></MemoryRouter>);
    fireEvent.change(await screen.findByRole("combobox", { name: "tasks.view_plan" }), { target: { value: "1" } });
    expect(await screen.findByText("Historical WITHHELD report")).toBeInTheDocument();
    expect(mock.result).toHaveBeenCalledWith("same-task", 1);
    expect(screen.getByText("tasks.historical_view")).toBeInTheDocument();
  });

  it("recovers the server-linked task from a saved chat session", async () => {
    mock.list.mockResolvedValue({ items: [task], total: 1 });
    render(<MemoryRouter><ChatTaskContext ownerId="owner" authLoading={false} latestUserMessage="" chatSessionId="session-owned" /></MemoryRouter>);
    fireEvent.change(await screen.findByRole("combobox", { name: "tasks.channel.session_tasks" }), { target: { value: "same-task" } });
    expect(await screen.findByRole("button", { name: "tasks.start" })).toBeInTheDocument();
    expect(mock.list).toHaveBeenCalledWith(0, { chat_session_id: "session-owned" });
    expect(mock.get).toHaveBeenCalledWith("same-task");
    expect(mock.create).not.toHaveBeenCalled();
  });

  it("keeps original record projections read only even if stale action flags are true", async () => {
    mock.get.mockResolvedValue({ ...task, mode: "record_only", current_plan_version: 0, can_cancel: true, can_retry: true });
    render(<MemoryRouter initialEntries={["/chat?task=same-task"]}><ChatTaskContext ownerId="owner" authLoading={false} latestUserMessage="" /></MemoryRouter>);
    expect(await screen.findByText("tasks.channel.record_only")).toBeInTheDocument();
    for (const action of ["start", "cancel", "retry", "revise"]) expect(screen.queryByRole("button", { name: `tasks.${action}` })).not.toBeInTheDocument();
    expect(mock.command).not.toHaveBeenCalled();
  });

  it("supplements event history and releases only the verified task result after reconnect", async () => {
    vi.useFakeTimers();
    const event = (seq: number) => ({ seq, kind: "task.step.completed", state_version: seq, payload: {}, created_at: task.created_at });
    mock.get.mockResolvedValueOnce({ ...task, status: "running", text_release: "pending" })
      .mockRejectedValueOnce({ response: { status: 503 } })
      .mockResolvedValue({ ...task, status: "completed", text_release: "released", scientific_status: "partial" });
    mock.events.mockResolvedValueOnce({ items: [event(1)], next_seq: 1 })
      .mockResolvedValueOnce({ items: [], next_seq: 1 })
      .mockResolvedValue({ items: [event(1), event(2)], next_seq: 2 });
    mock.result.mockResolvedValue({ task_id: "same-task", plan_version: 1, job_id: "job", read_only: true, new_turn_claim_trust: false,
      text_release: "released", scientific_status: "partial", publication_ready: false, result: { markdown: "Server verified limited report" } });
    const view = render(<MemoryRouter initialEntries={["/chat?task=same-task"]}><ChatTaskContext ownerId="owner" authLoading={false} latestUserMessage="" /></MemoryRouter>);
    await act(async () => { await Promise.resolve(); });
    expect(mock.result).not.toHaveBeenCalled();
    expect(screen.queryByText("Server verified limited report")).not.toBeInTheDocument();
    await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
    expect(screen.queryByRole("button", { name: "tasks.download_report" })).not.toBeInTheDocument();
    await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
    expect(screen.getByText("Server verified limited report")).toBeInTheDocument();
    expect(view.container.querySelectorAll(".task-events > li")).toHaveLength(2);
    expect(mock.events.mock.calls.map((args) => args[1])).toEqual([0, 1, 1]);
    expect(screen.getByText("tasks.channel.history")).toBeInTheDocument();
  });

  it("uses original registered source identifiers for a Union3 task", async () => {
    mock.workspaces.mockResolvedValue({ items: [{ workspace_id: "workspace-owned", title: "My workspace", status: "ACTIVE" }] });
    mock.sources.mockResolvedValue({ items: [{ source_document_id: "source-owned", source_profile_key: "union3_arxiv_v1", canonical_identifier: "2311.12098v4", version: 1,
      extraction: { extraction_payload: { candidates: [{ candidate_id: "candidate-real", claim_text: "An extracted source claim", candidate_type: "parameter_interval", claim_scope: "sn_only", model_scope: "flat_lcdm", data_scope: "union3" }] } } }] });
    const workflow = { workflow_id: "registered-union3", workflow_version: "1.0.0", status: "REGISTERED", display_name: "Registered Union3",
      compatibility: { source_profile_keys: ["union3_arxiv_v1"], candidate_types: ["parameter_interval"], model_scopes: ["flat_lcdm"], data_scopes: ["union3"] } };
    mock.registry.mockResolvedValue({ items: [workflow, { ...workflow, workflow_id: "revoked", status: "REVOKED", display_name: "Revoked workflow" }] });
    render(<MemoryRouter><ChatTaskContext ownerId="owner" authLoading={false} latestUserMessage="Inspect this Union3 claim" ensureSession={mock.persist} /></MemoryRouter>);
    fireEvent.click(screen.getByRole("button", { name: "tasks.channel.create_here" }));
    fireEvent.change(screen.getByLabelText("tasks.name"), { target: { value: "Source-bound study" } });
    fireEvent.change(screen.getByLabelText("tasks.workflow"), { target: { value: "union3_registered" } });
    await screen.findByRole("option", { name: "My workspace" });
    fireEvent.change(screen.getByLabelText("tasks.channel.workspace"), { target: { value: "workspace-owned" } });
    await screen.findByRole("option", { name: "2311.12098v4 · v1" });
    fireEvent.change(screen.getByLabelText("tasks.channel.source_document_id"), { target: { value: "source-owned" } });
    fireEvent.change(screen.getByLabelText("tasks.channel.candidate_id"), { target: { value: "candidate-real" } });
    expect(screen.queryByRole("option", { name: /Revoked workflow/ })).not.toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("tasks.channel.workflow_key"), { target: { value: "registered-union3" } });
    fireEvent.click(screen.getByRole("button", { name: "tasks.create" }));
    await waitFor(() => expect(mock.create).toHaveBeenCalledWith(expect.objectContaining({ workflow: "union3_registered", workspace_id: "workspace-owned",
      inputs: { source_document_id: "source-owned", candidate_id: "candidate-real", workflow_key: "registered-union3" }, chat_session_id: "session-owned" })));
  });

  it("reads linked original job metadata without exposing its unverified result body", async () => {
    mock.get.mockResolvedValue({ ...task, linked_records: [{ kind: "job", id: "original-job", status: "completed", plan_version: 1, url: "/api/jobs/original-job" }] });
    mock.originalGet.mockResolvedValue({ data: { job_id: "original-job", tool_name: "registered_tool", status: "completed", result: { markdown: "UNVERIFIED ORIGINAL BODY" } } });
    render(<MemoryRouter initialEntries={["/chat?task=same-task"]}><ChatTaskContext ownerId="owner" authLoading={false} latestUserMessage="" /></MemoryRouter>);
    fireEvent.click(await screen.findByRole("button", { name: "tasks.channel.inspect" }));
    await waitFor(() => expect(mock.originalGet).toHaveBeenCalledWith("/api/jobs/original-job"));
    expect(await screen.findByText(/registered_tool/)).toBeInTheDocument();
    expect(screen.queryByText(/UNVERIFIED ORIGINAL BODY/)).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "tasks.download_report" })).not.toBeInTheDocument();
  });

  it("ignores a late draft-session response after changing conversations", async () => {
    let finish!: (id: string) => void;
    mock.persist.mockReturnValue(new Promise<string>((resolve) => { finish = resolve; }));
    const view = render(<MemoryRouter><ChatTaskContext ownerId="owner" authLoading={false} latestUserMessage="Old goal" ensureSession={mock.persist} conversationKey="conversation-a" /></MemoryRouter>);
    fireEvent.click(screen.getByRole("button", { name: "tasks.channel.create_here" }));
    fireEvent.change(screen.getByLabelText("tasks.name"), { target: { value: "Old task draft" } });
    fireEvent.click(screen.getByRole("button", { name: "tasks.create" }));
    await waitFor(() => expect(mock.persist).toHaveBeenCalled());
    view.rerender(<MemoryRouter><ChatTaskContext ownerId="owner" authLoading={false} latestUserMessage="New goal" ensureSession={mock.persist} conversationKey="conversation-b" /></MemoryRouter>);
    await act(async () => { finish("old-session"); });
    expect(mock.create).not.toHaveBeenCalled();
    expect(screen.queryByDisplayValue("Old task draft")).not.toBeInTheDocument();
  });

  it("keeps a verified report open during polling and removes it on failed revalidation", async () => {
    vi.useFakeTimers();
    mock.get.mockResolvedValue({ ...task, status: "completed", text_release: "released" });
    const output = { task_id: "same-task", plan_version: 1, job_id: "job", read_only: true, new_turn_claim_trust: false,
      text_release: "released", publication_ready: false, scientific_status: "partial", result: { markdown: "A verified report to read" } };
    mock.result.mockResolvedValue(output);
    render(<MemoryRouter initialEntries={["/chat?task=same-task"]}><ChatTaskContext ownerId="owner" authLoading={false} latestUserMessage="" /></MemoryRouter>);
    await act(async () => { await Promise.resolve(); });
    const summary = screen.getByText("tasks.read_report");
    const details = summary.closest("details")!;
    fireEvent.click(summary);
    expect(details.open).toBe(true);
    // Audit fix: a completed task is no longer polled every 2 s; it is
    // revalidated every 30 s. The timers below follow that cadence; the
    // behaviour pinned (report stays open across a poll, and is removed when
    // revalidation fails) is unchanged.
    await act(async () => { await vi.advanceTimersByTimeAsync(30_000); });
    expect(mock.get).toHaveBeenCalledTimes(2);
    expect(screen.getByText("tasks.read_report").closest("details")).toBe(details);
    expect(details.open).toBe(true);
    mock.result.mockRejectedValue({ response: { status: 409 } });
    await act(async () => { await vi.advanceTimersByTimeAsync(30_000); });
    expect(screen.queryByText("A verified report to read")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "tasks.download_report" })).not.toBeInTheDocument();
  });
});
