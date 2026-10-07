import { useI18n } from "../../i18n";
import MarkdownText from "./MarkdownText";
import "./NewtonSfrReplayPanel.css";

function record(value: unknown): Record<string, unknown> {
  return value && typeof value === "object" && !Array.isArray(value) ? value as Record<string, unknown> : {};
}

function number(value: unknown): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return "—";
  if (value !== 0 && Math.abs(value) < 1e-4) return value.toExponential(5);
  return value.toLocaleString(undefined, { maximumSignificantDigits: 6 });
}

function download(content: string, filename: string, type: string) {
  const url = URL.createObjectURL(new Blob([content], { type }));
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export default function NewtonSfrReplayPanel({ result, showReport = false }: { result: Record<string, unknown>; showReport?: boolean }) {
  const { t } = useI18n();
  const replay = record(result.newton_sfr);
  const counts = record(replay.counts);
  const verification = record(replay.verification);
  const rows = Array.isArray(replay.model_rows) ? replay.model_rows.map(record).filter((row) =>
    ["ridge", "mlp"].includes(String(row.family)) && ["baseline", "analytic", "neural"].includes(String(row.variant))) : [];
  const comparisons = Object.entries(record(replay.comparisons)).flatMap(([key, value]) => {
    const match = /^(ridge|mlp)_(C[123])_minus_(C[123])$/.exec(key);
    if (!match) return [];
    const first = rows.find((row) => row.key === `${match[1]}_${match[2]}`);
    const second = rows.find((row) => row.key === `${match[1]}_${match[3]}`);
    return first && second ? [{ key, first, second, metrics: record(value) }] : [];
  });
  const report = typeof result.markdown === "string" ? result.markdown : "";
  const csv = typeof result.predictions_csv === "string" ? result.predictions_csv : "";
  const checks = [
    { key: "hashes", passed: verification.all_frozen_hashes_match === true },
    { key: "numerical", passed: verification.predictions_match_frozen === true && verification.metrics_match_frozen === true && verification.bootstrap_matches_frozen === true },
    { key: "split", passed: verification.no_graph_split_leakage === true },
  ];
  return <section className="newton-sfr-panel" aria-label={t("tasks.newton.title")}>
    <h3>{t("tasks.newton.title")}</h3>
    <p className="newton-sfr-boundary">{t("tasks.newton.scope")}</p>
    <p><strong>{t(replay.primary_success === false ? "tasks.newton.primary_failed" : replay.primary_success === true ? "tasks.newton.primary_passed" : "tasks.newton.primary_unknown")}</strong></p>
    <p className="newton-sfr-help">{t("tasks.newton.primary_context")}</p>
    <div className="newton-sfr-table-scroll"><table><caption>{t("tasks.newton.comparison")}</caption><thead><tr><th>{t("tasks.newton.family")}</th><th>{t("tasks.newton.variant")}</th><th>{t("tasks.newton.mae")}</th><th>{t("tasks.newton.rmse")}</th></tr></thead><tbody>{rows.map((row, index) => <tr key={String(row.key ?? index)}><td>{t(`tasks.newton.family.${row.family}`)}</td><td>{t(`tasks.newton.variant.${row.variant}`)}</td><td>{number(row.mae_dex)}</td><td>{number(row.rmse_dex)}</td></tr>)}</tbody></table></div>
    <p className="newton-sfr-help">{t("tasks.newton.metric_help")}</p>
    <h4>{t("tasks.newton.counts")}</h4>
    <dl className="newton-sfr-counts">{["train", "validation", "test", "test_components", "pairs", "targets"].map((key) => <div key={key}><dt>{t(`tasks.newton.count.${key}`)}</dt><dd>{number(counts[key])}</dd></div>)}</dl>
    <h4>{t("tasks.newton.verification")}</h4>
    <dl className="newton-sfr-checks">{checks.map(({ key, passed }) => <div key={key}><dt>{t(`tasks.newton.${key}`)}</dt><dd>{t(passed ? "tasks.newton.passed" : "tasks.newton.unverified")}</dd></div>)}</dl>
    {comparisons.length > 0 && <details><summary>{t("tasks.newton.differences")}</summary><p className="newton-sfr-help">{t("tasks.newton.difference_help")}</p><div className="newton-sfr-table-scroll"><table><thead><tr><th>{t("tasks.newton.family")}</th><th>{t("tasks.newton.variant")}</th><th>{t("tasks.newton.mae")}</th><th>{t("tasks.newton.rmse")}</th></tr></thead><tbody>{comparisons.map(({ key, first, second, metrics }) => <tr key={key}><td>{t(`tasks.newton.family.${first.family}`)}</td><td>{t(`tasks.newton.variant.${first.variant}`)} − {t(`tasks.newton.variant.${second.variant}`)}</td>{["mae_dex", "rmse_dex"].map((metric) => { const value = record(metrics[metric]); const interval = Array.isArray(value.ci95) ? value.ci95 : []; return <td key={metric}>{number(value.difference)}<small>[{number(interval[0])}, {number(interval[1])}]</small></td>; })}</tr>)}</tbody></table></div></details>}
    {csv && <button type="button" className="btn-secondary" onClick={() => download(csv, "standard-astro-2-newton-sfr-predictions.csv", "text/csv;charset=utf-8")}>{t("tasks.newton.download_csv")}</button>}
    {showReport && report && <div className="newton-sfr-report"><h4>{t("tasks.newton.report")}</h4><button type="button" className="btn-secondary" onClick={() => download(report, "standard-astro-2-newton-sfr-report.zh.md", "text/markdown;charset=utf-8")}>{t("tasks.download_report")}</button><details><summary>{t("tasks.read_report")}</summary><MarkdownText content={report} /></details></div>}
    <details><summary>{t("tasks.newton.details")}</summary><pre>{JSON.stringify({ study_id: replay.study_id, verification, limitations: replay.limitations, source: replay.source }, null, 2)}</pre></details>
  </section>;
}
