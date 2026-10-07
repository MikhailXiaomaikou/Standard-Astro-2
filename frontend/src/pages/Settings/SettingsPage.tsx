import { useCallback, useEffect, useRef, useState } from "react";
import {
  deleteAccount,
  getOperationLog,
  clearOperationLog,
  getApiKeys,
  saveApiKey,
  deleteApiKey,
  getStoredAiProvider,
  getPreferredAiModelProfile,
  writeStoredAiProvider,
  writeStoredAiModelProfile,
  AI_MODEL_OPTIONS,
  DEFAULT_AI_PROVIDER,
  DEFAULT_AI_MODEL_BY_PROVIDER,
  getPrivacyPreferences,
  updatePrivacyPreferences,
} from "../../api/client";
import type { ProviderMeta } from "../../api/client";
import { useAuth } from "../../context/AuthContext";
import { useI18n } from "../../i18n";

const PROVIDERS: Record<string, ProviderMeta> = {
  anthropic: { name: "Anthropic (Claude)", prefix: "sk-ant-" },
  openai: { name: "OpenAI (GPT)", prefix: "sk-" },
  google: { name: "Google (Gemini)", prefix: "AI" },
  deepseek: { name: "DeepSeek", prefix: "sk-" },
  local: { name: "Local OpenAI CLI / server", prefix: "" },
  custom: { name: "Custom / Other", prefix: "" },
};
const IS_LOCAL_BROWSER =
  typeof window !== "undefined"
  && ["localhost", "127.0.0.1", "::1", ""].includes(window.location.hostname || "");
const CHAT_PROVIDERS: readonly string[] = (
  IS_LOCAL_BROWSER
    ? ["anthropic", "openai", "deepseek", "local"]
    : ["anthropic", "openai", "deepseek"]
);

function getStoredPreferredProvider(): string {
  return getStoredAiProvider() || DEFAULT_AI_PROVIDER;
}

function getDefaultModel(provider: string): string {
  return DEFAULT_AI_MODEL_BY_PROVIDER[provider] || `${provider}:default`;
}

type Notice = { key: string; values?: Record<string, string>; detail?: string };

function noticeText(t: (key: string) => string, notice: Notice): string {
  let text = t(notice.key);
  for (const [key, value] of Object.entries(notice.values || {})) text = text.replaceAll(`{${key}}`, value);
  return notice.detail ? `${text} ${notice.detail}` : text;
}

