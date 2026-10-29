import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { taskCommand, taskError, updateTaskPlan } from "../../api/researchTasks";
import type { TaskInputs } from "../../api/researchTasks";
import { useResearchTask } from "../../hooks/useResearchTask";
import { useI18n } from "../../i18n";
import TaskInputsForm from "./TaskInputsForm";
import { initialTaskInputs, taskInputsReady } from "./taskFormInputs";
import TaskResultView from "./TaskResultView";
import TaskLinkedRecords from "./TaskLinkedRecords";
import Union3SourcePicker from "./Union3SourcePicker";
import TaskBudgetView from "./TaskBudgetView";

const RUNNING = new Set(["pending", "queued", "running", "cancel_requested"]);
function dateLabel(value: string): string { const date = new Date(value); return Number.isNaN(date.valueOf()) ? value : date.toLocaleString(); }

export default function TaskDetail({ ownerId, taskId, compact = false }: { ownerId: string; taskId: string; compact?: boolean }) {
  const { t } = useI18n();
  const [viewVersion, setViewVersion] = useState<number | null>(null);
  const state = useResearchTask(ownerId, taskId, viewVersion, t("tasks.error"));
  const { task, result, events } = state;
  const [busy, setBusy] = useState(false);
  const [commandError, setCommandError] = useState("");
  const [editingPlan, setEditingPlan] = useState(false);
  const [planInputs, setPlanInputs] = useState<TaskInputs>(initialTaskInputs("h0_anchor_comparison"));
  const planReady = taskInputsReady(planInputs, task?.workspace_id ?? "");
  const alive = useRef(false);
  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);

  async function command(action: "start" | "cancel" | "retry") {
    if (!task || busy || task.mode === "record_only") return;
    setBusy(true); setCommandError("");
    try {
      const updated = await taskCommand(task.id, action, task.version);
      if (alive.current) state.replaceTask(updated);
    } catch (failure) { if (alive.current) { setCommandError(taskError(failure, t("tasks.error"))); state.invalidate(failure); } }
    finally { if (alive.current) { setBusy(false); state.refresh(); } }
  }
  async function savePlan(event: React.FormEvent) {
    event.preventDefault();
    if (!task || busy || !planReady || task.mode === "record_only" || task.workflow === "newton_sfr_replay") return;
    setBusy(true); setCommandError("");
    try {
      const updated = await updateTaskPlan(task.id, task.version, planInputs);
      if (alive.current) { state.replaceTask(updated); setViewVersion(null); setEditingPlan(false); }
    } catch (failure) { if (alive.current) { setCommandError(taskError(failure, t("tasks.error"))); state.invalidate(failure); } }
    finally { if (alive.current) { setBusy(false); state.refresh(); } }
  }

  const label = (prefix: string, value: string) => { const key = `${prefix}.${value}`; return t(key) === key ? value.replaceAll("_", " ") : t(key); };
  const selectedVersion = viewVersion ?? task?.current_plan_version;
  const currentPlan = task?.plans.find((plan) => plan.version === task.current_plan_version);
  return <div className={compact ? "task-detail task-detail-compact" : "task-detail"}>
    {(state.error || commandError) && <div className="tasks-error" role="alert">{state.unavailable ? t("tasks.channel.unavailable") : commandError || state.error}{!task && <button type="button" onClick={() => { setCommandError(""); state.refresh(); }}>{t("tasks.refresh")}</button>}</div>}
    {state.loading && <p className="task-state" role="status">{t("tasks.loading")}</p>}
    {task && <>
      <div className="task-title-row"><div><span className="tasks-section-number">{task.mode === "record_only" ? t("tasks.channel.record_only") : `${t("tasks.current_plan")} ${task.current_plan_version}`}</span><h2>{task.title}</h2></div><span className={`task-status ${task.status}`}>{label("tasks.status", task.status)}</span></div>
      <p className="task-goal">{task.goal}</p>
      {task.error && <p className="tasks-error-text" role="alert">{task.error}</p>}
      {task.pending_reason && <p className="task-scope" role="status">{label("tasks.channel.pending", task.pending_reason)}</p>}
      {["cancel_requested", "cancelled"].includes(task.status) && <p className="task-scope" role="status">{t(task.stop_confirmed ? "tasks.stop_confirmed" : "tasks.stop_unconfirmed")}</p>}
      <div className="task-facts"><div><span>{t("tasks.execution")}</span><strong>{label("tasks.status", task.status)}</strong></div><div><span>{t("tasks.evidence")}</span><strong>{label("tasks.science", task.scientific_summary?.status ?? task.scientific_status)}</strong></div><div><span>{t("tasks.updated")}</span><strong>{dateLabel(task.updated_at)}</strong></div></div>
      {task.scientific_summary && <div className="task-scientific-summary">
        {task.scientific_summary.scientific_verdict && <p>{t("tasks.channel.verdict")}: {label("tasks.science", task.scientific_summary.scientific_verdict.toLowerCase())}</p>}
        {task.scientific_summary.review_status && <p>{t("tasks.channel.review")}: {task.scientific_summary.review_status}</p>}
        <p>{task.workflow === "newton_sfr_replay" ? t("tasks.newton.formal_review_unperformed") : <>{t("tasks.channel.reproduction")}: {t(task.scientific_summary.reproduction_ready ? "tasks.channel.yes" : "tasks.channel.no")}</>} · {t("tasks.channel.publication")}: {t(task.scientific_summary.publication_ready ? "tasks.channel.yes" : "tasks.channel.no")}</p>
        {task.workflow === "newton_sfr_replay" && <p>{t("tasks.newton.formal_review_scope")}</p>}
        {task.scientific_summary.reasons.length > 0 && <ul>{task.scientific_summary.reasons.map((reason, index) => {
          const key = `tasks.reason.${reason}`;
          return <li key={`${index}:${reason}`}>{t(key) === key ? reason : t(key)}</li>;
        })}</ul>}
      </div>}
      <p className="task-scope">{t("tasks.channel.history")}</p>
      <div className="task-actions">
        <button type="button" className="btn-secondary" onClick={() => { setCommandError(""); state.refresh(); }}>{t("tasks.refresh")}</button>
        {task.mode !== "record_only" && <>
          {task.can_start && <button type="button" className="btn-primary" disabled={busy} onClick={() => { void command("start"); }}>{t("tasks.start")}</button>}
          {task.can_cancel && <button type="button" className="btn-secondary" disabled={busy} onClick={() => { void command("cancel"); }}>{t("tasks.cancel")}</button>}
          {task.can_retry && <button type="button" className="btn-primary" disabled={busy} onClick={() => { void command("retry"); }}>{t("tasks.retry")}</button>}
          {!RUNNING.has(task.status) && currentPlan && task.workflow !== "newton_sfr_replay" && <button type="button" className="btn-secondary" disabled={busy} onClick={() => { setPlanInputs(currentPlan.inputs); setEditingPlan((value) => !value); }}>{t("tasks.revise")}</button>}
        </>}
        <Link className="task-chat-link" to={compact ? `/tasks/${encodeURIComponent(task.id)}` : `/chat?${new URLSearchParams({ task: task.id, ...(task.chat_session_id ? { session: task.chat_session_id } : {}) })}`}>{t(compact ? "tasks.channel.open" : "tasks.open_chat")} ↗</Link>
      </div>
      <TaskLinkedRecords key={`${task.id}:${task.version}`} task={task} />
      {task.workflow === "newton_sfr_replay" && <p className="task-scope">{t("tasks.newton.fixed_plan")}</p>}
      {editingPlan && <form className="task-plan-editor" onSubmit={(event) => { void savePlan(event); }}><h3>{t("tasks.revise")}</h3><p>{t("tasks.revise_body")}</p><fieldset disabled={busy}>{"source_document_id" in planInputs && task.workspace_id ? <Union3SourcePicker workspaceId={task.workspace_id} workspaceLocked setWorkspaceId={() => {}} value={planInputs} onChange={setPlanInputs} /> : <TaskInputsForm value={planInputs} onChange={setPlanInputs} disabled={busy} />}</fieldset><button className="btn-primary" disabled={busy || !planReady}>{t("tasks.save_plan")}</button></form>}
      {task.plans.length > 0 && <div className="task-version-select"><label>{t("tasks.view_plan")} <select aria-label={t("tasks.view_plan")} value={selectedVersion} onChange={(event) => setViewVersion(Number(event.target.value))}>{task.plans.map((plan) => <option key={plan.version} value={plan.version}>{t("tasks.plan")} {plan.version}{plan.version === task.current_plan_version ? ` · ${t("tasks.current")}` : ""}</option>)}</select></label></div>}
      {selectedVersion !== task.current_plan_version && <p className="task-scope">{t("tasks.historical_view")}</p>}
      {task.steps.length > 0 && <div className="task-section"><h3>{t("tasks.steps")} · {t("tasks.plan")} {selectedVersion}</h3><ol className="task-steps">{task.steps.filter((step) => step.plan_version === selectedVersion).map((step, index) => <li key={step.id}><span className={`task-step-number ${step.status}`}>{index + 1}</span><div><strong>{label("tasks.step", step.tool_name)}</strong><p>{label("tasks.status", step.status)}</p>{Boolean(step.error) && <p className="tasks-error-text">{typeof step.error === "string" ? step.error : JSON.stringify(step.error)}</p>}</div></li>)}</ol></div>}
      {result?.task_id === task.id && result.plan_version === selectedVersion ? <TaskResultView result={result} /> : task.text_release && <p className="task-scope">{t(task.text_release === "withheld" ? "tasks.channel.withheld" : "tasks.channel.awaiting_result")}</p>}
      {task.plans.length > 0 && <details className="task-section"><summary>{t("tasks.plan_record")}</summary><pre className="task-plan-json">{JSON.stringify(task.plans.find((plan) => plan.version === selectedVersion), null, 2)}</pre></details>}
      <div className="task-section"><h3>{t("tasks.history")}</h3><p className="tasks-muted">{t("tasks.history_body")}</p><ol className="task-events">{events.map((event) => { const key = `tasks.event.${event.kind.replace(/^task\./, "")}`; return <li key={event.seq}><span>{event.seq.toString().padStart(2, "0")}</span><div><strong>{t(key) === key ? event.kind : t(key)}</strong><small>{dateLabel(event.created_at)}</small></div></li>; })}</ol></div>
      <TaskBudgetView budget={task.budget} />
      {task.executions.length > 0 && <details className="task-section"><summary>{t("tasks.executions")} ({task.executions.length})</summary><div className="task-table-scroll"><table><thead><tr><th>{t("tasks.attempt")}</th><th>{t("tasks.execution")}</th><th>{t("tasks.updated")}</th></tr></thead><tbody>{task.executions.map((run) => <tr key={run.id}><td>{run.attempt}</td><td>{run.disposition}</td><td>{dateLabel(run.completed_at || run.started_at)}</td></tr>)}</tbody></table></div></details>}
    </>}
  </div>;
}
