import { useEffect, useRef, useState } from "react";
import { getRuntimeConfig } from "../../api/client";
import { createTask, taskError } from "../../api/researchTasks";
import type { ResearchTask, TaskInputs, TaskWorkflow } from "../../api/researchTasks";
import { useI18n } from "../../i18n";
import TaskInputsForm from "./TaskInputsForm";
import Union3SourcePicker from "./Union3SourcePicker";
import { initialTaskInputs } from "./taskFormInputs";

export default function TaskComposer({ initialGoal = "", chatSessionId, ensureSession, onCreated }: {
  initialGoal?: string; chatSessionId?: string | null; ensureSession?: (goal: string) => Promise<string>; onCreated: (task: ResearchTask) => void;
}) {
  const { t } = useI18n();
  const [title, setTitle] = useState("");
  const [goal, setGoal] = useState(initialGoal.slice(0, 4000));
  const [workflow, setWorkflow] = useState<TaskWorkflow>("desi_dr2_bao_lcdm");
  const [inputs, setInputs] = useState<TaskInputs>(initialTaskInputs("desi_dr2_bao_lcdm"));
  const [workspaceId, setWorkspaceId] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const request = useRef<{ signature: string; key: string; sessionId?: string | null } | null>(null);
  const active = useRef(false);
  useEffect(() => { active.current = true; return () => { active.current = false; }; }, []);
  // Public server flags. Only Union3 execution has one; the other workflows
  // are always offered. An unreadable configuration is not treated as "on".
  const [union3, setUnion3] = useState<"checking" | "enabled" | "disabled" | "unconfirmed">("checking");
  useEffect(() => {
    let current = true;
    getRuntimeConfig()
      .then((config) => { if (current) setUnion3(config.research_tasks_union3_enabled === true ? "enabled" : "disabled"); })
      .catch(() => { if (current) setUnion3("unconfirmed"); });
    return () => { current = false; };
  }, []);
  const union3Blocked = union3 === "disabled" || union3 === "unconfirmed";
  const workflowBlocked = workflow === "union3_registered" && union3Blocked;
  const valid = !workflowBlocked && !!title.trim() && !!goal.trim() && (!("source_document_id" in inputs) || !!(workspaceId && inputs.source_document_id && inputs.candidate_id && inputs.workflow_key)) && (workflow !== "newton_sfr_replay" || ("study" in inputs && inputs.study === "sdss_newton_sfr_20261004"));
  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (busy || !valid) return;
    setBusy(true); setError("");
    const payload = { title: title.trim(), goal: goal.trim(), workflow, inputs, ...(workspaceId ? { workspace_id: workspaceId } : {}) };
    const signature = JSON.stringify(payload);
    if (request.current?.signature !== signature) request.current = { signature, key: crypto.randomUUID(), sessionId: ensureSession ? undefined : chatSessionId };
    const pending = request.current;
    try {
      if (ensureSession && !pending.sessionId) pending.sessionId = await ensureSession(goal.trim());
      if (!active.current) return;
      const created = await createTask({ ...payload, ...(pending.sessionId ? { chat_session_id: pending.sessionId } : {}), idempotency_key: pending.key });
      if (active.current) { request.current = null; onCreated(created); }
    } catch (failure) { if (active.current) setError(taskError(failure, t("tasks.error"))); }
    finally { if (active.current) setBusy(false); }
  }
  const method = workflow === "newton_sfr_replay" ? "tasks.newton.title" : workflow === "union3_registered" ? "tasks.channel.union3" : workflow === "h0_anchor_comparison" ? "tasks.method" : "tasks.bao_method";
  return <form className="task-create" onSubmit={(event) => { void submit(event); }}>
    <span className="tasks-section-number">01 / {t("tasks.define")}</span><h2>{t("tasks.new")}</h2>
    <p className="task-scope">{t("tasks.channel.planner_origin")}</p>
    {error && <p className="tasks-error" role="alert">{error}</p>}
    <label><span>{t("tasks.name")}</span><input required maxLength={180} value={title} disabled={busy} onChange={(event) => setTitle(event.target.value)} placeholder={t("tasks.name_placeholder")} /></label>
    <label><span>{t("tasks.goal")}</span><textarea required maxLength={4000} rows={3} value={goal} disabled={busy} onChange={(event) => setGoal(event.target.value)} placeholder={t("tasks.goal_placeholder")} /></label>
    <label><span>{t("tasks.workflow")}</span><select disabled={busy} value={workflow} onChange={(event) => { const next = event.target.value as TaskWorkflow; setWorkflow(next); setInputs(initialTaskInputs(next)); setWorkspaceId(""); }}><option value="desi_dr2_bao_lcdm">{t("tasks.bao_method")}</option><option value="h0_anchor_comparison">{t("tasks.method")}</option><option value="union3_registered" disabled={union3Blocked}>{t("tasks.channel.union3")}{union3Blocked ? ` — ${t(union3 === "disabled" ? "tasks.workflow_not_enabled" : "tasks.workflow_unconfirmed")}` : ""}</option><option value="newton_sfr_replay">{t("tasks.newton.title")}</option></select></label>
    {workflowBlocked && <p className="tasks-error" role="alert">{t("tasks.workflow_unavailable")}</p>}
    <div className="task-method"><strong>{t(method)}</strong><p>{t(workflow === "newton_sfr_replay" ? "tasks.newton.body" : workflow === "union3_registered" ? "tasks.channel.union3_body" : workflow === "h0_anchor_comparison" ? "tasks.method_body" : "tasks.bao_body")}</p></div>
    <fieldset disabled={busy}>{"source_document_id" in inputs ? <Union3SourcePicker workspaceId={workspaceId} setWorkspaceId={setWorkspaceId} value={inputs} onChange={setInputs} /> : <TaskInputsForm value={inputs} onChange={setInputs} disabled={busy} />}</fieldset>
    <p className="task-scope">{t(workflow === "newton_sfr_replay" ? "tasks.newton.scope" : workflow === "union3_registered" ? "tasks.channel.union3_scope" : workflow === "h0_anchor_comparison" ? "tasks.scope" : "tasks.bao_scope")}</p>
    <button className="btn-primary" type="submit" disabled={busy || !valid}>{t(busy ? "tasks.saving" : "tasks.create")}</button>
  </form>;
}