export default function SettingsPage() {
  const { t } = useI18n();
  const providerName = (provider: string) => provider === "local" || provider === "custom"
    ? t(`account.provider.${provider}`) : PROVIDERS[provider]?.name || provider;
  const modelText = (id: string, part: "label" | "detail", fallback: string) => {
    const key = `account.model.${id}.${part}`;
    return t(key) === key ? fallback : t(key);
  };
  // Values are masked server responses, never raw API keys.
  const [keys, setKeys] = useState<Record<string, string>>({});
  const [keysLoading, setKeysLoading] = useState(true);
  const [keyMutationPending, setKeyMutationPending] = useState(false);
  const [selectedProvider, setSelectedProvider] = useState(DEFAULT_AI_PROVIDER);
  const [preferredProvider, setPreferredProvider] = useState(getStoredPreferredProvider);
  const [preferredModel, setPreferredModel] = useState(() => (
    getPreferredAiModelProfile(getStoredPreferredProvider())
    || getDefaultModel(getStoredPreferredProvider())
  ));
  const [keyInput, setKeyInput] = useState("");
  const [message, setMessage] = useState<(Notice & { type: "ok" | "err"; provider?: string }) | null>(null);

  useEffect(() => {
    let cancelled = false;
    void getApiKeys()
      .then((response) => {
        if (cancelled) return;
        setKeys(Object.fromEntries(
          response.keys.map((item) => [item.provider, item.masked_key]),
        ));
      })
      .catch((error: unknown) => {
        if (cancelled) return;
        setMessage({ type: "err", key: "account.keys.load_error", detail: apiErrorMessage(error) });
      })
      .finally(() => {
        if (!cancelled) setKeysLoading(false);
      });
    return () => { cancelled = true; };
  }, []);

  // PART Y Q3: persist provider on change. Resetting model to a valid
  // option for the new provider used to live here (set-state-in-effect
  // error under React 19); now it's done event-driven via selectProvider.
  useEffect(() => {
    writeStoredAiProvider(preferredProvider);
  }, [preferredProvider]);

  useEffect(() => {
    writeStoredAiModelProfile(preferredModel);
  }, [preferredModel]);

  const selectProvider = (next: string) => {
    setPreferredProvider(next);
    const options = AI_MODEL_OPTIONS[next] || [];
    if (!options.some((option) => option.id === preferredModel)) {
      setPreferredModel(getDefaultModel(next));
    }
  };

  async function handleSave(e: React.FormEvent) {
    e.preventDefault();
    const key = keyInput.trim();
    if (!key) return;
    setKeyMutationPending(true);
    setMessage(null);
    try {
      const saved = await saveApiKey(selectedProvider, key);
      setKeys((current) => ({ ...current, [selectedProvider]: saved.masked_key }));
      if (CHAT_PROVIDERS.includes(selectedProvider as typeof CHAT_PROVIDERS[number])) {
        setPreferredProvider(selectedProvider);
        setPreferredModel(getPreferredAiModelProfile(selectedProvider) || getDefaultModel(selectedProvider));
      }
      setKeyInput("");
      setMessage({ type: "ok", key: "account.keys.saved", provider: selectedProvider });
    } catch (error: unknown) {
      setMessage({ type: "err", key: "account.keys.save_error", detail: apiErrorMessage(error) });
    } finally {
      setKeyMutationPending(false);
    }
  }

  async function handleDelete(provider: string) {
    setKeyMutationPending(true);
    setMessage(null);
    try {
      await deleteApiKey(provider);
      const next = { ...keys };
      delete next[provider];
      setKeys(next);
      if (preferredProvider === provider) {
        const fallback = CHAT_PROVIDERS.find((candidate) => Boolean(next[candidate])) || DEFAULT_AI_PROVIDER;
        selectProvider(fallback);
      }
      setMessage({ type: "ok", key: "account.keys.removed", provider });
    } catch (error: unknown) {
      setMessage({ type: "err", key: "account.keys.remove_error", detail: apiErrorMessage(error) });
    } finally {
      setKeyMutationPending(false);
    }
  }

  const configuredKeys = Object.entries(keys).filter(([, v]) => v);

  return (
    <div className="settings-page">
      <h1>{t("account.settings")}</h1>

      <section className="settings-section">
        <h2>{t("account.keys.title")}</h2>
        <p className="settings-desc">
          {t("account.keys.description")}
        </p>
        <div
          role="note"
          style={{
            background: "color-mix(in srgb, var(--ok) 8%, transparent)",
            border: "1px solid color-mix(in srgb, var(--ok) 35%, transparent)",
            borderLeft: "3px solid var(--color-green, #22c55e)",
            padding: "0.55rem 0.8rem",
            borderRadius: 6,
            margin: "0 0 12px 0",
            fontSize: "0.82rem",
            color: "var(--color-text-primary)",
          }}
        >
          <div style={{ fontWeight: 600, marginBottom: 4 }}>
            {t("account.keys.storage_title")}
          </div>
          <div style={{ color: "var(--color-text-secondary)" }}>
            {t("account.keys.storage_body")} {t("account.keys.transport")}
          </div>
        </div>
        {IS_LOCAL_BROWSER && (
          <p className="settings-desc">
            {t("account.keys.local_cli_before")}
            <code> OPENAI_CLI_ENABLED=1 </code>
            {t("account.keys.local_cli_after")}
          </p>
        )}

        <div className="settings-key-form" style={{ marginBottom: 12 }}>
          <label style={{ display: "flex", flexDirection: "column", gap: 6 }}>
            <span>{t("account.keys.provider")}</span>
            <select
              value={preferredProvider}
              onChange={(e) => selectProvider(e.target.value)}
              className="settings-select"
            >
              {CHAT_PROVIDERS.map((provider) => (
                <option key={provider} value={provider}>
                  {providerName(provider)}{keys[provider] ? "" : t("account.keys.no_key")}
                </option>
              ))}
            </select>
          </label>
          <label style={{ display: "flex", flexDirection: "column", gap: 6, marginTop: 10 }}>
            <span>{t("account.keys.model")}</span>
            <select
              value={preferredModel}
              onChange={(e) => setPreferredModel(e.target.value)}
              className="settings-select"
            >
              {(AI_MODEL_OPTIONS[preferredProvider] || []).map((option) => (
                <option key={option.id} value={option.id}>
                  {modelText(option.id, "label", option.label)}{option.detail ? ` - ${modelText(option.id, "detail", option.detail)}` : ""}
                </option>
              ))}
            </select>
          </label>
          <p className="settings-desc" style={{ marginTop: 8 }}>
            {t("account.keys.manual_selection")}
          </p>
        </div>

        {configuredKeys.length > 0 && (
          <div className="settings-keys-list">
            {configuredKeys.map(([provider, key]) => (
              <div key={provider} className="settings-key-row">
                <span className="settings-key-provider">{providerName(provider)}</span>
                <code className="settings-key-masked">{key}</code>
                <button
                  className="btn-danger-sm"
                  disabled={keyMutationPending}
                  onClick={() => { void handleDelete(provider); }}
                >
                  {t("account.keys.remove")}
                </button>
              </div>
            ))}
          </div>
        )}

        <form className="settings-key-form" onSubmit={handleSave}>
          <select
            aria-label={t("account.keys.key_provider")}
            value={selectedProvider}
            onChange={(e) => setSelectedProvider(e.target.value)}
            className="settings-select"
          >
            {Object.keys(PROVIDERS).filter((id) => id !== "local").map((id) => (
              <option key={id} value={id}>
                {providerName(id)}{keys[id] ? t("account.keys.update_suffix") : ""}
              </option>
            ))}
          </select>
          <input
            type="password"
            aria-label={t("account.keys.input")}
            placeholder={PROVIDERS[selectedProvider]?.prefix + "..."}
            value={keyInput}
            onChange={(e) => setKeyInput(e.target.value)}
            className="settings-input"
            autoComplete="off"
          />
          <button type="submit" className="btn-primary" disabled={!keyInput.trim() || keyMutationPending}>
            {t(keys[selectedProvider] ? "account.keys.update" : "account.keys.save")}
          </button>
        </form>

        {keysLoading && <p className="settings-desc">{t("account.keys.loading")}</p>}

        {message && (
          <p className={`settings-msg settings-msg-${message.type}`}>{noticeText(t, { ...message, values: message.provider ? { provider: providerName(message.provider) } : message.values })}</p>
        )}
      </section>

      <PrivacyControls />
      <CoordinateConverter />
      <OperationLogSection />
    </div>
  );
}

