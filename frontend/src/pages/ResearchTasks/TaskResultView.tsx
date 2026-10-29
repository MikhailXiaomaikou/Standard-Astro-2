import type { TaskResult } from "../../api/researchTasks";
import MarkdownText from "../../components/chat/MarkdownText";
import NewtonSfrReplayPanel from "../../components/chat/NewtonSfrReplayPanel";
import { useI18n } from "../../i18n";

function record(value: unknown): Record<string, unknown> {
  return value && typeof value === "object" && !Array.isArray(value) ? value as Record<string, unknown> : {};
}
function number(value: unknown): string {
  return typeof value === "number" && Number.isFinite(value) ? value.toLocaleString(undefined, { maximumSignificantDigits: 6 }) : "—";
}
function downloadTaskFile(content: string, filename: string, type: string) {
  const url = URL.createObjectURL(new Blob([content], { type }));
  const anchor = document.createElement("a");
  anchor.href = url; anchor.download = filename; anchor.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function MatrixDiagnostics({ matrix }: { matrix: Record<string, unknown> }) {
  const { t } = useI18n();
  const cells = Array.isArray(matrix.matrix) ? matrix.matrix.map(record) : [];
  function label(value: unknown): string {
    if (typeof value !== "string") return "—";
    const key = `tasks.matrix.status.${value}`;
    return t(key) === key ? value.replaceAll("_", " ") : t(key);
  }
  return <section aria-label={t("tasks.matrix.title")}>
    <p className="task-scope">{t("tasks.matrix.scope")}</p>
    <div className="task-table-scroll"><table><caption>{t("tasks.matrix.title")}</caption><thead><tr><th>{t("tasks.matrix.cell")}</th><th>{t("tasks.matrix.model")}</th><th>{t("tasks.dataset")}</th><th>{t("tasks.execution")}</th></tr></thead><tbody>{cells.map((cell, index) => <tr key={index}><td>{typeof cell.label === "string" ? cell.label : index + 1}</td><td>{typeof cell.model === "string" ? cell.model : "—"}</td><td>{Array.isArray(cell.dataset_keys) ? cell.dataset_keys.filter((key) => typeof key === "string").join(", ") : "—"}</td><td>{label(cell.execution_level)}</td></tr>)}</tbody></table></div>
    <details><summary>{t("tasks.matrix.limits")}</summary><pre>{JSON.stringify({ analysis_status: matrix.analysis_status, publication_ready: matrix.publication_ready, __do_not_claim__: matrix.__do_not_claim__, claim_scope: matrix.claim_scope, do_not_claim_reasons: matrix.do_not_claim_reasons, warnings: matrix.warnings, warning: matrix.__message_to_model__ }, null, 2)}</pre></details>
    {cells.map((cell, index) => {
      const summaries = record(record(cell.result).posterior_summary);
      const warnings = Array.isArray(cell.warnings) ? cell.warnings.filter((warning) => typeof warning === "string") : [];
      return <details key={index}><summary>{typeof cell.label === "string" ? cell.label : `${t("tasks.matrix.cell")} ${index + 1}`} · {t("tasks.matrix.inspect")}</summary>
        {warnings.length > 0 && <ul className="tasks-muted">{warnings.map((warning, warningIndex) => <li key={warningIndex}>{warning}</li>)}</ul>}
        {Object.keys(summaries).length > 0 && <div className="task-table-scroll"><table><caption>{t("tasks.matrix.posterior")}</caption><thead><tr><th>{t("tasks.parameter")}</th><th>{t("tasks.median")}</th><th>{t("tasks.interval")}</th></tr></thead><tbody>{Object.entries(summaries).map(([key, value]) => { const row = record(value); return <tr key={key}><td>{key}</td><td>{number(row.median)}</td><td>{number(row.hdi_low_94)} – {number(row.hdi_high_94)}</td></tr>; })}</tbody></table></div>}
        <pre>{JSON.stringify(cell, null, 2)}</pre>
      </details>;
    })}
  </section>;
}

function GalaxyRelationView({ relation }: { relation: Record<string, unknown> }) {
  const { t } = useI18n();
  const relations = record(relation.relations);
  const main = record(relations.absmag_vs_log_sfr);
  const correlation = record(main.correlation);
  const fit = record(main.linear_fit);
  const bins = Array.isArray(record(main.binned).bins) ? (record(main.binned).bins as unknown[]).map(record) : [];
  const sample = record(relation.sample);
  const catalog = record(relation.catalog);
  const subsets = Object.entries(record(relation.subsets)).map(([name, value]) => [name, record(value)] as const);
  const limitations = Array.isArray(relation.limitations) ? relation.limitations.filter((item): item is string => typeof item === "string") : [];
  const slopeInterval = Array.isArray(fit.ols_slope_ci_16_84) ? fit.ols_slope_ci_16_84.map(number).join(" – ") : "—";
  return <section aria-label={t("tasks.galaxy.result_title")}>
    <p className="task-scope">{t("tasks.galaxy.result_scope")}</p>
    <div className="task-result-numbers">
      <div><span>{t("tasks.galaxy.n")}</span><strong>{number(sample.n)}</strong><span>{t("tasks.galaxy.galaxies")}</span></div>
      <div><span>Spearman ρ</span><strong>{number(correlation.spearman_rho)}</strong><span>p = {number(correlation.spearman_p)}</span></div>
      <div><span>Pearson r</span><strong>{number(correlation.pearson_r)}</strong><span>p = {number(correlation.pearson_p)}</span></div>
      <div><span>{t("tasks.galaxy.slope")}</span><strong>{number(fit.ols_slope)}</strong><span>16–84%: {slopeInterval}</span></div>
    </div>
    {bins.length > 0 && <div className="task-table-scroll"><table><caption>{t("tasks.galaxy.bins_title")}</caption><thead><tr><th>M_r</th><th>N</th><th>{t("tasks.median")} log SFR</th><th>16–84%</th></tr></thead><tbody>{bins.map((bin, index) => <tr key={index}><td>{number(bin.absmag_low)} – {number(bin.absmag_high)}</td><td>{number(bin.n)}</td><td>{number(bin.median)}</td><td>{number(bin.p16)} – {number(bin.p84)}</td></tr>)}</tbody></table></div>}
    {subsets.length > 0 && <div className="task-table-scroll"><table><caption>{t("tasks.galaxy.subsets_title")}</caption><thead><tr><th>{t("tasks.galaxy.subset")}</th><th>N</th><th>Spearman ρ</th><th>{t("tasks.galaxy.slope")}</th></tr></thead><tbody>{subsets.map(([name, subset]) => { const key = `tasks.galaxy.${name}`; const subsetCorrelation = record(subset.correlation); const subsetFit = record(subset.linear_fit); return <tr key={name}><td>{t(key) === key ? name : t(key)}</td><td>{number(subset.n)}</td><td>{number(subsetCorrelation.spearman_rho)}</td><td>{number(subsetFit.ols_slope)}</td></tr>; })}</tbody></table></div>}
    <details><summary>{t("tasks.galaxy.limits")}</summary>
      {limitations.length > 0 && <ul className="tasks-muted">{limitations.map((line, index) => <li key={index}>{line}</li>)}</ul>}
      <pre>{JSON.stringify({ catalog: { user_file: catalog.user_file, sha256: catalog.sha256, n_rows_in_file: catalog.n_rows_in_file, n_after_cuts: catalog.n_after_cuts, rejected_rows: catalog.rejected_rows, source_note: catalog.source_note }, selection: relation.selection, method: relation.method, publication_gate: relation.publication_gate }, null, 2)}</pre>
    </details>
  </section>;
}

export default function TaskResultView({ result }: { result: TaskResult }) {
  const { t } = useI18n();
  if (result.text_release !== "released" || result.read_only !== true || result.new_turn_claim_trust !== false) return <p className="task-scope">{t("tasks.channel.withheld")}</p>;
  const comparison = record(result.result.anchor_comparison);
  const chain = result.step_results?.find((step) => step.tool_name === "run_cosmology_likelihood_chain")?.result;
  const matrix = result.step_results?.find((step) => step.tool_name === "run_research_matrix")?.result;
  const galaxy = result.step_results?.find((step) => step.tool_name === "analyze_galaxy_absmag_sfr")?.result;
  const summaries = record(chain?.posterior_summary);
  const report = typeof result.result.markdown === "string" ? result.result.markdown : typeof result.result.research_report_markdown === "string" ? result.result.research_report_markdown
    : typeof result.result.report_markdown === "string" ? result.result.report_markdown : "";
  return <div className="task-result task-section">
    <div className="task-title-row"><h3>{t("tasks.result")} · {t("tasks.plan")} {result.plan_version}</h3><button type="button" className="btn-secondary" onClick={() => downloadTaskFile(JSON.stringify(result, null, 2), `standard-astro-2-${result.task_id}-v${result.plan_version}.json`, "application/json")}>{t("tasks.download")}</button></div>
    <p className="task-scope">{t("tasks.result_scope")}</p>
    {Object.keys(record(result.result.newton_sfr)).length > 0 && <NewtonSfrReplayPanel result={result.result} />}
    {matrix && <MatrixDiagnostics matrix={matrix} />}
    {galaxy && <GalaxyRelationView relation={galaxy} />}
    {Object.keys(comparison).length > 0 && <>
      <div className="task-result-numbers">
        <div><span>{t("tasks.baseline")}</span><strong>{number(comparison.baseline_H0_km_s_Mpc)} <small>± {number(comparison.baseline_H0_err)}</small></strong><span>H₀ · km s⁻¹ Mpc⁻¹</span></div>
        <div><span>{t("tasks.comparison")}</span><strong>{number(comparison.target_H0_km_s_Mpc)} <small>± {number(comparison.target_H0_err)}</small></strong><span>H₀ · km s⁻¹ Mpc⁻¹</span></div>
      </div>
      <p className="tasks-muted">{t("tasks.anchor_caveat")}</p>
    </>}
    {chain && <>
      <div className="task-method"><strong>{t("tasks.chain_tier")}: {String(chain.chain_tier ?? "unverified")}</strong><p>{t("tasks.bao_scope")}</p></div>
      {Object.keys(summaries).length > 0 && <div className="task-table-scroll"><table><caption>{t("tasks.posterior")}</caption><thead><tr><th>{t("tasks.parameter")}</th><th>{t("tasks.median")}</th><th>{t("tasks.interval")}</th></tr></thead><tbody>{Object.entries(summaries).map(([key, value]) => { const row = record(value); return <tr key={key}><td>{key}</td><td>{number(row.median)}</td><td>{number(row.hdi_low_94)} – {number(row.hdi_high_94)}</td></tr>; })}</tbody></table></div>}
      <details><summary>{t("tasks.diagnostics")}</summary><pre>{JSON.stringify({ chain_tier: chain.chain_tier, diagnostics: chain.chain_diagnostics ?? chain.diagnostics, publication_gate: chain.publication_gate, limitations: chain.limitations, warning: chain.__message_to_model__ }, null, 2)}</pre></details>
    </>}
    {report && <div className="task-report"><div className="task-title-row"><h3>{t("tasks.report")}</h3><button className="btn-secondary" type="button" onClick={() => downloadTaskFile(report, `standard-astro-2-report-${result.task_id}-v${result.plan_version}.md`, "text/markdown")}>{t("tasks.download_report")}</button></div><details><summary>{t("tasks.read_report")}</summary><MarkdownText content={report} /></details></div>}
    <details><summary>{t("tasks.raw_result")}</summary><pre>{JSON.stringify(result, null, 2)}</pre></details>
  </div>;
}
