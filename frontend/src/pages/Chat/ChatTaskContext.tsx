import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import type { ResearchTask, TaskStatus } from "../../api/researchTasks";
import { useI18n } from "../../i18n";
import "./ChatTaskContext.css";

const COPY = {
  en: {
    heading: "Linked research task",
    loading: "Loading the task for this account…",
    signIn: "Sign in to view this research task.",
    unavailable: "This task is unavailable for this account. Access may have changed, or the task may have been removed.",
    error: "The task could not be refreshed. Retrying…",
    open: "Open research task",
    plan: "Current plan",
    history: "This is a historical task record. It does not verify numerical claims in this chat turn; those require fresh tool evidence.",
    create: "Create a research plan from your latest message",
    review: "Review the goal and workflow before saving or running the plan.",
    shortened: "The first 4,000 characters will be filled in; review the full goal before saving.",
    status: { draft: "Ready to run", pending: "Pending", queued: "Queued", running: "Running", completed: "Completed", failed: "Needs attention", cancel_requested: "Stopping", cancelled: "Cancelled" },
  },
  zh: {
    heading: "关联的研究任务",
    loading: "正在读取此账户的研究任务…",
    signIn: "登录后可查看此研究任务。",
    unavailable: "此账户无法访问该任务。访问权限可能已改变，或任务已被删除。",
    error: "暂时无法刷新任务，正在重试…",
    open: "打开研究任务",
    plan: "当前计划",
    history: "这是历史任务记录，不代表本轮聊天中的数值结论已经核验；本轮结论仍需新的工具证据。",
    create: "用最近一条消息创建研究计划",
    review: "保存或执行前，请检查研究目标和工作流。",
    shortened: "将填入前 4,000 个字符；保存前请检查完整研究目标。",
    status: { draft: "等待开始", pending: "等待执行", queued: "已排队", running: "运行中", completed: "已完成", failed: "需要处理", cancel_requested: "正在停止", cancelled: "已取消" },
  },
};

type Copy = typeof COPY.en | typeof COPY.zh;

function PlanSummary({ task, copy }: { task: ResearchTask; copy: Copy }) {
  const plan = task.plans.find((item) => item.version === task.current_plan_version);
  const values: Record<string, unknown> = plan?.inputs ? { ...plan.inputs } : {};
  const labels: Record<string, string> = {
    planck18: "Planck 2018",
    planck18_bao: "Planck 2018 + BAO",
    riess22_shoes: "SH0ES 2022",
    freedman21_trgb: "TRGB 2021",
    desi_dr2_bao: "DESI DR2 BAO",
    lcdm: "ΛCDM",
  };
  const summary = [values.baseline_cosmology, values.target_cosmology, values.dataset, values.model]
    .filter((value): value is string => typeof value === "string")
    .map((value) => labels[value] || value).join(" · ");
  return <p className="chat-task-plan">{copy.plan} v{task.current_plan_version}{summary && ` · ${summary}`}</p>;
}

function OwnedTask({ taskId, copy }: { taskId: string; copy: Copy }) {
  const [task, setTask] = useState<ResearchTask | null>(null);
  const [state, setState] = useState<"loading" | "ready" | "unavailable" | "error">("loading");

  useEffect(() => {
    let active = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const refresh = async () => {
      try {
        // Chat without a task does not load or call the task API. Ownership
        // is checked by the authenticated endpoint on every refresh.
        const { getTask } = await import("../../api/researchTasks");
        if (!active) return;
        const current = await getTask(taskId);
        if (!active) return;
        setTask(current);
        setState("ready");
      } catch (failure) {
        if (!active) return;
        setTask(null);
        const status = (failure as { response?: { status?: number } })?.response?.status;
        if (status === 401 || status === 403 || status === 404 || status === 410) {
          setState("unavailable");
          return;
        }
        setState("error");
      }
      if (active) timer = setTimeout(() => { void refresh(); }, 5000);
    };
    void refresh();
    return () => { active = false; clearTimeout(timer); };
  }, [taskId]);

  return <section className="chat-task-context" aria-label={copy.heading}>
    {state === "loading" && <p role="status">{copy.loading}</p>}
    {(state === "error" || state === "unavailable") && <p role="alert">{copy[state]}</p>}
    {task && <>
      <div className="chat-task-heading">
        <strong>{task.title}</strong>
        <span className="chat-task-status">{copy.status[task.status as TaskStatus] || task.status}</span>
      </div>
      <p className="chat-task-goal">{task.goal}</p>
      <PlanSummary task={task} copy={copy} />
      <p className="chat-task-boundary">{copy.history}</p>
      <Link to={`/tasks/${encodeURIComponent(task.id)}`}>{copy.open} →</Link>
    </>}
  </section>;
}

export function ChatTaskContext({ ownerId, authLoading, latestUserMessage }: {
  ownerId: string | null;
  authLoading: boolean;
  latestUserMessage: string;
}) {
  const [search] = useSearchParams();
  const { lang } = useI18n();
  const copy = lang === "zh" ? COPY.zh : COPY.en;
  const taskId = search.get("task")?.trim();
  const goal = latestUserMessage.trim();
  return <>
    {taskId && (authLoading ? <p className="chat-task-context" role="status">{copy.loading}</p>
      : ownerId ? <OwnedTask key={`${ownerId}:${taskId}`} taskId={taskId} copy={copy} />
        : <p className="chat-task-context">{copy.signIn}</p>)}
    {!authLoading && ownerId && goal && <aside className="chat-task-create">
      <Link to={`/tasks?${new URLSearchParams({ goal: goal.slice(0, 4000) })}`}>{copy.create} →</Link>
      <small>{goal.length > 4000 ? copy.shortened : copy.review}</small>
    </aside>}
  </>;
}