const GOOGLE_CLIENT_ID = import.meta.env.VITE_GOOGLE_CLIENT_ID || "";

function GoogleDeletionReauth({
  disabled,
  onCredential,
}: {
  disabled: boolean;
  onCredential: (credential: string) => void;
}) {
  const { t } = useI18n();
  const buttonRef = useRef<HTMLDivElement>(null);
  const [ready, setReady] = useState(Boolean(window.google));

  const receiveCredential = useCallback((response: { credential: string }) => {
    onCredential(response.credential);
  }, [onCredential]);

  useEffect(() => {
    if (!GOOGLE_CLIENT_ID || window.google) return;
    const existing = document.getElementById("google-gsi-settings-script") as HTMLScriptElement | null;
    const markReady = () => setReady(true);
    if (existing) {
      existing.addEventListener("load", markReady, { once: true });
      return () => existing.removeEventListener("load", markReady);
    }
    const script = document.createElement("script");
    script.id = "google-gsi-settings-script";
    script.src = "https://accounts.google.com/gsi/client";
    script.async = true;
    script.defer = true;
    script.crossOrigin = "anonymous";
    script.onload = markReady;
    document.head.appendChild(script);
    return () => { script.onload = null; };
  }, []);

  useEffect(() => {
    if (!ready || !window.google || !buttonRef.current || !GOOGLE_CLIENT_ID) return;
    buttonRef.current.replaceChildren();
    window.google.accounts.id.initialize({
      client_id: GOOGLE_CLIENT_ID,
      callback: receiveCredential,
    });
    window.google.accounts.id.renderButton(buttonRef.current, {
      theme: "outline",
      size: "large",
      width: 300,
      text: "continue_with",
      shape: "rectangular",
      logo_alignment: "left",
    });
  }, [ready, receiveCredential]);

  if (!GOOGLE_CLIENT_ID) return null;
  return (
    <div
      ref={buttonRef}
      aria-label={t("account.delete.google_label")}
      style={{ opacity: disabled ? .5 : 1, pointerEvents: disabled ? "none" : "auto" }}
    />
  );
}

