import { useEffect, useRef, useState } from "react";
import { createTask, taskError } from "../../api/researchTasks";
import type { ResearchTask, TaskInputs, TaskWorkflow } from "../../api/researchTasks";
import { useI18n } from "../../i18n";
import TaskInputsForm from "./TaskInputsForm";
import Union3SourcePicker from "./Union3SourcePicker";
import { initialTaskInputs, taskInputsReady } from "./taskFormInputs";

const WORKFLOW_COPY: Record<TaskWorkflow, { method: string; body: string; scope: string }> = {
  desi_dr2_bao_lcdm: { method: "tasks.bao_method", body: "tasks.bao_body", scope: "tasks.bao_scope" },
  h0_anchor_comparison: { method: "tasks.method", body: "tasks.method_body", scope: "tasks.scope" },
  union3_registered: { method: "tasks.channel.union3", body: "tasks.channel.union3_body", scope: "tasks.channel.union3_scope" },
  galaxy_absmag_sfr: { method: "tasks.galaxy_method", body: "tasks.galaxy_body", scope: "tasks.galaxy_scope" },
  newton_sfr_replay: { method: "tasks.newton.title", body: "tasks.newton.body", scope: "tasks.newton.scope" },
};
const WORKFLOW_ORDER: TaskWorkflow[] = ["desi_dr2_bao_lcdm", "h0_anchor_comparison", "union3_registered", "galaxy_absmag_sfr", "newton_sfr_replay"];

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
  const valid = !!title.trim() && !!goal.trim() && taskInputsReady(inputs, workspaceId);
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
  const copy = WORKFLOW_COPY[workflow];
  return <form className="task-create" onSubmit={(event) => { void submit(event); }}>
    <span className="tasks-section-number">01 / {t("tasks.define")}</span><h2>{t("tasks.new")}</h2>
    <p className="task-scope">{t("tasks.channel.planner_origin")}</p>
    {error && <p className="tasks-error" role="alert">{error}</p>}
    <label><span>{t("tasks.name")}</span><input required maxLength={180} value={title} disabled={busy} onChange={(event) => setTitle(event.target.value)} placeholder={t("tasks.name_placeholder")} /></label>
    <label><span>{t("tasks.goal")}</span><textarea required maxLength={4000} rows={3} value={goal} disabled={busy} onChange={(event) => setGoal(event.target.value)} placeholder={t("tasks.goal_placeholder")} /></label>
    <label><span>{t("tasks.workflow")}</span><select disabled={busy} value={workflow} onChange={(event) => { const next = event.target.value as TaskWorkflow; setWorkflow(next); setInputs(initialTaskInputs(next)); setWorkspaceId(""); }}>{WORKFLOW_ORDER.map((key) => <option key={key} value={key}>{t(WORKFLOW_COPY[key].method)}</option>)}</select></label>
    <div className="task-method"><strong>{t(copy.method)}</strong><p>{t(copy.body)}</p></div>
    <fieldset disabled={busy}>{"source_document_id" in inputs ? <Union3SourcePicker workspaceId={workspaceId} setWorkspaceId={setWorkspaceId} value={inputs} onChange={setInputs} /> : <TaskInputsForm value={inputs} onChange={setInputs} disabled={busy} />}</fieldset>
    <p className="task-scope">{t(copy.scope)}</p>
    <button className="btn-primary" type="submit" disabled={busy || !valid}>{t(busy ? "tasks.saving" : "tasks.create")}</button>
  </form>;
}
