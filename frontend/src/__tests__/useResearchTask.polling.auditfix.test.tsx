/**
 * Audit regression: the task detail poll used to hit the server every 2 s
 * for as long as the view was mounted, whatever the task state.
 *
 * - a task in a terminal state is only revalidated at a slow cadence;
 * - consecutive failures back off instead of retrying every 2 s;
 * - a hidden tab does not poll and catches up when it becomes visible;
 * - unmount stops everything.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, renderHook } from "@testing-library/react";

const api = vi.hoisted(() => ({
  getTask: vi.fn(),
  getTaskEvents: vi.fn(),
  getTaskResult: vi.fn(),
}));

vi.mock("../api/researchTasks", () => ({
  getTask: api.getTask,
  getTaskEvents: api.getTaskEvents,
  getTaskResult: api.getTaskResult,
  taskError: (_failure: unknown, fallback: string) => fallback,
}));

import { useResearchTask } from "../hooks/useResearchTask";

const BASE_TASK = {
  id: "task-1",
  version: 3,
  current_plan_version: 1,
  plans: [{ version: 1 }],
  status: "running",
  text_release: "pending",
};

function taskWith(overrides: Record<string, unknown>) {
  return { ...BASE_TASK, ...overrides };
}

let hidden = false;

function setHidden(value: boolean) {
  hidden = value;
  document.dispatchEvent(new Event("visibilitychange"));
}

async function advance(ms: number) {
  await act(async () => { await vi.advanceTimersByTimeAsync(ms); });
}

function mountHook() {
  return renderHook(() => useResearchTask("owner", "task-1", null, "fallback error"));
}

describe("useResearchTask polling (audit regression)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.useFakeTimers();
    hidden = false;
    Object.defineProperty(document, "hidden", { configurable: true, get: () => hidden });
    api.getTaskEvents.mockResolvedValue({ items: [], next_seq: 0 });
    api.getTaskResult.mockResolvedValue({ task_id: "task-1", plan_version: 1, result: { markdown: "report" } });
  });

  afterEach(() => {
    vi.useRealTimers();
    delete (document as { hidden?: boolean }).hidden;
  });

  it("keeps polling a running task every 2 s", async () => {
    api.getTask.mockResolvedValue(taskWith({ status: "running" }));
    mountHook();
    await advance(0);
    expect(api.getTask).toHaveBeenCalledTimes(1);

    await advance(6000);
    expect(api.getTask).toHaveBeenCalledTimes(4);
  });

  it.each(["completed", "failed", "cancelled"])("stops the 2 s poll once the task is %s and only revalidates slowly", async (status) => {
    api.getTask.mockResolvedValue(taskWith({ status, text_release: status === "completed" ? "released" : "pending" }));
    const view = mountHook();
    await advance(0);
    expect(view.result.current.task?.status).toBe(status);

    await advance(29_000);
    expect(api.getTask).toHaveBeenCalledTimes(1);
    if (status === "completed") expect(api.getTaskResult).toHaveBeenCalledTimes(1);

    // The verified result is still revalidated, just not every 2 s.
    await advance(2000);
    expect(api.getTask).toHaveBeenCalledTimes(2);
  });

  it("resumes the fast poll when a settled task is refreshed into an active state", async () => {
    api.getTask.mockResolvedValue(taskWith({ status: "failed" }));
    const view = mountHook();
    await advance(10_000);
    expect(api.getTask).toHaveBeenCalledTimes(1);

    api.getTask.mockResolvedValue(taskWith({ status: "queued", version: 4 }));
    act(() => view.result.current.refresh());
    await advance(0);
    await advance(4000);
    expect(api.getTask).toHaveBeenCalledTimes(4);
  });

  it("backs off after consecutive failures instead of retrying every 2 s", async () => {
    api.getTask.mockRejectedValue({ response: { status: 503 } });
    mountHook();
    await advance(0);

    // Retries at +2 s, +4 s, +8 s, +16 s: five attempts in the first 30 s
    // where the fixed 2 s loop made sixteen.
    await advance(30_000);
    expect(api.getTask).toHaveBeenCalledTimes(5);

    // A success resets the cadence.
    api.getTask.mockResolvedValue(taskWith({ status: "running" }));
    await advance(32_000);
    const afterRecovery = api.getTask.mock.calls.length;
    await advance(4000);
    expect(api.getTask.mock.calls.length).toBe(afterRecovery + 2);
  });

  it("does not poll while the tab is hidden and catches up when it is visible again", async () => {
    api.getTask.mockResolvedValue(taskWith({ status: "running" }));
    mountHook();
    await advance(0);
    expect(api.getTask).toHaveBeenCalledTimes(1);

    act(() => setHidden(true));
    await advance(20_000);
    expect(api.getTask).toHaveBeenCalledTimes(1);

    act(() => setHidden(false));
    await advance(0);
    expect(api.getTask).toHaveBeenCalledTimes(2);
    await advance(2000);
    expect(api.getTask).toHaveBeenCalledTimes(3);
  });

  it("stops polling on unmount, including a hidden-tab wake-up", async () => {
    api.getTask.mockResolvedValue(taskWith({ status: "running" }));
    const view = mountHook();
    await advance(0);
    act(() => setHidden(true));
    await advance(4000);

    view.unmount();
    act(() => setHidden(false));
    await advance(60_000);
    expect(api.getTask).toHaveBeenCalledTimes(1);
  });
});