function PrivacyControls() {
  const { user, logout } = useAuth();
  const { t, lang } = useI18n();
  const [analyticsEnabled, setAnalyticsEnabled] = useState(false);
  const [analyticsRetentionDays, setAnalyticsRetentionDays] = useState(30);
  const [privacyLoading, setPrivacyLoading] = useState(true);
  const [privacyPending, setPrivacyPending] = useState(false);
  const [privacyMessage, setPrivacyMessage] = useState<Notice | null>(null);
  const [confirmation, setConfirmation] = useState("");
  const [password, setPassword] = useState("");
  const [googleCredential, setGoogleCredential] = useState("");
  const [deletePending, setDeletePending] = useState(false);
  const [deleteError, setDeleteError] = useState<Notice | null>(null);
  const [deletionReceipt, setDeletionReceipt] = useState<{
    receipt: string;
    backupExpiry: string;
    scheduled: boolean;
  } | null>(null);

  useEffect(() => {
    if (!user) return;
    let cancelled = false;
    void getPrivacyPreferences()
      .then((preference) => {
        if (!cancelled) {
          setAnalyticsEnabled(preference.analytics_enabled);
          setAnalyticsRetentionDays(preference.retention_days);
        }
      })
      .catch((error: unknown) => {
        if (!cancelled) setPrivacyMessage({ key: "account.privacy.load_error", detail: apiErrorMessage(error) });
      })
      .finally(() => { if (!cancelled) setPrivacyLoading(false); });
    return () => { cancelled = true; };
  }, [user]);

  async function setConsent(enabled: boolean) {
    setPrivacyPending(true);
    setPrivacyMessage(null);
    try {
      const preference = await updatePrivacyPreferences(enabled);
      setAnalyticsEnabled(preference.analytics_enabled);
      setAnalyticsRetentionDays(preference.retention_days);
      setPrivacyMessage(preference.analytics_enabled
        ? { key: "account.privacy.enabled", values: { days: String(preference.retention_days) } }
        : { key: "account.privacy.disabled" });
    } catch (error: unknown) {
      setPrivacyMessage({ key: "account.privacy.save_error", detail: apiErrorMessage(error) });
    } finally {
      setPrivacyPending(false);
    }
  }

  async function requestDeletion(event: React.FormEvent) {
    event.preventDefault();
    if (!user || confirmation !== user.username) return;
    setDeletePending(true);
    setDeleteError(null);
    try {
      const response = await deleteAccount({
        confirmation,
        password: password || undefined,
        googleCredential: googleCredential || undefined,
      });
      const receipt = {
        receipt: response.receipt,
        backupExpiry: response.backup_expiry,
        scheduled: response.cleanup_scheduled,
      };
      setDeletionReceipt(receipt);
      // Account deletion is stronger than logout: remove research drafts,
      // workspace caches, operation logs, provider choices, and tracking state
      // controlled by this origin on the current browser.
      localStorage.clear();
      sessionStorage.clear();
      logout({ state: { accountDeletionReceipt: receipt } });
    } catch (error: unknown) {
      setDeleteError({ key: "account.delete.error", detail: apiErrorMessage(error) });
    } finally {
      setDeletePending(false);
    }
  }

  return (
    <section className="settings-section" aria-labelledby="privacy-heading">
      <h2 id="privacy-heading">{t("account.privacy.title")}</h2>
      <p className="settings-desc">
        {t("account.privacy.retention").replace("{days}", String(analyticsRetentionDays))}
      </p>
      <p className="settings-desc">
        {t("account.privacy.notice_before")}<a href="/privacy">{t("account.privacy.notice")}</a>{t("account.privacy.notice_after")}
      </p>
      <p className="settings-desc">
        {t("account.privacy.browser_cleanup")}
      </p>

      <label style={{ display: "flex", gap: 10, alignItems: "flex-start", margin: "12px 0" }}>
        <input
          type="checkbox"
          checked={analyticsEnabled}
          disabled={privacyLoading || privacyPending || !user}
          onChange={(event) => { void setConsent(event.target.checked); }}
          style={{ marginTop: 3 }}
        />
        <span>
          <strong>{t("account.privacy.analytics")}</strong><br />
          <span className="settings-desc">{t("account.privacy.analytics_hint")}</span>
        </span>
      </label>
      {privacyMessage && <p className="settings-msg">{noticeText(t, privacyMessage)}</p>}

      <details style={{ marginTop: 18 }}>
        <summary style={{ color: "var(--color-red, #a73030)", cursor: "pointer", fontWeight: 650 }}>
          {t("account.delete.title")}
        </summary>
        {deletionReceipt ? (
          <div className="settings-msg settings-msg-ok" role="status" style={{ marginTop: 12 }}>
            <strong>{t("account.delete.accepted")}</strong>
            <p>{t("account.delete.receipt")}<code>{deletionReceipt.receipt}</code></p>
            <p>
              {t(deletionReceipt.scheduled ? "account.delete.queued" : "account.delete.reconcile")} {t("account.delete.backup").replace("{date}", new Date(deletionReceipt.backupExpiry).toLocaleString(lang))}
            </p>
          </div>
        ) : (
          <form onSubmit={requestDeletion} className="settings-key-form" style={{ display: "grid", gap: 10, marginTop: 12 }}>
            <p className="settings-desc" style={{ margin: 0 }}>
              {t("account.delete.warning")} {t("account.delete.confirm_before")}<strong>{user?.username}</strong>{t("account.delete.confirm_after")}
            </p>
            <label>
              {t("account.delete.username")}
              <input
                className="settings-input"
                value={confirmation}
                onChange={(event) => setConfirmation(event.target.value)}
                autoComplete="off"
              />
            </label>
            <label>
              {t("account.delete.password")}
              <input
                className="settings-input"
                type="password"
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                autoComplete="current-password"
              />
            </label>
            {user?.google_linked && (
              <div>
                <span className="settings-desc">{t("account.delete.google")}</span>
                <GoogleDeletionReauth
                  disabled={deletePending}
                  onCredential={(credential) => {
                    setGoogleCredential(credential);
                    setDeleteError(null);
                  }}
                />
                {googleCredential && <span className="settings-desc">{t("account.delete.google_received")}</span>}
              </div>
            )}
            {deleteError && <p className="settings-msg settings-msg-err">{noticeText(t, deleteError)}</p>}
            <button
              type="submit"
              className="btn-danger-sm"
              disabled={deletePending || confirmation !== user?.username || (!password && !googleCredential)}
            >
              {t(deletePending ? "account.delete.pending" : "account.delete.submit")}
            </button>
          </form>
        )}
      </details>
    </section>
  );
}

