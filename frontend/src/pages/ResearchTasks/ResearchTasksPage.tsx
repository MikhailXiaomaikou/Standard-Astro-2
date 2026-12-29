import { useEffect, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { getRuntimeConfig } from "../../api/client";
import { listTasks, taskError } from "../../api/researchTasks";
import type { ResearchTask } from "../../api/researchTasks";
import { useAuth } from "../../context/AuthContext";
import { useI18n } from "../../i18n";
import { taskAccessDenied } from "../../hooks/useResearchTask";
import TaskComposer from "./TaskComposer";
import TaskDetail from "./TaskDetail";
import "./ResearchTasks.css";

export default function ResearchTasksPage() {
  const { user, loading: authLoading } = useAuth();
  const { t } = useI18n();
  if (authLoading) return <div className="task-state" role="status">{t("tasks.loading")}</div>;
  if (!user) return <div className="task-state"><h1>{t("tasks.title")}</h1><p>{t("tasks.sign_in_body")}</p><Link className="btn-primary" to="/auth">{t("nav.sign_in")}</Link></div>;
  return <TaskWorkbench key={user.id} ownerId={user.id} />;
}

function TaskWorkbench({ ownerId }: { ownerId: string }) {
  const { t } = useI18n();
  const { taskId } = useParams();
  const [search] = useSearchParams();
  const navigate = useNavigate();
  const [feature, setFeature] = useState<"loading" | "enabled" | "disabled" | "error">("loading");
  const [total, setTotal] = useState(0);
  const [offset, setOffset] = useState(0);
  const [items, setItems] = useState<ResearchTask[]>([]);
  const [error, setError] = useState("");
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    let active = true;
    getRuntimeConfig().then((config) => { if (active) setFeature(config.research_tasks_enabled ? "enabled" : "disabled"); })
      .catch(() => { if (active) setFeature("error"); });
    return () => { active = false; };
  }, []);
  const workspaceFilter = search.get("workspace") || undefined;
  useEffect(() => {
    if (feature !== "enabled") return;
    let active = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const load = async () => {
      let denied = false;
      try {
        const response = workspaceFilter ? await listTasks(offset, { workspace_id: workspaceFilter }) : await listTasks(offset);
        if (active) { setItems(response.items); setTotal(response.total); setError(""); }
      } catch (failure) {
        denied = taskAccessDenied(failure);
        if (active) { setError(taskError(failure, t("tasks.error"))); if (denied) { setItems([]); setTotal(0); } }
      }
      if (active && !denied) timer = setTimeout(() => { void load(); }, 6000);
    };
    void load();
    return () => { active = false; clearTimeout(timer); };
  }, [feature, ownerId, offset, revision, workspaceFilter, t]);
  if (feature === "loading") return <div className="task-state" role="status">{t("tasks.loading")}</div>;
  if (feature !== "enabled") return <div className="task-state"><h1>{t("tasks.title")}</h1><p role="status">{t(feature === "error" ? "tasks.unreachable" : "tasks.disabled")}</p><Link to="/chat">{t("nav.ai_assistant")}</Link></div>;
  return <div className="research-tasks-page">
    <header className="tasks-heading"><div><p className="tasks-eyebrow">STANDARD ASTRO / 2.1</p><h1>{t("tasks.title")}</h1><p>{t("tasks.subtitle")}</p></div>
      <div className="tasks-actions">
        <Link className="btn-secondary" to="/galaxy">{t("nav.galaxy")}</Link>
        <button type="button" className="btn-primary" onClick={() => navigate("/tasks")}>{t("tasks.new")}</button>
      </div>
    </header>
    {error && <div className="tasks-error" role="alert">{error}<button type="button" onClick={() => setRevision((value) => value + 1)}>{t("tasks.refresh")}</button></div>}
    <div className="tasks-layout"><aside className="tasks-sidebar" aria-label={t("tasks.list")}>
      <div className="tasks-sidebar-heading"><h2>{t("tasks.list")}</h2><span>{total}</span></div>
      {!items.length && <p className="tasks-muted">{t("tasks.empty")}</p>}
      <div className="tasks-list">{items.map((item) => <button key={item.id} type="button" aria-current={item.id === taskId ? "page" : undefined} className={item.id === taskId ? "selected" : ""} onClick={() => navigate(`/tasks/${encodeURIComponent(item.id)}`)}><span className={`task-dot ${item.status}`} /><span><strong>{item.title}</strong><small>{t(`tasks.status.${item.status}`)}</small></span><span aria-hidden="true">↗</span></button>)}</div>
      {total > 50 && <div className="task-pagination"><button type="button" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - 50))}>{t("tasks.previous")}</button><span>{Math.floor(offset / 50) + 1} / {Math.ceil(total / 50)}</span><button type="button" disabled={offset + 50 >= total} onClick={() => setOffset(offset + 50)}>{t("tasks.next")}</button></div>}
      <div className="tasks-sidebar-note"><strong>{t("tasks.saved")}</strong><p>{t("tasks.saved_body")}</p></div>
    </aside><section className="task-workspace" aria-label={t("tasks.detail")}>
      {taskId ? <TaskDetail key={`${ownerId}:${taskId}`} ownerId={ownerId} taskId={taskId} /> : <TaskComposer initialGoal={search.get("goal") || ""} onCreated={(task) => { setRevision((value) => value + 1); navigate(`/tasks/${encodeURIComponent(task.id)}`); }} />}
    </section></div>
  </div>;
}
