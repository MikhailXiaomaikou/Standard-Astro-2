import { useI18n } from "../../i18n";
import { useBackendHealth } from "../../hooks/useBackendHealth";
import { useRuntimeConfig } from "../../hooks/useRuntimeConfig";
import type { RuntimeConfig } from "../../api/client";

const CAPABILITIES: Array<keyof RuntimeConfig> = [
  "research_tasks_enabled",
  "claim_audit_enabled",
  "research_workspace_enabled",
  "arxiv_reader_enabled",
  "union3_reproduction_enabled",
  "evidence_pack_v2_enabled",
  "workflow_registry_v2_enabled",
  "foundry_candidate_catalog_enabled",
  "local_science_worker_enabled",
];

/** Live status of this deployment, read from /health and /api/config. */
export default function LiveInstrument() {
  const { t } = useI18n();
  const health = useBackendHealth();
  const runtime = useRuntimeConfig();
  const config = runtime.config;
  // The backend always reports every flag as a boolean; a flag missing from
  // the response is shown as "not reported", never silently as "off".
  const reported = config ? CAPABILITIES.filter((key) => typeof config[key] === "boolean") : [];
  const enabled = config ? CAPABILITIES.filter((key) => config[key] === true) : [];
  const capsKnown = reported.length > 0;

  return (
    <aside className="live" aria-label={t("home.live.title")}>
      <div className="live-head">
        <span className="live-title">{t("home.live.title")}</span>
        <span className={`live-led live-led-${health.state}`} aria-hidden="true" />
      </div>

      <dl className="live-rows">
        <div className="live-row">
          <dt>{t("home.live.api")}</dt>
          <dd>
            <button type="button" className={`live-state live-state-${health.state}`} onClick={health.recheck} title={t("shell.status.hint")}>
              {t(`shell.status.${health.state}`)}
              {health.state === "online" && health.latencyMs !== null && <span className="live-latency">{health.latencyMs} ms</span>}
            </button>
          </dd>
        </div>
        {config?.focus && (
          <div className="live-row">
            <dt>{t("home.live.focus")}</dt>
            <dd className="live-mono">{config.focus}</dd>
          </div>
        )}
      </dl>

      <div className="live-caps">
        <div className="live-caps-head">
          <span>{t("home.live.capabilities")}</span>
          {capsKnown && <span className="live-mono">{enabled.length}/{CAPABILITIES.length}</span>}
        </div>
        {runtime.status === "loading" && <p className="live-muted">{t("home.live.loading")}</p>}
        {(runtime.status === "unavailable" || (config && !capsKnown)) && (
          <p className="live-muted">{t("home.live.config_unavailable")}</p>
        )}
        {config && capsKnown && (
          <ul className="live-cap-list">
            {CAPABILITIES.map((key) => {
              const value = config[key];
              const state = value === true ? "on" : value === false ? "off" : "not_reported";
              return (
                <li key={key} className={`is-${state === "on" ? "on" : "off"}${state === "not_reported" ? " is-unknown" : ""}`}>
                  <span className="live-cap-dot" aria-hidden="true" />
                  <span>{t(`home.cap.${key}`)}</span>
                  {state === "not_reported"
                    ? <span className="live-cap-unknown">{t("home.live.not_reported")}</span>
                    : <span className="sr-only">{t(`home.live.${state}`)}</span>}
                </li>
              );
            })}
          </ul>
        )}
      </div>
      <p className="live-note">{t("home.live.note")}</p>
    </aside>
  );
}
