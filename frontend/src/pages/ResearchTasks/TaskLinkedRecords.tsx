import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import type { ResearchTask, TaskLinkedRecord } from "../../api/researchTasks";
import { taskError } from "../../api/researchTasks";
import { useI18n } from "../../i18n";

export default function TaskLinkedRecords({ task }: { task: ResearchTask }) {
  const { t } = useI18n();
  const [record, setRecord] = useState<{ id: string; data: Record<string, unknown>; withheld: boolean } | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const active = useRef(false);
  useEffect(() => { active.current = true; return () => { active.current = false; }; }, []);
  async function inspect(item: TaskLinkedRecord) {
    if (busy || (item.kind !== "job" && item.kind !== "audit")) return;
    setBusy(true); setRecord(null); setError("");
    try {
      const { default: api, getClaimAudit } = await import("../../api/client");
      const original = item.kind === "audit" ? await getClaimAudit(item.id) : (await api.get(`/api/jobs/${encodeURIComponent(item.id)}`)).data;
      if (!active.current) return;
      // This metadata view cannot bypass the task result-release contract.
      // The original scientific body is displayed only by TaskResultView.
      const fields = item.kind === "audit"
        ? ["audit_id", "lifecycle_status", "scientific_verdict", "mode", "source_document_id", "candidate_id", "workflow_key", "child_job_ids", "created_at", "updated_at"]
        : ["job_id", "tool_name", "inputs_hash", "status", "progress", "background_backend", "session_id", "created_at", "started_at", "completed_at"];
      // A job governed by an unreleased task comes back without its payload
      // and with the release state instead: that is not an empty result.
      const withheld = item.kind === "job" && (typeof original.result_withheld_reason === "string"
        || (typeof original.result_release === "string" && original.result_release !== "released"));
      setRecord({ id: item.id, data: Object.fromEntries(fields.filter((key) => original[key] !== undefined).map((key) => [key, original[key]])), withheld });
    } catch (failure) {
      if (!active.current) return;
      // The job API answers 409 while the governing task has not released the result.
      if (item.kind === "job" && (failure as { response?: { status?: number } })?.response?.status === 409) setRecord({ id: item.id, data: {}, withheld: true });
      else setError(taskError(failure, t("tasks.error")));
    }
    finally { if (active.current) setBusy(false); }
  }
  async function download(item: TaskLinkedRecord) {
    if (busy || task.text_release !== "released") return;
    setBusy(true); setError("");
    try {
      const { downloadEvidencePack } = await import("../../api/client");
      const blob = await downloadEvidencePack(item.id);
      if (!active.current) return;
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a"); anchor.href = url; anchor.download = `evidence-pack-${item.id}.zip`; anchor.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (failure) { if (active.current) setError(taskError(failure, t("tasks.error"))); }
    finally { if (active.current) setBusy(false); }
  }
  if (!task.workspace_id && !task.linked_records?.length) return null;
  return <div className="task-section task-linked-records"><h3>{t("tasks.channel.linked")}</h3>
    {task.workspace_id && <Link to={`/research/workspaces/${encodeURIComponent(task.workspace_id)}`}>{t("tasks.channel.workspace")} →</Link>}
    <ul>{task.linked_records?.map((item) => <li key={`${item.kind}:${item.id}`}><span>{t(`tasks.channel.${item.kind}`)} · {item.status} · </span><code>{item.id}</code>{["job", "audit"].includes(item.kind) && <> <button type="button" className="btn-secondary" disabled={busy} onClick={() => { void inspect(item); }}>{t("tasks.channel.inspect")}</button></>}{item.kind === "evidence_pack" && task.text_release === "released" && <> <button type="button" className="btn-secondary" disabled={busy} onClick={() => { void download(item); }}>{t("tasks.download")}</button></>}</li>)}</ul>
    {error && <p role="alert">{error}</p>}
    {record && task.linked_records?.some((item) => item.id === record.id) && <>
      {record.withheld && <p className="task-scope" role="status">{t("tasks.channel.job_result_withheld")}</p>}
      {Object.keys(record.data).length > 0 && <pre>{JSON.stringify(record.data, null, 2)}</pre>}
    </>}
  </div>;
}
