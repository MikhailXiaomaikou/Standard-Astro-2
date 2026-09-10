import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { taskError } from "../../api/researchTasks";
import type { Union3Inputs } from "../../api/researchTasks";
import type { RegisteredWorkflowSummary, ResearchWorkspaceSummary, SourceDocumentSummary } from "../../api/client";
import { useI18n } from "../../i18n";

export default function Union3SourcePicker({ workspaceId, setWorkspaceId, value, onChange, workspaceLocked = false }: {
  workspaceId: string; setWorkspaceId: (id: string) => void; value: Union3Inputs; onChange: (value: Union3Inputs) => void; workspaceLocked?: boolean;
}) {
  const { t } = useI18n();
  const [workspaces, setWorkspaces] = useState<ResearchWorkspaceSummary[]>([]);
  const [sourceState, setSourceState] = useState<{ workspace: string; sources: SourceDocumentSummary[] }>({ workspace: "", sources: [] });
  const [workflows, setWorkflows] = useState<RegisteredWorkflowSummary[]>([]);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    void import("../../api/client").then(async ({ listResearchWorkspaces, listRegisteredWorkflows }) => {
      const [spaces, catalog] = await Promise.all([listResearchWorkspaces(), listRegisteredWorkflows()]);
      if (active) { setWorkspaces(spaces.items.filter((item) => item.status === "ACTIVE")); setWorkflows(catalog.items.filter((item) => item.status === "REGISTERED")); }
    }).catch((failure) => { if (active) setError(taskError(failure, t("tasks.error"))); });
    return () => { active = false; };
  }, [t]);
  useEffect(() => {
    if (!workspaceId) return;
    let active = true;
    void import("../../api/client").then(({ listSourceDocuments }) => listSourceDocuments(workspaceId)).then((response) => {
      if (active) { setSourceState({ workspace: workspaceId, sources: response.items.filter((item) => item.source_profile_key === "union3_arxiv_v1" && !!item.extraction) }); setError(""); }
    }).catch((failure) => { if (active) setError(taskError(failure, t("tasks.error"))); });
    return () => { active = false; };
  }, [workspaceId, t]);
  const sources = sourceState.workspace === workspaceId ? sourceState.sources : [];
  const document = sources.find((item) => item.source_document_id === value.source_document_id);
  const candidates = document?.extraction?.extraction_payload.candidates ?? [];
  const candidate = candidates.find((item) => item.candidate_id === value.candidate_id);
  const available = workflows.filter((workflow) => {
    if (!document || !candidate) return false;
    const compatibility = workflow.compatibility ?? workflow;
    return compatibility.source_profile_keys?.includes(document.source_profile_key)
      && compatibility.candidate_types?.includes(candidate.candidate_type)
      && (!compatibility.claim_scopes?.length || compatibility.claim_scopes.includes(candidate.claim_scope))
      && compatibility.model_scopes?.includes(candidate.model_scope)
      && compatibility.data_scopes?.includes(candidate.data_scope);
  });
  return <div className="task-union3-inputs">
    {error && <p role="alert">{error}</p>}
    <p className="task-scope">{t("tasks.channel.union3_body")}</p>
    <label><span>{t("tasks.channel.workspace")}</span><select required disabled={workspaceLocked} value={workspaceId} onChange={(event) => { setWorkspaceId(event.target.value); onChange({ source_document_id: "", candidate_id: "", workflow_key: "" }); }}><option value="">{t("tasks.channel.choose")}</option>{workspaces.map((item) => <option key={item.workspace_id} value={item.workspace_id}>{item.title}</option>)}</select></label>
    <label><span>{t("tasks.channel.source_document_id")}</span><select required value={value.source_document_id} onChange={(event) => onChange({ source_document_id: event.target.value, candidate_id: "", workflow_key: "" })}><option value="">{t("tasks.channel.choose")}</option>{sources.map((item) => <option key={item.source_document_id} value={item.source_document_id}>{item.canonical_identifier} · v{item.version}</option>)}</select></label>
    <label><span>{t("tasks.channel.candidate_id")}</span><select required value={value.candidate_id} onChange={(event) => onChange({ ...value, candidate_id: event.target.value, workflow_key: "" })}><option value="">{t("tasks.channel.choose")}</option>{candidates.map((item) => <option key={item.candidate_id} value={item.candidate_id}>{item.claim_text}</option>)}</select></label>
    <label><span>{t("tasks.channel.workflow_key")}</span><select required value={value.workflow_key} onChange={(event) => onChange({ ...value, workflow_key: event.target.value })}><option value="">{t("tasks.channel.choose")}</option>{available.map((item) => <option key={item.workflow_id} value={item.workflow_id}>{item.display_name || item.workflow_id} · v{item.workflow_version}</option>)}</select></label>
    <Link to={workspaceId ? `/research/workspaces/${encodeURIComponent(workspaceId)}` : "/research"}>{t("tasks.channel.prepare_source")} →</Link>
  </div>;
}
