import { useCallback, useEffect, useState } from "react";
import { getTask, getTaskEvents, getTaskResult, taskError } from "../api/researchTasks";
import type { ResearchTask, TaskEvent, TaskResult } from "../api/researchTasks";

export function taskAccessDenied(failure: unknown): boolean {
  const status = (failure as { response?: { status?: number } })?.response?.status;
  return status === 401 || status === 403 || status === 404 || status === 410;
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
    const history = new Map<number, TaskEvent>();
    const load = async () => {
      let denied = false;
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
      } catch (failure) {
        if (!active) return;
        denied = taskAccessDenied(failure);
        setSnapshot((previous) => ({ scope, task: denied || previous.scope !== scope ? null : previous.task,
          events: denied || previous.scope !== scope ? [] : previous.events, result: null,
          error: taskError(failure, fallback), unavailable: denied, loading: false }));
      }
      if (active && !denied) timer = setTimeout(() => { void load(); }, 2000);
    };
    void load();
    return () => { active = false; clearTimeout(timer); };
  }, [ownerId, taskId, planVersion, scope, fallback, revision]);

  const current = snapshot.scope === scope ? snapshot : { task: null, result: null, events: [], error: "", unavailable: false, loading: true };
  return { ...current, result: current.result?.plan_version === (planVersion ?? current.task?.current_plan_version) ? current.result : null, refresh, replaceTask, invalidate };
}
