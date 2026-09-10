import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { getRuntimeConfig } from "../../api/client";
import { createTask, getTask, getTaskEvents, getTaskResult, listTasks, taskCommand, taskError, updateTaskPlan } from "../../api/researchTasks";
import type { ResearchTask, TaskEvent, TaskInputs, TaskResult, TaskWorkflow } from "../../api/researchTasks";
import { useAuth } from "../../context/AuthContext";
import { useI18n } from "../../i18n";
import TaskResultView from "./TaskResultView";
import "./ResearchTasks.css";

const INITIAL_INPUTS: TaskInputs = { baseline_cosmology: "planck18", target_cosmology: "riess22_shoes" };
const BAO_INPUTS: TaskInputs = { dataset: "desi_dr2_bao", model: "lcdm", random_seed: 20260503, n_samples: 4000 };
const RUNNING = new Set(["queued", "running", "cancel_requested"]);

function dateLabel(value: string): string {
  const date = new Date(value);
  return Number.isNaN(date.valueOf()) ? value : date.toLocaleString();
}

function privateResourceUnavailable(failure: unknown): boolean {
  const status = (failure as { response?: { status?: number } })?.response?.status;
  return status === 401 || status === 403 || status === 404;
}

function InputsForm({ value, onChange, disabled }: { value: TaskInputs; onChange: (value: TaskInputs) => void; disabled?: boolean }) {
  const { t } = useI18n();
  if ("dataset" in value) return <div className="task-input-pair"><label><span>{t("tasks.dataset")}</span><input value="DESI DR2 BAO · ΛCDM" readOnly /></label><label><span>{t("tasks.seed")}</span><input type="number" min={0} max={2147483647} required step={1} disabled={disabled} value={value.random_seed} onChange={(event) => onChange({ ...value, random_seed: event.target.valueAsNumber })} /></label></div>;
  return <div className="task-input-pair">
    {(["baseline_cosmology", "target_cosmology"] as const).map((key) => <label key={key}>
      <span>{t(key === "baseline_cosmology" ? "tasks.baseline" : "tasks.comparison")}</span>
      <select value={value[key]} disabled={disabled} onChange={(event) => onChange({ ...value, [key]: event.target.value })}>
        <option value="planck18">Planck 2018 · CMB</option>
        <option value="planck18_bao">Planck 2018 + BAO</option>
        <option value="freedman21_trgb">Freedman 2021 · TRGB</option>
        <option value="riess22_shoes">Riess 2022 · SH0ES</option>
      </select>
    </label>)}
  </div>;
}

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
  const [workflow, setWorkflow] = useState<TaskWorkflow>("desi_dr2_bao_lcdm");
  const [viewVersion, setViewVersion] = useState<number | null>(null);
  const [items, setItems] = useState<ResearchTask[]>([]);
  const [task, setTask] = useState<ResearchTask | null>(null);
  const [events, setEvents] = useState<TaskEvent[]>([]);
  const [result, setResult] = useState<TaskResult | null>(null);
  const [error, setError] = useState("");
  const [listError, setListError] = useState("");
  const [detailError, setDetailError] = useState("");
  const [busy, setBusy] = useState(false);
  const [title, setTitle] = useState("");
  const [goal, setGoal] = useState(search.get("goal") || "");
  const [inputs, setInputs] = useState(BAO_INPUTS);
  const [editingPlan, setEditingPlan] = useState(false);
  const [planInputs, setPlanInputs] = useState(INITIAL_INPUTS);
  const [refresh, setRefresh] = useState(0);
  const [routeTaskId, setRouteTaskId] = useState(taskId);
  const createRequest = useRef<{ signature: string; key: string } | null>(null);
  const mutationScope = useRef({ active: false });

  // Route changes reset task-local controls before painting, while the owner's
  // sidebar keeps its current page. This also handles browser back/forward.
  if (routeTaskId !== taskId) {
    setRouteTaskId(taskId);
    setTask(null); setResult(null); setEvents([]); setError(""); setDetailError("");
    setEditingPlan(false); setViewVersion(null); setBusy(false);
  }

  useEffect(() => {
    const scope = { active: true };
    mutationScope.current = scope;
    return () => { scope.active = false; };
  }, [ownerId, taskId]);

  useEffect(() => {
    let active = true;
    getRuntimeConfig().then((config) => {
      if (active) setFeature(config.research_tasks_enabled ? "enabled" : "disabled");
    }).catch(() => { if (active) setFeature("error"); });
    return () => { active = false; };
  }, []);

  useEffect(() => {
    if (feature !== "enabled") return;
    let active = true;
    const load = async () => {
      try {
        const response = await listTasks(offset);
        if (active) { setItems(response.items); setTotal(response.total); setListError(""); }
      } catch (failure) {
        if (active) {
          setListError(taskError(failure, t("tasks.error")));
          if (privateResourceUnavailable(failure)) { setItems([]); setTotal(0); }
        }
      }
    };
    void load();
    const interval = window.setInterval(() => { void load(); }, 6000);
    return () => { active = false; window.clearInterval(interval); };
  }, [feature, ownerId, offset, refresh, t]);

  useEffect(() => {
    if (!taskId || feature !== "enabled") return;
    let active = true;
    let inFlight = false;
    let resultKey = "";
    let eventCursor = 0;
    let eventHistory: TaskEvent[] = [];
    const load = async () => {
      if (inFlight) return;
      inFlight = true;
      try {
        const [current, firstHistory] = await Promise.all([getTask(taskId), getTaskEvents(taskId, eventCursor)]);
        let history = firstHistory;
        while (active) {
          eventHistory = [...eventHistory, ...history.items];
          eventCursor = history.next_seq;
          if (history.items.length < 500) break;
          history = await getTaskEvents(taskId, eventCursor);
        }
        if (!active) return;
        setTask(current);
        setDetailError("");
        setEvents(eventHistory);
        const version = viewVersion ?? current.current_plan_version;
        const completed = version === current.current_plan_version ? current.status === "completed"
          : current.steps.filter((step) => step.plan_version === version).every((step) => step.status === "completed");
        const key = `${taskId}:${version}`;
        if (completed && resultKey !== key) {
          const output = await getTaskResult(taskId, version);
          if (active) { setResult(output); resultKey = key; }
        } else if (!completed && active) { setResult(null); resultKey = ""; }
      } catch (failure) {
        if (active) {
          setDetailError(taskError(failure, t("tasks.error")));
          // A failed authoritative read cannot leave a previously verified
          // report downloadable. Reset the key so recovery revalidates it.
          setResult(null); resultKey = "";
          if (privateResourceUnavailable(failure)) {
            setTask(null); setEvents([]); setEditingPlan(false);
            eventHistory = []; eventCursor = 0;
          }
        }
      }
      finally { inFlight = false; }
    };
    void load();
    const interval = window.setInterval(() => { void load(); }, 2000);
    return () => { active = false; window.clearInterval(interval); };
  }, [taskId, ownerId, feature, refresh, viewVersion, t]);

  const selectTask = useCallback((id?: string) => {
    navigate(id ? `/tasks/${id}` : "/tasks");
  }, [navigate]);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (busy || !title.trim() || !goal.trim()) return;
    const scope = mutationScope.current;
    setBusy(true); setError("");
    const payload = { title: title.trim(), goal: goal.trim(), workflow, inputs };
    const signature = JSON.stringify(payload);
    if (createRequest.current?.signature !== signature) createRequest.current = { signature, key: crypto.randomUUID() };
    try {
      const created = await createTask({ ...payload, idempotency_key: createRequest.current.key });
      if (!scope.active) return;
      createRequest.current = null;
      setTitle(""); setGoal(""); setRefresh((n) => n + 1);
      selectTask(created.id);
    } catch (failure) { if (scope.active) setError(taskError(failure, t("tasks.error"))); }
    finally { if (scope.active) setBusy(false); }
  }

  async function command(action: "start" | "cancel" | "retry") {
    if (!task || busy) return;
    const scope = mutationScope.current;
    setBusy(true); setError("");
    try {
      const updated = await taskCommand(task.id, action, task.version);
      if (scope.active) setTask(updated);
    } catch (failure) {
      if (scope.active) {
        setError(taskError(failure, t("tasks.error")));
        if (privateResourceUnavailable(failure)) { setTask(null); setResult(null); setEvents([]); setEditingPlan(false); }
      }
    } finally { if (scope.active) { setBusy(false); setRefresh((n) => n + 1); } }
  }

  async function savePlan(event: React.FormEvent) {
    event.preventDefault();
    if (!task || busy) return;
    const scope = mutationScope.current;
    setBusy(true); setError("");
    try {
      const updated = await updateTaskPlan(task.id, task.version, planInputs);
      if (!scope.active) return;
      setTask(updated);
      setEditingPlan(false); setResult(null);
    } catch (failure) {
      if (scope.active) {
        setError(taskError(failure, t("tasks.error")));
        if (privateResourceUnavailable(failure)) { setTask(null); setResult(null); setEvents([]); setEditingPlan(false); }
      }
    } finally { if (scope.active) { setBusy(false); setRefresh((n) => n + 1); } }
  }

  if (feature === "loading") return <div className="task-state" role="status">{t("tasks.loading")}</div>;
  if (feature !== "enabled") return <div className="task-state"><h1>{t("tasks.title")}</h1><p role="status">{t(feature === "error" ? "tasks.unreachable" : "tasks.disabled")}</p><Link to="/chat">{t("nav.ai_assistant")}</Link></div>;

  const shownError = error || detailError || listError;
  const selected = task?.id === taskId ? task : null;
  const currentPlan = selected?.plans.find((plan) => plan.version === selected.current_plan_version);
  const displayedVersion = viewVersion ?? selected?.current_plan_version;
  const eventLabel = (kind: string) => { const key = `tasks.event.${kind.replace(/^task\./, "")}`; return t(key) === key ? kind.replaceAll("_", " ") : t(key); };

  return <div className="research-tasks-page">
    <header className="tasks-heading"><div><p className="tasks-eyebrow">STANDARD ASTRO / 2.0</p><h1>{t("tasks.title")}</h1><p>{t("tasks.subtitle")}</p></div><button type="button" className="btn-primary" onClick={() => selectTask()}>{t("tasks.new")}</button></header>
    {shownError && <div className="tasks-error" role="alert">{shownError}<button type="button" onClick={() => { setError(""); setListError(""); setDetailError(""); setRefresh((n) => n + 1); }}>{t("tasks.refresh")}</button></div>}
    <div className="tasks-layout">
      <aside className="tasks-sidebar" aria-label={t("tasks.list")}>
        <div className="tasks-sidebar-heading"><h2>{t("tasks.list")}</h2><span>{total}</span></div>
        {!items.length && <p className="tasks-muted">{t("tasks.empty")}</p>}
        <div className="tasks-list">{items.map((item) => <button key={item.id} type="button" aria-current={item.id === taskId ? "page" : undefined} className={item.id === taskId ? "selected" : ""} onClick={() => selectTask(item.id)}><span className={`task-dot ${item.status}`} /><span><strong>{item.title}</strong><small>{t(`tasks.status.${item.status}`)}</small></span><span aria-hidden="true">↗</span></button>)}</div>
        {total > 50 && <div className="task-pagination"><button type="button" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - 50))}>{t("tasks.previous")}</button><span>{Math.floor(offset / 50) + 1} / {Math.ceil(total / 50)}</span><button type="button" disabled={offset + 50 >= total} onClick={() => setOffset(offset + 50)}>{t("tasks.next")}</button></div>}
        <div className="tasks-sidebar-note"><strong>{t("tasks.saved")}</strong><p>{t("tasks.saved_body")}</p></div>
      </aside>
      <section className="task-workspace" aria-label={t("tasks.detail")}>
        {!taskId ? <form className="task-create" onSubmit={(event) => { void submit(event); }}>
          <span className="tasks-section-number">01 / {t("tasks.define")}</span><h2>{t("tasks.new")}</h2>
          <label><span>{t("tasks.name")}</span><input required maxLength={180} value={title} onChange={(event) => setTitle(event.target.value)} placeholder={t("tasks.name_placeholder")} /></label>
          <label><span>{t("tasks.goal")}</span><textarea required maxLength={4000} rows={3} value={goal} onChange={(event) => setGoal(event.target.value)} placeholder={t("tasks.goal_placeholder")} /></label>
          <label><span>{t("tasks.workflow")}</span><select value={workflow} onChange={(event) => { const next = event.target.value as TaskWorkflow; setWorkflow(next); setInputs(next === "h0_anchor_comparison" ? INITIAL_INPUTS : BAO_INPUTS); }}><option value="desi_dr2_bao_lcdm">{t("tasks.bao_method")}</option><option value="h0_anchor_comparison">{t("tasks.method")}</option></select></label>
          <div className="task-method"><strong>{t(workflow === "h0_anchor_comparison" ? "tasks.method" : "tasks.bao_method")}</strong><p>{t(workflow === "h0_anchor_comparison" ? "tasks.method_body" : "tasks.bao_body")}</p></div>
          <InputsForm value={inputs} onChange={setInputs} />
          <p className="task-scope">{t(workflow === "h0_anchor_comparison" ? "tasks.scope" : "tasks.bao_scope")}</p>
          <button className="btn-primary" type="submit" disabled={busy || !title.trim() || !goal.trim()}>{t(busy ? "tasks.saving" : "tasks.create")}</button>
        </form> : !selected ? <p className="task-state" role="status">{t("tasks.loading")}</p> : <>
          <div className="task-title-row"><div><span className="tasks-section-number">{t("tasks.current_plan")} {selected.current_plan_version}</span><h2>{selected.title}</h2></div><span className={`task-status ${selected.status}`}>{t(`tasks.status.${selected.status}`)}</span></div>
          <p className="task-goal">{selected.goal}</p>
          {selected.error && <p className="tasks-error-text" role="alert">{selected.error}</p>}
          {["cancel_requested", "cancelled"].includes(selected.status) && <p className="task-scope" role="status">{t(selected.stop_confirmed ? "tasks.stop_confirmed" : "tasks.stop_unconfirmed")}</p>}
          <div className="task-facts"><div><span>{t("tasks.execution")}</span><strong>{t(`tasks.status.${selected.status}`)}</strong></div><div><span>{t("tasks.evidence")}</span><strong>{t(`tasks.science.${selected.scientific_status}`)}</strong></div><div><span>{t("tasks.updated")}</span><strong>{dateLabel(selected.updated_at)}</strong></div></div>
          <div className="task-actions">
            {selected.can_start && <button type="button" className="btn-primary" disabled={busy} onClick={() => { void command("start"); }}>{t("tasks.start")}</button>}
            {selected.can_cancel && <button type="button" className="btn-secondary" disabled={busy} onClick={() => { void command("cancel"); }}>{t("tasks.cancel")}</button>}
            {selected.can_retry && <button type="button" className="btn-primary" disabled={busy} onClick={() => { void command("retry"); }}>{t("tasks.retry")}</button>}
            {!RUNNING.has(selected.status) && <button type="button" className="btn-secondary" disabled={busy} onClick={() => { setPlanInputs(currentPlan?.inputs || INITIAL_INPUTS); setEditingPlan((open) => !open); }}>{t("tasks.revise")}</button>}
            <Link className="task-chat-link" to={`/chat?task=${encodeURIComponent(selected.id)}`}>{t("tasks.open_chat")} ↗</Link>
          </div>
          {editingPlan && <form className="task-plan-editor" onSubmit={(event) => { void savePlan(event); }}><h3>{t("tasks.revise")}</h3><p>{t("tasks.revise_body")}</p><InputsForm value={planInputs} onChange={setPlanInputs} disabled={busy} /><button className="btn-primary" disabled={busy}>{t("tasks.save_plan")}</button></form>}
          <div className="task-version-select"><label>{t("tasks.view_plan")} <select aria-label={t("tasks.view_plan")} value={displayedVersion} onChange={(event) => { setViewVersion(Number(event.target.value)); setResult(null); }}>{selected.plans.map((plan) => <option key={plan.version} value={plan.version}>{t("tasks.plan")} {plan.version}{plan.version === selected.current_plan_version ? ` · ${t("tasks.current")}` : ""}</option>)}</select></label></div>
          {displayedVersion !== selected.current_plan_version && <p className="task-scope">{t("tasks.historical_view")}</p>}
          <div className="task-section"><h3>{t("tasks.steps")} · {t("tasks.plan")} {displayedVersion}</h3><ol className="task-steps">{selected.steps.filter((step) => step.plan_version === displayedVersion).map((step, index) => <li key={step.id}><span className={`task-step-number ${step.status}`}>{index + 1}</span><div><strong>{t(`tasks.step.${step.tool_name}`)}</strong><p>{t(`tasks.status.${step.status}`)}</p>{Boolean(step.error) && <p className="tasks-error-text">{typeof step.error === "string" ? step.error : JSON.stringify(step.error)}</p>}</div></li>)}</ol></div>
          {result?.task_id === selected.id && result.plan_version === displayedVersion && <TaskResultView result={result} />}
          <details className="task-section"><summary>{t("tasks.plan_record")}</summary><pre className="task-plan-json">{JSON.stringify(selected.plans.find((plan) => plan.version === displayedVersion), null, 2)}</pre></details>
          <div className="task-section"><h3>{t("tasks.history")}</h3><p className="tasks-muted">{t("tasks.history_body")}</p><ol className="task-events">{events.map((event) => <li key={event.seq}><span>{event.seq.toString().padStart(2, "0")}</span><div><strong>{eventLabel(event.kind)}</strong><small>{dateLabel(event.created_at)}</small></div></li>)}</ol></div>
          {selected.executions.length > 0 && <details className="task-section"><summary>{t("tasks.executions")} ({selected.executions.length})</summary><div className="task-table-scroll"><table><thead><tr><th>{t("tasks.attempt")}</th><th>{t("tasks.execution")}</th><th>{t("tasks.updated")}</th></tr></thead><tbody>{selected.executions.map((run) => <tr key={run.id}><td>{run.attempt}</td><td>{run.disposition}</td><td>{dateLabel(run.completed_at || run.started_at)}</td></tr>)}</tbody></table></div></details>}
        </>}
      </section>
    </div>
  </div>;
}
