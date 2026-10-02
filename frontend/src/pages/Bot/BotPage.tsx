import { useCallback, useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";

import {
  chatWithAutomationBot,
  getAutomationBotProviders,
  getAutomationResearchReport,
  getAutomationResearchStatus,
  triggerAutomationResearch,
  type AutomationBotMessage,
  type AutomationBotProvider,
  type AutomationBotProviderId,
  type AutomationResearchReport,
  type AutomationResearchStatus,
} from "../../api/client";
import MarkdownText from "../../components/chat/MarkdownText";
import { useAuth } from "../../context/AuthContext";
import { useI18n } from "../../i18n";
import { BOT_CONSOLE_ENABLED } from "../../routes";
import "./BotPage.css";

type MobileTab = "chat" | "status" | "report";

interface DisplayBotMessage extends AutomationBotMessage {
  id: string;
  model?: string;
}

interface BotConversation {
  messages: DisplayBotMessage[];
  input: string;
  error: string | null;
  failedMessage: string | null;
  model: string;
}

const PROVIDER_NAMES = { codex: "Codex", claude: "Claude Code" } as const;
const PROVIDER_PREFERENCE_KEY = "astro_bot_provider";

function savedProvider(): AutomationBotProviderId {
  try {
    return localStorage.getItem(PROVIDER_PREFERENCE_KEY) === "claude" ? "claude" : "codex";
  } catch {
    return "codex";
  }
}

function emptyConversation(): BotConversation {
  return { messages: [], input: "", error: null, failedMessage: null, model: "" };
}

function displayModel(model: string, translate: (key: string) => string): string {
  return ["codex-config-default", "claude-config-default"].includes(model)
    ? translate("bot.provider.default_model")
    : safeDisplayText(model);
}

const MAX_CHAT_MESSAGES = 16;
const MAX_CHAT_CHARACTERS = 39_000;
const MAX_INPUT_CHARACTERS = 8_000;
// Mirrors _MAX_CHAT_MESSAGE_CHARS in backend/app/api/bot_console.py. A linked
// model reply can exceed it; resending such a turn would 422 every later
// request until it leaves the history window.
const MAX_MESSAGE_CHARACTERS = 8_000;

function safeDisplayText(value: string): string {
  // The automation API already returns safe basenames. This final UI guard
  // prevents an unexpected local exception from exposing a home-directory
  // path in a reply, error, or report.
  return value
    .replace(/\/(?:Users|home)\/[^\s'"<>]+/g, "[local file]");
}

function researchUnavailableMessage(code: unknown, translate: (key: string) => string): string | null {
  if (code === "research_not_configured"
    || code === "research_runner_unavailable"
    || code === "research_unavailable") {
    return translate(`bot.error.${code}`);
  }
  return null;
}

function cliUnavailableMessage(code: unknown, provider: string, translate: (key: string) => string): string | null {
  if (code === "cli_disabled" || code === "cli_not_installed"
    || code === "cli_not_authenticated" || code === "cli_probe_failed" || code === "cli_request_failed") {
    return translate(`bot.error.${code}`).replace("{provider}", provider);
  }
  return null;
}

function errorMessage(error: unknown, fallback: string, translate: (key: string) => string): string {
  const candidate = error as {
    response?: { status?: number; data?: { detail?: unknown } };
    message?: unknown;
  };
  if (candidate?.response?.status === 401) return translate("bot.error.authentication_required");
  const detail = candidate?.response?.data?.detail;
  if (detail && typeof detail === "object" && !Array.isArray(detail)) {
    const diagnostic = detail as { code?: unknown; provider?: unknown };
    const provider = diagnostic.provider === "codex" || diagnostic.provider === "claude"
      ? PROVIDER_NAMES[diagnostic.provider] : translate("bot.provider.unknown");
    const availability = researchUnavailableMessage(diagnostic.code, translate)
      || cliUnavailableMessage(diagnostic.code, provider, translate);
    if (availability) return availability;
  }
  if (typeof detail === "string" && detail.trim()) return safeDisplayText(detail.trim());
  if (Array.isArray(detail)) {
    // FastAPI validation errors carry a list of {msg, ...} objects.
    const parts = detail
      .map((item) => (item as { msg?: unknown })?.msg)
      .filter((msg): msg is string => typeof msg === "string" && msg.trim().length > 0);
    if (parts.length) return safeDisplayText(parts.join("; "));
  }
  if (typeof candidate?.message === "string" && candidate.message.trim()) {
    return safeDisplayText(candidate.message.trim());
  }
  return fallback;
}

function isNotFound(error: unknown): boolean {
  return (error as { response?: { status?: number } })?.response?.status === 404;
}

function requestMessages(messages: DisplayBotMessage[]): AutomationBotMessage[] {
  const selected: AutomationBotMessage[] = [];
  let characters = 0;

  for (let index = messages.length - 1; index >= 0; index -= 1) {
    if (selected.length >= MAX_CHAT_MESSAGES) break;
    const message = messages[index];
    if (!message.content.trim()) continue;
    if (message.content.length > MAX_MESSAGE_CHARACTERS) {
      // Skipped as a whole turn (never truncated into a fake quote); the
      // server rejects any single message above this limit.
      continue;
    }
    const remaining = MAX_CHAT_CHARACTERS - characters;
    if (remaining <= 0) break;
    if (message.content.length > remaining) {
      // The newest user message is capped well below this limit. Older turns
      // are dropped as whole turns so the server never receives a fake,
      // partially-trimmed quote from the linked model.
      break;
    }
    selected.unshift({ role: message.role, content: message.content });
    characters += message.content.length;
  }

  return selected;
}

function statusTone(status: string): "verified" | "warn" | "idle" {
  const normalized = status.toLowerCase();
  if (["completed", "completed_with_warnings", "no_new_data"].includes(normalized)) {
    return normalized === "completed" || normalized === "no_new_data" ? "verified" : "warn";
  }
  if (["running", "pending", "interrupted", "failed"].includes(normalized)) return "warn";
  return "idle";
}

function translatedStatusLabel(
  status: AutomationResearchStatus,
  translate: (key: string) => string,
): string {
  const key = `bot.state.${status.status.toLowerCase()}`;
  const translated = translate(key);
  return translated === key ? safeDisplayText(status.status_label) : translated;
}

function formatTimestamp(value: string, language: string): string {
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return value;
  const locale = language === "zh" ? "zh-CN" : language;
  return new Intl.DateTimeFormat(locale, {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(parsed);
}

function BotConsole() {
  const { lang, t } = useI18n();
  const [mobileTab, setMobileTab] = useState<MobileTab>("chat");
  const [selectedProvider, setSelectedProvider] = useState<AutomationBotProviderId>(savedProvider);
  const [conversations, setConversations] = useState<Record<AutomationBotProviderId, BotConversation>>(() => ({
    codex: emptyConversation(), claude: emptyConversation(),
  }));
  const [providers, setProviders] = useState<AutomationBotProvider[]>([]);
  const [providersLoading, setProvidersLoading] = useState(true);
  const [providersError, setProvidersError] = useState<string | null>(null);
  const [providerSignInRequired, setProviderSignInRequired] = useState(false);
  const [sending, setSending] = useState(false);
  const [status, setStatus] = useState<AutomationResearchStatus | null>(null);
  const [statusLoading, setStatusLoading] = useState(true);
  const [statusError, setStatusError] = useState<string | null>(null);
  const [signInRequired, setSignInRequired] = useState(false);
  const [report, setReport] = useState<AutomationResearchReport | null>(null);
  const [reportLoading, setReportLoading] = useState(true);
  const [reportError, setReportError] = useState<string | null>(null);
  const [triggering, setTriggering] = useState(false);
  const [triggerNotice, setTriggerNotice] = useState<{ text: string; error: boolean } | null>(null);
  const messageId = useRef(0);
  const messagesRef = useRef<HTMLDivElement>(null);
  const { messages, input, error: chatError, failedMessage, model: replyModel } = conversations[selectedProvider];
  const provider = providers.find((item) => item.id === selectedProvider);
  const model = displayModel(replyModel || provider?.model || "", t);
  const providerReason = provider && !provider.available
    ? cliUnavailableMessage(provider.unavailable_reason, PROVIDER_NAMES[selectedProvider], t) || t("bot.error.providers")
    : null;
  const chatReady = Boolean(provider?.available) && !providersLoading && !providersError;

  const updateConversation = (id: AutomationBotProviderId, change: Partial<BotConversation>) => {
    setConversations((current) => ({ ...current, [id]: { ...current[id], ...change } }));
  };

  const refreshProviders = useCallback(async () => {
    setProvidersLoading(true);
    try {
      const result = await getAutomationBotProviders();
      setProviders(result.providers);
      setProvidersError(null);
      setProviderSignInRequired(false);
    } catch (error) {
      setProvidersError(errorMessage(error, t("bot.error.providers"), t));
      setProviderSignInRequired((error as { response?: { status?: number } })?.response?.status === 401);
    } finally {
      setProvidersLoading(false);
    }
  }, [t]);

  useEffect(() => { void refreshProviders(); }, [refreshProviders]);

  const changeProvider = (value: string) => {
    if (sending || (value !== "codex" && value !== "claude")) return;
    setSelectedProvider(value);
    try {
      localStorage.setItem(PROVIDER_PREFERENCE_KEY, value);
    } catch {
      // The selection remains usable when browser storage is unavailable.
    }
  };

  const nextMessageId = useCallback((role: AutomationBotMessage["role"]) => {
    messageId.current += 1;
    return `${role}-${messageId.current}`;
  }, []);

  const refreshStatus = useCallback(async () => {
    setStatusLoading(true);
    try {
      const nextStatus = await getAutomationResearchStatus();
      setStatus(nextStatus);
      setStatusError(null);
      setSignInRequired(false);
    } catch (error) {
      setStatusError(errorMessage(error, t("bot.error.status"), t));
      setSignInRequired((error as { response?: { status?: number } })?.response?.status === 401);
    } finally {
      setStatusLoading(false);
    }
  }, [t]);

  const refreshReport = useCallback(async () => {
    setReportLoading(true);
    try {
      const nextReport = await getAutomationResearchReport();
      setReport(nextReport);
      setReportError(null);
    } catch (error) {
      if (isNotFound(error)) {
        setReport(null);
        setReportError(null);
      } else {
        setReportError(errorMessage(error, t("bot.error.report"), t));
      }
    } finally {
      setReportLoading(false);
    }
  }, [t]);

  useEffect(() => {
    void refreshStatus();
    void refreshReport();
    const timer = window.setInterval(() => {
      void refreshStatus();
    }, 30_000);
    return () => window.clearInterval(timer);
  }, [refreshReport, refreshStatus]);

  useEffect(() => {
    const container = messagesRef.current;
    if (container) container.scrollTop = container.scrollHeight;
  }, [messages, sending]);

  const completeChatRequest = async (
    nextMessages: DisplayBotMessage[],
    retryText: string,
  ) => {
    const requestedProvider = selectedProvider;
    setSending(true);
    updateConversation(requestedProvider, { error: null, failedMessage: null });
    try {
      const response = await chatWithAutomationBot(requestMessages(nextMessages), requestedProvider);
      updateConversation(requestedProvider, { model: response.model, messages: [
        ...nextMessages, {
          id: nextMessageId("assistant"),
          role: "assistant",
          content: safeDisplayText(response.reply),
          model: response.model,
        },
      ] });
    } catch (error) {
      updateConversation(requestedProvider, { error: errorMessage(error, t("bot.error.chat"), t), failedMessage: retryText });
      const response = (error as { response?: { status?: number; data?: { detail?: { code?: unknown } } } })?.response;
      const code = response?.data?.detail?.code;
      if (code === "cli_disabled" || code === "cli_not_installed" || code === "cli_not_authenticated" || code === "cli_probe_failed") {
        setProviders((current) => current.map((item) => item.id === requestedProvider
          ? { ...item, available: false, unavailable_reason: code } : item));
      }
      if (response?.status === 401) {
        setProvidersError(t("bot.error.authentication_required"));
        setProviderSignInRequired(true);
      }
    } finally {
      setSending(false);
    }
  };

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault();
    const text = input.trim();
    if (!text || sending || !chatReady) return;
    const nextMessages = [
      ...messages,
      { id: nextMessageId("user"), role: "user" as const, content: text },
    ];
    updateConversation(selectedProvider, { messages: nextMessages, input: "" });
    void completeChatRequest(nextMessages, text);
  };

  const handleInputKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      event.currentTarget.form?.requestSubmit();
    }
  };

  const handleRetryMessage = () => {
    if (!failedMessage || sending || !chatReady) return;
    void completeChatRequest(messages, failedMessage);
  };

  const triggerUnavailableReason = researchUnavailableMessage(status?.trigger_unavailable_reason, t);
  const connected = Boolean(status) && !statusError && !triggerUnavailableReason;
  const running = status?.status.toLowerCase() === "running";
  const completed = ["completed", "completed_with_warnings", "no_new_data"].includes(status?.status.toLowerCase() || "");
  const triggerBlocked = Boolean(statusError || triggerUnavailableReason);
  const triggerDisabled = triggering || statusLoading || !status || triggerBlocked || running || status.can_trigger === false;

  const handleTrigger = async () => {
    if (triggerDisabled) return;
    setTriggering(true);
    setTriggerNotice(null);
    try {
      const result = await triggerAutomationResearch();
      setTriggerNotice({ text: safeDisplayText(result.message), error: false });
      await Promise.all([refreshStatus(), refreshReport()]);
    } catch (error) {
      const message = errorMessage(error, t("bot.error.trigger"), t);
      const response = (error as {
        response?: { status?: number; data?: { detail?: { code?: unknown } } };
      })?.response;
      if (response?.status === 401 || researchUnavailableMessage(response?.data?.detail?.code, t)) {
        setStatusError(message);
        setSignInRequired(response?.status === 401);
      }
      setTriggerNotice({ text: message, error: true });
    } finally {
      setTriggering(false);
    }
  };

  const reportMarkdown = report ? safeDisplayText(report.markdown) : "";
  const connectionLabel = statusLoading && !status
    ? t("bot.connecting")
    : connected
      ? t("bot.connected")
      : t("bot.offline");

  return (
    <div className="journal-page bot-page" data-mobile-tab={mobileTab}>
      <header className="page-head bot-page-head">
        <div>
          <div className="hero-eyebrow">{t("bot.eyebrow")}</div>
          <h1>{t("bot.title")}</h1>
          <p className="page-sub">{t("bot.subtitle")}</p>
          <div className="badge-row bot-badge-row" aria-live="polite">
            <span className={`j-tag ${connected ? "verified" : "warn"}`}>
              {connectionLabel}
            </span>
            {status && !statusError && (
              <span className={`j-tag ${statusTone(status.status)}`}>
                {translatedStatusLabel(status, t)}
              </span>
            )}
          </div>
        </div>
        <button
          type="button"
          className="btn-journal-primary bot-trigger-button"
          onClick={() => { void handleTrigger(); }}
          disabled={triggerDisabled}
        >
          {triggering
            ? t("bot.triggering")
            : triggerBlocked
              ? t("bot.trigger_blocked")
              : running
                ? t("bot.running")
                : status?.can_trigger === false
                  ? t(completed ? "bot.trigger_unavailable" : "bot.trigger_blocked")
                  : t("bot.trigger")}
        </button>
      </header>

      {triggerNotice && (
        <div
          className={`${triggerNotice.error ? "error-banner" : "success-banner"} bot-trigger-notice`}
          role={triggerNotice.error ? "alert" : "status"}
        >
          {triggerNotice.text}
        </div>
      )}

      <div className="bot-mobile-tabs" role="tablist" aria-label={t("bot.mobile_tabs")}>
        {(["chat", "status", "report"] as const).map((tab) => (
          <button
            key={tab}
            type="button"
            role="tab"
            aria-selected={mobileTab === tab}
            className={mobileTab === tab ? "active" : ""}
            onClick={() => setMobileTab(tab)}
          >
            {t(`bot.tab.${tab}`)}
          </button>
        ))}
      </div>

      <div className="bot-layout">
        <section className="bot-chat-panel bot-panel" data-panel="chat" aria-labelledby="bot-chat-title">
          <div className="bot-panel-heading">
            <div>
              <h2 id="bot-chat-title">{t("bot.chat.title")}</h2>
              <p>{t("bot.chat.subtitle")}</p>
            </div>
            {model && <span className="j-tag">{model}</span>}
          </div>
          <p className="abstract">{t("bot.chat.unverified_notice")}</p>

          <div className="bot-provider-controls">
            <div className="bot-provider-picker">
              <label htmlFor="bot-provider">{t("bot.provider.label")}</label>
              <select id="bot-provider" value={selectedProvider} onChange={(event) => changeProvider(event.target.value)} disabled={sending}>
                <option value="codex">Codex</option>
                <option value="claude">Claude Code</option>
              </select>
            </div>
            <button type="button" className="btn-journal-ghost small" onClick={() => { void refreshProviders(); }} disabled={sending || providersLoading}>
              {t("bot.provider.refresh")}
            </button>
          </div>
          <div className="bot-provider-status" aria-live="polite">
            {providersLoading && <p role="status">{t("bot.provider.loading")}</p>}
            {!providersLoading && (providersError || providerReason || !provider) && (
              <p className="error-banner" role="alert">{providersError || providerReason || t("bot.error.providers")}</p>
            )}
            {chatReady && <span className="j-tag verified">{t("bot.provider.ready")}</span>}
            {providerSignInRequired && <a className="btn-journal-ghost small" href="/auth">{t("bot.sign_in")}</a>}
          </div>

          <div
            ref={messagesRef}
            className="bot-messages"
            role="log"
            aria-live="polite"
            aria-relevant="additions"
          >
            {messages.length === 0 && (
              <div className="bot-empty-chat">
                <span aria-hidden="true">✦</span>
                <h3>{t("bot.chat.empty_title")}</h3>
                <p>{t("bot.chat.empty_body")}</p>
              </div>
            )}
            {messages.map((message) => (
              <article key={message.id} className={`bot-message ${message.role}`}>
                <div className="bot-message-meta">
                  {message.role === "user" ? t("bot.chat.you") : `${PROVIDER_NAMES[selectedProvider]} · ${displayModel(message.model || "", t) || t("bot.provider.default_model")}`}
                </div>
                <div className="bot-message-content">
                  {message.role === "assistant"
                    ? <MarkdownText content={message.content} />
                    : message.content}
                </div>
              </article>
            ))}
            {sending && (
              <div className="bot-message assistant bot-message-pending" role="status">
                <div className="bot-message-meta">{PROVIDER_NAMES[selectedProvider]}</div>
                <div>{t("bot.chat.thinking")}</div>
              </div>
            )}
          </div>

          {chatError && (
            <div className="error-banner bot-inline-error" role="alert">
              <span>{chatError}</span>
              {failedMessage && (
                <button
                  type="button"
                  className="btn-journal-ghost small"
                  onClick={handleRetryMessage}
                  disabled={sending || !chatReady}
                >
                  {t("bot.chat.retry")}
                </button>
              )}
            </div>
          )}

          <form className="bot-composer" onSubmit={handleSubmit}>
            <label className="sr-only" htmlFor="bot-message-input">{t("bot.chat.input_label")}</label>
            <textarea
              id="bot-message-input"
              value={input}
              onChange={(event) => updateConversation(selectedProvider, { input: event.target.value })}
              onKeyDown={handleInputKeyDown}
              placeholder={t("bot.chat.placeholder")}
              rows={2}
              maxLength={MAX_INPUT_CHARACTERS}
              disabled={sending || !chatReady}
            />
            <button
              type="submit"
              className="btn-journal-primary small"
              disabled={sending || !chatReady || !input.trim()}
            >
              {sending ? t("bot.chat.sending") : t("bot.chat.send")}
            </button>
          </form>
          <div className="bot-composer-hint">{t("bot.chat.hint")}</div>
        </section>

        <aside className="bot-sidebar">
          <section className="bot-status-panel bot-panel" data-panel="status" aria-labelledby="bot-status-title">
            <div className="bot-panel-heading">
              <h2 id="bot-status-title">{t("bot.status.title")}</h2>
              <button
                type="button"
                className="btn-journal-ghost small"
                onClick={() => { void refreshStatus(); }}
                disabled={statusLoading}
              >
                {t("bot.refresh")}
              </button>
            </div>

            {statusLoading && !status && <div className="fits-loading">{t("bot.status.loading")}</div>}
            {statusError && (
              <div className="error-banner bot-inline-error" role="alert">{statusError}</div>
            )}
            {signInRequired && <a className="btn-journal-ghost small" href="/auth">{t("bot.sign_in")}</a>}
            {!statusError && triggerUnavailableReason && (
              <div className="error-banner bot-inline-error" role="alert">{triggerUnavailableReason}</div>
            )}
            {status && !statusError && (
              <div className="j-side-block bot-status-block" aria-live="polite">
                <div className="timeline bot-connections">
                  <div className="tl-row">
                    <span className={`tl-dot ${status.bot_online ? "ok" : "idle"}`} />
                    <span>{t("bot.status.bot")}</span>
                    <em>{status.bot_online ? t("bot.status.online") : t("bot.status.offline")}</em>
                  </div>
                  <div className="tl-row">
                    <span className="tl-dot ok" />
                    <span>{t("bot.status.model")}</span>
                    <em>{displayModel(status.model, t) || t("bot.status.none")}</em>
                  </div>
                  <div className="tl-row">
                    <span className={`tl-dot ${running ? "run" : "ok"}`} />
                    <span>{t("bot.status.research")}</span>
                    <em>{translatedStatusLabel(status, t)}</em>
                  </div>
                </div>

                <div className="bot-status-rows">
                  <div className="row"><span className="k">{t("bot.status.week")}</span><span className="v">{status.week_id}</span></div>
                  <div className="row"><span className="k">{t("bot.status.primary_schedule")}</span><span className="v">{status.schedule_primary ? safeDisplayText(status.schedule_primary) : t("bot.status.none")}</span></div>
                  <div className="row"><span className="k">{t("bot.status.recovery_schedule")}</span><span className="v">{status.schedule_recovery ? safeDisplayText(status.schedule_recovery) : t("bot.status.none")}</span></div>
                  <div className="row"><span className="k">{t("bot.status.llm_calls")}</span><span className="v">{status.llm_calls_used}/{status.llm_calls_limit}</span></div>
                  <div className="row"><span className="k">{t("bot.status.executed")}</span><span className="v">{status.executed_success}</span></div>
                  <div className="row"><span className="k">{t("bot.status.review")}</span><span className="v">{status.needs_review}</span></div>
                  <div className="row"><span className="k">{t("bot.status.notification")}</span><span className="v">{status.notification_status || t("bot.status.none")}</span></div>
                </div>
              </div>
            )}
          </section>

          <section className="bot-report-panel bot-panel" data-panel="report" aria-labelledby="bot-report-title">
            <div className="bot-panel-heading">
              <h2 id="bot-report-title">{t("bot.report.title")}</h2>
              <button
                type="button"
                className="btn-journal-ghost small"
                onClick={() => { void refreshReport(); }}
                disabled={reportLoading}
              >
                {t("bot.refresh")}
              </button>
            </div>

            {reportLoading && !report && <div className="fits-loading">{t("bot.report.loading")}</div>}
            {reportError && (
              <div className="error-banner bot-inline-error" role="alert">{reportError}</div>
            )}
            {!reportLoading && !report && !reportError && (
              <div className="fits-hint bot-report-empty">
                <strong>{t("bot.report.empty_title")}</strong>
                <p>{t("bot.report.empty_body")}</p>
              </div>
            )}
            {report && (
              <article className="bot-report">
                <div className="bot-report-meta">
                  <strong>{safeDisplayText(report.report_name)}</strong>
                  <span>{formatTimestamp(report.updated_at, lang)}</span>
                </div>
                {report.truncated && (
                  <div className="abstract bot-report-truncated">{t("bot.report.truncated")}</div>
                )}
                <div className="bot-report-markdown">
                  <MarkdownText content={reportMarkdown} />
                </div>
              </article>
            )}
          </section>
        </aside>
      </div>
    </div>
  );
}

export default function BotPage() {
  const { t } = useI18n();
  const { user, loading } = useAuth();
  if (BOT_CONSOLE_ENABLED && !loading && user) return <BotConsole key={user.id} />;

  return (
    <div className="journal-page bot-page">
      <header className="page-head">
        <div>
          <div className="hero-eyebrow">{t("bot.eyebrow")}</div>
          <h1>{t("bot.title")}</h1>
          <p className="page-sub">{t("bot.subtitle")}</p>
        </div>
      </header>
      {BOT_CONSOLE_ENABLED
        ? <div className="abstract bot-disabled-notice" role={loading ? "status" : "alert"}>
          {loading ? t("common.loading") : <>
            <p>{t("bot.error.authentication_required")}</p>
            <a className="btn-journal-ghost small" href="/auth">{t("bot.sign_in")}</a>
          </>}
        </div>
        : <div className="abstract bot-disabled-notice" role="status">
          <strong>{t("bot.disabled_title")}</strong>{" "}{t("bot.disabled_body")}
        </div>}
    </div>
  );
}
