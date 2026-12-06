import { useCallback, useEffect, useState } from "react";
import { getTask, getTaskEvents, getTaskResult, taskError } from "../api/researchTasks";
import type { ResearchTask, TaskEvent, TaskResult } from "../api/researchTasks";

export function taskAccessDenied(failure: unknown): boolean {
  const status = (failure as { response?: { status?: number } })?.response?.status;
  return status === 401 || status === 403 || status === 404 || status === 410;
}

// Poll cadence. Only a task the server is still working on needs the fast
// poll; everything else is read at the slowest rate that keeps the view honest.
const ACTIVE_POLL_MS = 2000;
// Completed, but the server has not yet decided whether to release the text.
const AWAITING_RELEASE_POLL_MS = 5000;
// A draft only changes through a command, and commands refresh this hook.
const DRAFT_POLL_MS = 15_000;
// Terminal tasks are still revalidated so that a report the server later
// withholds, or a record whose access is revoked, disappears from an open
// view, but not every 2 s.
const SETTLED_POLL_MS = 30_000;
const MAX_FAILURE_BACKOFF_MS = 60_000;

function pollDelay(task: ResearchTask): number {
  switch (task.status) {
    case "pending":
    case "queued":
    case "running":
    case "cancel_requested":
      return ACTIVE_POLL_MS;
    case "draft":
      return DRAFT_POLL_MS;
    case "completed":
      return task.text_release === "pending" ? AWAITING_RELEASE_POLL_MS : SETTLED_POLL_MS;
    default:
      return SETTLED_POLL_MS;
  }
}

interface Snapshot {
  scope: string;
  task: ResearchTask | null;
  result: TaskResult | null;
  events: TaskEvent[];
  error: string;
  unavailable: boolean;
  loading: boolean;
}

/** Both entry points read committed task state; chat/model drafts never enter this projection. */
export function useResearchTask(ownerId: string, taskId: string, planVersion: number | null, fallback: string) {
  const scope = `${ownerId}:${taskId}`;
  const [revision, setRevision] = useState(0);
  const [snapshot, setSnapshot] = useState<Snapshot>({ scope: "", task: null, result: null, events: [], error: "", unavailable: false, loading: true });
  const refresh = useCallback(() => setRevision((value) => value + 1), []);
  const replaceTask = useCallback((task: ResearchTask) => {
    setSnapshot((previous) => previous.scope === scope ? { ...previous, task, result: null } : previous);
  }, [scope]);
  const invalidate = useCallback((failure: unknown) => {
    setSnapshot((previous) => previous.scope === scope ? { ...previous, result: null,
      ...(taskAccessDenied(failure) ? { task: null, events: [], unavailable: true } : {}), error: taskError(failure, fallback) } : previous);
  }, [scope, fallback]);

  useEffect(() => {
    let active = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let cursor = 0;
    let failures = 0;
    // A poll came due while the tab was hidden; it runs when the tab is shown.
    let dueWhileHidden = false;
    const history = new Map<number, TaskEvent>();
    const schedule = (delay: number) => {
      timer = setTimeout(() => {
        if (document.hidden) {
          dueWhileHidden = true;
          return;
        }
        void load();
      }, delay);
    };
    const load = async () => {
      let denied = false;
      let delay = ACTIVE_POLL_MS;
      try {
        const [task, initialEvents] = await Promise.all([getTask(taskId), getTaskEvents(taskId, cursor)]);
        if (!active) return;
        let page = initialEvents;
        while (active) {
          for (const event of page.items) history.set(event.seq, event);
          const oldCursor = cursor;
          cursor = Math.max(cursor, page.next_seq);
          if (page.items.length < 500) break;
          if (cursor <= oldCursor) throw new Error("Task event cursor did not advance");
          page = await getTaskEvents(taskId, cursor);
        }
        if (!active) return;
        const version = planVersion ?? task.current_plan_version;
        const historical = version !== task.current_plan_version;
        const resultAvailable = historical
          ? task.plans.some((plan) => plan.version === version)
          : task.text_release === "released" || (task.text_release === undefined && task.status === "completed");
        // Preserve an already verified report during a same-version refresh so
        // the reader's open report does not collapse on each poll. Changed
        // versions, explicit withholding and any failed read clear it.
        setSnapshot((previous) => ({ scope, task, events: [...history.values()].sort((a, b) => a.seq - b.seq),
          result: previous.scope === scope && previous.task?.version === task.version && previous.result?.plan_version === version
            && resultAvailable ? previous.result : null,
          error: "", unavailable: false, loading: false }));
        if (resultAvailable) {
          const result = await getTaskResult(taskId, version);
          if (active && result.task_id === taskId && result.plan_version === version) {
            setSnapshot((previous) => previous.scope === scope ? { ...previous, result } : previous);
          }
        }
        failures = 0;
        delay = pollDelay(task);
      } catch (failure) {
        if (!active) return;
        denied = taskAccessDenied(failure);
        // 2 s, 4 s, 8 s ... so an outage is not hammered every 2 s.
        failures += 1;
        delay = Math.min(ACTIVE_POLL_MS * 2 ** (failures - 1), MAX_FAILURE_BACKOFF_MS);
        setSnapshot((previous) => ({ scope, task: denied || previous.scope !== scope ? null : previous.task,
          events: denied || previous.scope !== scope ? [] : previous.events, result: null,
          error: taskError(failure, fallback), unavailable: denied, loading: false }));
      }
      if (active && !denied) schedule(delay);
    };
    const onVisibilityChange = () => {
      if (document.hidden || !dueWhileHidden || !active) return;
      dueWhileHidden = false;
      void load();
    };
    document.addEventListener("visibilitychange", onVisibilityChange);
    void load();
    return () => {
      active = false;
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVisibilityChange);
    };
  }, [ownerId, taskId, planVersion, scope, fallback, revision]);

  const current = snapshot.scope === scope ? snapshot : { task: null, result: null, events: [], error: "", unavailable: false, loading: true };
  return { ...current, result: current.result?.plan_version === (planVersion ?? current.task?.current_plan_version) ? current.result : null, refresh, replaceTask, invalidate };
}