function apiErrorMessage(error: unknown): string | undefined {
  if (error && typeof error === "object" && "response" in error) {
    const detail = (error as { response?: { data?: { detail?: unknown } } }).response?.data?.detail;
    if (typeof detail === "string" && detail.trim()) return detail;
  }
  return error instanceof Error && error.message ? error.message : undefined;
}

function CoordinateConverter() {
  const { t } = useI18n();
  const [raInput, setRaInput] = useState("");
  const [decInput, setDecInput] = useState("");
  const [result, setResult] = useState<Notice | null>(null);

  function decToHMS(deg: number): string {
    const h = deg / 15;
    const hh = Math.floor(h);
    const mm = Math.floor((h - hh) * 60);
    const ss = ((h - hh) * 60 - mm) * 60;
    return `${String(hh).padStart(2, "0")}:${String(mm).padStart(2, "0")}:${ss.toFixed(2)}`;
  }

  function decToDMS(deg: number): string {
    const sign = deg < 0 ? "-" : "+";
    const absDeg = Math.abs(deg);
    const dd = Math.floor(absDeg);
    const mm = Math.floor((absDeg - dd) * 60);
    const ss = ((absDeg - dd) * 60 - mm) * 60;
    return `${sign}${String(dd).padStart(2, "0")}:${String(mm).padStart(2, "0")}:${ss.toFixed(1)}`;
  }

  function hmsToDecRA(hms: string): number | null {
    const parts = hms.trim().split(/[:\shms]+/).filter(Boolean);
    if (parts.length < 2) return null;
    const h = parseFloat(parts[0]);
    const m = parseFloat(parts[1]);
    const s = parts.length > 2 ? parseFloat(parts[2]) : 0;
    if (isNaN(h) || isNaN(m) || isNaN(s)) return null;
    return (h + m / 60 + s / 3600) * 15;
  }

  function dmsToDecDec(dms: string): number | null {
    const cleaned = dms.trim();
    const signMatch = cleaned.match(/^([+-])/);
    const sign = signMatch && signMatch[1] === "-" ? -1 : 1;
    const parts = cleaned.replace(/^[+-]/, "").split(/[:\sdm°'"s]+/).filter(Boolean);
    if (parts.length < 2) return null;
    const d = parseFloat(parts[0]);
    const m = parseFloat(parts[1]);
    const s = parts.length > 2 ? parseFloat(parts[2]) : 0;
    if (isNaN(d) || isNaN(m) || isNaN(s)) return null;
    return sign * (d + m / 60 + s / 3600);
  }

  function handleConvert() {
    const raStr = raInput.trim();
    const decStr = decInput.trim();
    if (!raStr || !decStr) return;

    // Try decimal first
    const raDec = parseFloat(raStr);
    const decDec = parseFloat(decStr);

    if (!isNaN(raDec) && !isNaN(decDec) && !raStr.includes(":") && !decStr.includes(":")) {
      // Decimal -> HMS/DMS
      setResult({ key: "account.coordinates.sexagesimal", values: { ra: decToHMS(raDec), dec: decToDMS(decDec) } });
    } else {
      // HMS/DMS -> Decimal
      const raVal = hmsToDecRA(raStr);
      const decVal = dmsToDecDec(decStr);
      if (raVal !== null && decVal !== null) {
        setResult({ key: "account.coordinates.degrees", values: { ra: raVal.toFixed(6), dec: decVal.toFixed(6) } });
      } else {
        setResult({ key: "account.coordinates.error" });
      }
    }
  }

  return (
    <section className="settings-section">
      <h2>{t("account.coordinates.title")}</h2>
      <p className="settings-desc">
        {t("account.coordinates.description")}
      </p>
      <div style={{ display: "flex", gap: 8, alignItems: "flex-end", flexWrap: "wrap" }}>
        <label style={{ display: "flex", flexDirection: "column", fontSize: "0.8rem" }}>
          {t("account.coordinates.ra")}
          <input
            type="text"
            value={raInput}
            onChange={(e) => setRaInput(e.target.value)}
            placeholder={t("account.coordinates.ra_placeholder")}
            className="settings-input"
            style={{ width: 160 }}
          />
        </label>
        <label style={{ display: "flex", flexDirection: "column", fontSize: "0.8rem" }}>
          {t("account.coordinates.dec")}
          <input
            type="text"
            value={decInput}
            onChange={(e) => setDecInput(e.target.value)}
            placeholder={t("account.coordinates.dec_placeholder")}
            className="settings-input"
            style={{ width: 160 }}
          />
        </label>
        <button className="btn-primary" onClick={handleConvert} style={{ height: 36 }}>
          {t("account.coordinates.convert")}
        </button>
      </div>
      {result && (
        <p style={{ marginTop: 8, fontFamily: "monospace", fontSize: "0.9rem" }}>{noticeText(t, result)}</p>
      )}
    </section>
  );
}

function OperationLogSection() {
  const { t, lang } = useI18n();
  const [log, setLog] = useState(getOperationLog);
  const operationLabel = (type: string) => {
    const key = `account.log.type.${type}`;
    return t(key) === key ? type : t(key);
  };

  function handleExportMarkdown() {
    const lines = [`## ${t("account.log.export_title")}`, ""];
    for (const entry of log) {
      const ts = new Date(entry.timestamp).toLocaleString(lang);
      lines.push(`- **${ts}** -- [${entry.type}] ${entry.detail}`);
    }
    const md = lines.join("\n");
    const blob = new Blob([md], { type: "text/markdown" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "research_log.md";
    a.click();
    URL.revokeObjectURL(url);
  }

  function handleClear() {
    clearOperationLog();
    setLog([]);
  }

  return (
    <section className="settings-section">
      <h2>{t("account.log.title")}</h2>
      <p className="settings-desc">
        {t("account.log.description")}
      </p>
      <div style={{ display: "flex", flexWrap: "wrap", gap: 8, marginBottom: 12 }}>
        <button className="btn-primary" onClick={handleExportMarkdown} disabled={log.length === 0}>
          {t("account.log.export")}
        </button>
        <button className="btn-secondary" onClick={handleClear} disabled={log.length === 0}>
          {t("account.log.clear")}
        </button>
        <button className="btn-secondary" onClick={() => setLog(getOperationLog())}>
          {t("account.log.refresh")}
        </button>
      </div>
      {log.length === 0 ? (
        <p style={{ color: "var(--text-3)", fontSize: "0.85rem" }}>{t("account.log.empty")}</p>
      ) : (
        <div style={{ maxHeight: 300, overflowY: "auto", fontSize: "0.8rem" }}>
          {log.slice().reverse().map((entry, i) => (
            <div key={i} style={{ padding: "4px 0", borderBottom: "1px solid rgba(255,255,255,0.05)" }}>
              <span style={{ color: "var(--text-3)", marginRight: 8 }}>
                {new Date(entry.timestamp).toLocaleString(lang)}
              </span>
              <span style={{ color: "color-mix(in srgb, var(--info) 90%, transparent)", marginRight: 8 }}>[{operationLabel(entry.type)}]</span>
              <span>{entry.detail}</span>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}
