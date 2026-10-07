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
  const enabled = config ? CAPABILITIES.filter((key) => config[key] === true) : [];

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
          {config && <span className="live-mono">{enabled.length}/{CAPABILITIES.length}</span>}
        </div>
        {runtime.status === "loading" && <p className="live-muted">{t("home.live.loading")}</p>}
        {runtime.status === "unavailable" && <p className="live-muted">{t("home.live.config_unavailable")}</p>}
        {config && (
          <ul className="live-cap-list">
            {CAPABILITIES.map((key) => {
              const on = config[key] === true;
              return (
                <li key={key} className={on ? "is-on" : "is-off"}>
                  <span className="live-cap-dot" aria-hidden="true" />
                  <span>{t(`home.cap.${key}`)}</span>
                  <span className="sr-only">{on ? "on" : "off"}</span>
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
