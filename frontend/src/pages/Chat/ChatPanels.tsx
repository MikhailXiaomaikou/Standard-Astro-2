// Self-contained chat panels: the honest-abstention card and the
// first-run API key prompt.
// Moved verbatim from ChatPage.tsx (behavior-preserving split).
import { useState } from "react";
import { saveApiKey, writeStoredAiProvider } from "../../api/client";
import type { DisplayMessage } from "./chatStorage";
import { useI18n } from "../../i18n";

// F3.2: Honest-abstention card.  Rendered instead of raw markdown when
// the backend emitted <tools_returned_nothing/> as the model's reply.
// This is the UI celebration of model honesty — pale-blue ✓ bubble,
// lists failed/empty tools, shows rationale and suggested next step,
// and offers a single-click retry that pre-fills the suggestion.
export function HonestAbstentionCard({
  abstention,
  onRetry,
}: {
  abstention: NonNullable<DisplayMessage["_abstention"]>;
  onRetry?: (suggestedInput: string) => void;
}) {
  const { t } = useI18n();
  const failed = (abstention.failed_tools || "").trim();
  const empty = (abstention.empty_tools || "").trim();
  const rationale = (abstention.rationale || "").trim();
  const nextStep = (abstention.suggested_next_step || "").trim();
  const reason = abstention.reason || "no_tools";

  const header: Record<string, string> = {
    empty: t("chat.abstention.empty"),
    failed: t("chat.abstention.failed"),
    mixed: t("chat.abstention.mixed"),
    no_tools: t("chat.abstention.no_tools"),
  };

  return (
    <div className="chat-abstention-card" role="note" aria-label={t("chat.abstention.label")}>
      <div className="abstention-header">
        <span aria-hidden="true">✓</span>
        <span>{header[reason] || header.no_tools}</span>
        <span
          aria-label={t("chat.abstention.help")}
          title={t("chat.abstention.help_body")}
          style={{
            marginLeft: "auto",
            fontSize: "0.8rem",
            opacity: 0.6,
            cursor: "help",
            fontWeight: 400,
          }}
        >
          ⓘ
        </span>
      </div>
      {(failed || empty) && (
        <div className="abstention-tools">
          {failed && <span>{t("chat.abstention.failed_tools")} <code>{failed}</code> </span>}
          {empty && <span>{t("chat.abstention.empty_tools")} <code>{empty}</code></span>}
        </div>
      )}
      {rationale && <div className="abstention-rationale">{rationale}</div>}
      {nextStep && (
        <div className="abstention-next-step">
          <strong>{t("chat.abstention.next_step")}</strong> {nextStep}
        </div>
      )}
      {!rationale && !nextStep && (
        <div className="abstention-rationale">
          {t("chat.abstention.no_claims")}
        </div>
      )}
      {onRetry && nextStep && (
        <button
          className="abstention-retry"
          onClick={() => onRetry(nextStep)}
          title={t("chat.abstention.prefill")}
        >
          {t("chat.abstention.try")}
        </button>
      )}
    </div>
  );
}

export function ApiKeyPrompt({ onSaved }: { onSaved: () => void }) {
  const { t } = useI18n();
  const [keyInput, setKeyInput] = useState("");
  const [provider, setProvider] = useState<"anthropic" | "openai" | "deepseek">("anthropic");
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);

  const providerInfo: Record<string, { label: string; url: string; placeholder: string; rec?: boolean }> = {
    anthropic: { label: "Anthropic (Claude)", url: "https://console.anthropic.com/settings/keys", placeholder: "sk-ant-...", rec: true },
    openai:    { label: "OpenAI (GPT)",       url: "https://platform.openai.com/api-keys",        placeholder: "sk-..." },
    deepseek:  { label: "DeepSeek",            url: "https://platform.deepseek.com/api_keys",      placeholder: "sk-..." },
  };

  const info = providerInfo[provider];

  async function handleSave(e: React.FormEvent) {
    e.preventDefault();
    const key = keyInput.trim();
    if (!key) return;
    setSaving(true);
    setSaveError(null);
    try {
      await saveApiKey(provider, key);
      writeStoredAiProvider(provider);
      setKeyInput("");
      onSaved();
    } catch (error: unknown) {
      const detail = error && typeof error === "object" && "response" in error
        ? (error as { response?: { data?: { detail?: unknown } } }).response?.data?.detail
        : null;
      setSaveError(
        typeof detail === "string" && detail.trim()
          ? detail
          : error instanceof Error && error.message
            ? error.message
            : t("chat.key.save_failed"),
      );
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="chat-apikey-prompt">
      <h3>{t("chat.key.title")}</h3>
      <p>{t("chat.key.body")}</p>
      <p className="chat-apikey-hint">{t("chat.key.storage")}</p>
      <div className="chat-apikey-provider-select">
        {Object.entries(providerInfo).map(([key, p]) => (
          <button
            key={key}
            type="button"
            className={`btn-small ${provider === key ? "btn-primary" : "btn-secondary"}`}
            onClick={() => { setProvider(key as "anthropic" | "openai" | "deepseek"); setKeyInput(""); }}
          >
            {p.label}{p.rec ? " ★" : ""}
          </button>
        ))}
      </div>
      <p className="chat-apikey-hint">
        {t("chat.key.get_key")}{" "}
        <a href={info.url} target="_blank" rel="noopener noreferrer">
          {new URL(info.url).hostname}
        </a>
      </p>
      <form className="chat-apikey-form" onSubmit={handleSave}>
        <input
          type="password"
          value={keyInput}
          onChange={(e) => setKeyInput(e.target.value)}
          placeholder={info.placeholder}
          aria-label={t("chat.key.input")}
          className="chat-apikey-input"
          autoComplete="off"
        />
        <button type="submit" className="btn-primary" disabled={!keyInput.trim() || saving}>
          {t(saving ? "chat.ui.saving" : "chat.key.save")}
        </button>
      </form>
      {saveError && <p className="error-text" role="alert">{saveError}</p>}
    </div>
  );
}
