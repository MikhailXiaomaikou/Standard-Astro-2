import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter, useLocation, useNavigate } from "react-router-dom";
import type { ResearchTask } from "../api/researchTasks";
import { ChatTaskContext } from "../pages/Chat/ChatTaskContext";

const getTask = vi.hoisted(() => vi.fn());
vi.mock("../api/researchTasks", () => ({ getTask,
  getTaskEvents: async () => ({ items: [], next_seq: 0 }),
  getTaskResult: async () => ({ task_id: "task-1", plan_version: 2, read_only: true, new_turn_claim_trust: false, text_release: "released", result: {} }),
  taskError: (_failure: unknown, fallback: string) => fallback,
}));
vi.mock("../i18n", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../i18n")>();
  return { ...actual, useI18n: () => ({ lang: "en", t: actual.t }) };
});

function task(id = "task-1", goal = "Compare the published anchors"): ResearchTask {
  return {
    id, title: "Anchor comparison", goal, status: "completed", version: 4,
    current_plan_version: 2, workflow: "h0_anchor_comparison", scientific_status: "partial",
    publication_ready: false, can_start: false, can_cancel: false, can_retry: false, stop_confirmed: false, error: null,
    created_at: "2026-09-10T00:00:00Z", updated_at: "2026-09-10T00:00:00Z",
    plans: [{ version: 2, inputs: { baseline_cosmology: "planck18", target_cosmology: "riess22_shoes" }, inputs_hash: "hash", created_at: "2026-09-10T00:00:00Z" }],
    steps: [], executions: [],
  };
}

function Location() {
  const location = useLocation();
  const navigate = useNavigate();
  return <>
    <output data-testid="location">{location.pathname}{location.search}</output>
    <button onClick={() => navigate("/chat?task=task-2")}>Change task</button>
  </>;
}

function Harness({ ownerId = "owner-a", goal = "", loading = false, route = "/chat?task=task-1" }: {
  ownerId?: string | null; goal?: string; loading?: boolean; route?: string;
}) {
  return <MemoryRouter initialEntries={[route]}>
    <ChatTaskContext ownerId={ownerId} authLoading={loading} latestUserMessage={goal} />
    <Location />
  </MemoryRouter>;
}

beforeEach(() => { getTask.mockReset(); });
afterEach(() => { cleanup(); vi.useRealTimers(); });

