import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { listTasks, taskError } from "../../api/researchTasks";
import type { ResearchTask } from "../../api/researchTasks";
import { useI18n } from "../../i18n";
import TaskComposer from "../ResearchTasks/TaskComposer";
import TaskDetail from "../ResearchTasks/TaskDetail";
import "../ResearchTasks/ResearchTasks.css";
import "./ChatTaskContext.css";

function OwnedChatTasks({ ownerId, goal, chatSessionId, ensureSession }: {
  ownerId: string; goal: string; chatSessionId?: string | null; ensureSession?: (goal: string) => Promise<string>;
}) {
  const { t } = useI18n();
  const fallback = t("tasks.error");
  const [search, setSearch] = useSearchParams();
  const taskId = search.get("task")?.trim();
  const [composing, setComposing] = useState(false);
  const [linked, setLinked] = useState<{ session: string; tasks: ResearchTask[] } | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    if (!chatSessionId) return;
    let active = true;
    // Session links are server-owned associations, never inferred from text.
    void listTasks(0, { chat_session_id: chatSessionId }).then((response) => {
      if (active) { setLinked({ session: chatSessionId, tasks: response.items }); setError(""); }
    }).catch((failure) => { if (active) { setLinked(null); setError(taskError(failure, fallback)); } });
    return () => { active = false; };
  }, [chatSessionId, fallback]);
  const attached = linked && linked.session === chatSessionId ? linked.tasks : [];
  function select(id: string) { setSearch((previous) => { const next = new URLSearchParams(previous); next.set("task", id); return next; }); }
  return <>
    {error && <p className="chat-task-context" role="alert">{error}</p>}
    {attached.length > 0 && <div className="chat-task-create"><label>{t("tasks.channel.session_tasks")} <select value={taskId || ""} onChange={(event) => { if (event.target.value) select(event.target.value); }}><option value="">{t("tasks.channel.choose")}</option>{attached.map((task) => <option key={task.id} value={task.id}>{task.title}</option>)}</select></label></div>}
    {taskId && <section className="chat-task-context" aria-label={t("tasks.channel.heading")}><TaskDetail key={`${ownerId}:${taskId}`} ownerId={ownerId} taskId={taskId} compact /></section>}
    {goal && <aside className="chat-task-create">
      <button type="button" className="btn-secondary" onClick={() => setComposing((open) => !open)}>{t(composing ? "tasks.channel.close_composer" : "tasks.channel.create_here")}</button>
      <Link to={`/tasks?${new URLSearchParams({ goal: goal.slice(0, 4000) })}`}>{t("tasks.channel.create_page")} →</Link>
      <small>{t(goal.length > 4000 ? "tasks.channel.shortened" : "tasks.channel.review_goal")}</small>
    </aside>}
    {composing && <section className="chat-task-context"><TaskComposer initialGoal={goal} chatSessionId={chatSessionId} ensureSession={ensureSession} onCreated={(task) => { select(task.id); setComposing(false); }} /></section>}
  </>;
}

export function ChatTaskContext({ ownerId, authLoading, latestUserMessage, chatSessionId, ensureSession, conversationKey = "" }: {
  ownerId: string | null; authLoading: boolean; latestUserMessage: string; chatSessionId?: string | null; ensureSession?: (goal: string) => Promise<string>; conversationKey?: string;
}) {
  const [search] = useSearchParams();
  const { t } = useI18n();
  if (authLoading) return search.get("task") ? <p className="chat-task-context" role="status">{t("tasks.loading")}</p> : null;
  if (!ownerId) return search.get("task") ? <p className="chat-task-context">{t("tasks.channel.sign_in")}</p> : null;
  return <OwnedChatTasks key={`${ownerId}:${conversationKey}`} ownerId={ownerId} goal={latestUserMessage.trim()} chatSessionId={chatSessionId} ensureSession={ensureSession} />;
}