describe("Chat research task context", () => {
  it("prefills a reviewable goal without loading a task or running tools", async () => {
    const goal = "Compare BAO & SN? Keep Ωm explicit.";
    render(<Harness route="/chat" goal={goal} />);
    const link = screen.getByRole("link", { name: /Create a research plan/ });
    expect(new URL(link.getAttribute("href")!, "https://example.invalid").searchParams.get("goal")).toBe(goal);
    fireEvent.click(link);
    expect(screen.getByTestId("location").textContent).toMatch(/^\/tasks\?goal=/);
    await act(async () => { await vi.dynamicImportSettled(); });
    expect(getTask).not.toHaveBeenCalled();
  });

  it("shows only server task context and keeps the new-turn evidence boundary visible", async () => {
    getTask.mockResolvedValue(task());
    render(<Harness />);
    expect(await screen.findByText("Compare the published anchors")).toBeInTheDocument();
    expect(screen.getByText("Current plan 2")).toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: "View saved version" })).toHaveValue("2");
    expect(screen.getAllByText("Completed").length).toBeGreaterThan(0);
    expect(screen.getByText(/does not verify numerical claims in this chat turn/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("link", { name: /Open research task/ }));
    expect(screen.getByTestId("location")).toHaveTextContent("/tasks/task-1");
    expect(getTask).toHaveBeenCalledWith("task-1");
  });

  it("makes no task request while authentication loads or after logout", async () => {
    const view = render(<Harness loading goal="Private goal" />);
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
    await act(async () => { await vi.dynamicImportSettled(); });
    expect(getTask).not.toHaveBeenCalled();
    getTask.mockResolvedValue(task());
    view.rerender(<Harness goal="Private goal" />);
    await screen.findByText("Compare the published anchors");
    view.rerender(<Harness ownerId={null} goal="Private goal" />);
    expect(screen.getByText("Sign in to view this research task.")).toBeInTheDocument();
    expect(screen.queryByText("Compare the published anchors")).not.toBeInTheDocument();
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
  });

  it("clears the previous account before fetching the same task for a new account", async () => {
    getTask.mockResolvedValueOnce(task("task-1", "Owner A confidential goal"));
    const view = render(<Harness />);
    await screen.findByText("Owner A confidential goal");
    getTask.mockRejectedValueOnce({ response: { status: 404 } });
    view.rerender(<Harness ownerId="owner-b" />);
    expect(screen.queryByText("Owner A confidential goal")).not.toBeInTheDocument();
    await screen.findByText(/unavailable for this account/);
    expect(getTask).toHaveBeenCalledTimes(2);
    expect(screen.queryByRole("link", { name: /Open research task/ })).not.toBeInTheDocument();
  });

  it("ignores a previous account's late response", async () => {
    let resolveOld!: (value: ResearchTask) => void;
    getTask.mockReturnValueOnce(new Promise<ResearchTask>((resolve) => { resolveOld = resolve; }));
    const view = render(<Harness />);
    await waitFor(() => expect(getTask).toHaveBeenCalledTimes(1));
    getTask.mockResolvedValueOnce(task("task-1", "Owner B authorized goal"));
    view.rerender(<Harness ownerId="owner-b" />);
    await screen.findByText("Owner B authorized goal");
    await act(async () => { resolveOld(task("task-1", "Owner A confidential goal")); });
    expect(screen.queryByText("Owner A confidential goal")).not.toBeInTheDocument();
    expect(screen.getByText("Owner B authorized goal")).toBeInTheDocument();
  });

  it("clears old context on task navigation and handles a missing target", async () => {
    getTask.mockResolvedValueOnce(task());
    render(<Harness />);
    await screen.findByText("Compare the published anchors");
    getTask.mockRejectedValueOnce({ response: { status: 404 } });
    fireEvent.click(screen.getByRole("button", { name: "Change task" }));
    expect(screen.queryByText("Compare the published anchors")).not.toBeInTheDocument();
    await screen.findByText(/unavailable for this account/);
    expect(getTask).toHaveBeenLastCalledWith("task-2");
  });

  it("refreshes terminal records, removes revoked content, and stops polling on denied access", async () => {
    vi.useFakeTimers();
    getTask.mockResolvedValueOnce(task()).mockRejectedValueOnce({ response: { status: 403 } });
    render(<Harness />);
    await act(async () => { await vi.dynamicImportSettled(); });
    expect(screen.getByText("Compare the published anchors")).toBeInTheDocument();
    // Audit fix: a completed task is revalidated every 30 s instead of being
    // polled every 2 s, so the revocation is observed on that cadence. The
    // behaviour pinned (revoked content is removed, polling then stops) is
    // unchanged.
    await act(async () => { await vi.advanceTimersByTimeAsync(30_000); });
    expect(screen.queryByText("Compare the published anchors")).not.toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("unavailable for this account");
    await act(async () => { await vi.advanceTimersByTimeAsync(120_000); });
    expect(getTask).toHaveBeenCalledTimes(2);
  });

  it("stops polling when the banner unmounts", async () => {
    vi.useFakeTimers();
    getTask.mockResolvedValue(task());
    const view = render(<Harness />);
    await act(async () => { await vi.dynamicImportSettled(); });
    view.unmount();
    await act(async () => { await vi.advanceTimersByTimeAsync(15000); });
    expect(getTask).toHaveBeenCalledTimes(1);
  });

  it("makes an overlong goal's truncation visible before navigating", () => {
    render(<Harness route="/chat" goal={"x".repeat(4001)} />);
    expect(screen.getByText(/first 4,000 characters/)).toBeInTheDocument();
    const href = screen.getByRole("link", { name: /Create a research plan/ }).getAttribute("href")!;
    expect(new URL(href, "https://example.invalid").searchParams.get("goal")).toHaveLength(4000);
  });
});
