// Chat message list: user/assistant bubbles, live thinking timeline,
// abstention cards, retry CTA, action cards, and the loading dots.
// JSX moved verbatim from ChatPage.tsx; all state stays in ChatPage.
import type { MouseEvent, RefObject } from "react";
import type { ChatAction } from "../../api/client";
import MarkdownText from "../../components/chat/MarkdownText";
import ErrorBoundary from "../../components/ErrorBoundary";
import { EvidenceReceiptCards } from "../../components/chat/EvidenceReceiptCard";
import ResearchStepsCard, { isResearchTurn } from "../../components/chat/ResearchStepsCard";
import type { ConversationProvenance } from "../../hooks/useConversationProvenance";
import { useI18n } from "../../i18n";
import { ActionCard, ToolTurnSummary, VisibleResearchDiagnostics, VisibleResearchReport } from "./ActionCard";
import { HonestAbstentionCard } from "./ChatPanels";
import { ValidationBadge } from "./ValidationBadge";
import type { DisplayMessage } from "./chatStorage";
import type { ToastState } from "./chatHelpers";

// Shown in place of a message whose stored data made its body throw while
// rendering. The text stays readable; nothing about its validation or tool
// evidence is claimed.
function UnrenderableMessage({ content }: { content: unknown }) {
  const { t } = useI18n();
  return (
    <div className="chat-message-body">
      <div className="chat-message-content">
        <p role="alert" className="chat-reply-interrupted">⚠ {t("chat.card.message_render_failed")}</p>
        {typeof content === "string" && content
          ? content.split("\n").map((line, i) => <p key={i}>{line || "\u00A0"}</p>)
          : null}
      </div>
    </div>
  );
}

export function ChatMessageList({
  messages,
  loading,
  executingActions,
  conversationProvenance,
  messagesEndRef,
  setInput,
  showToast,
  handleSend,
  handleNewChat,
  handleExecuteAction,
}: {
  messages: DisplayMessage[];
  loading: boolean;
  executingActions: Set<string>;
  conversationProvenance: ConversationProvenance;
  messagesEndRef: RefObject<HTMLDivElement | null>;
  setInput: (value: string) => void;
  showToast: (message: string, tone?: ToastState["tone"]) => void;
  handleSend: (overrideText?: string, retryPendingId?: string) => Promise<void>;
  handleNewChat: (event?: MouseEvent<HTMLAnchorElement | HTMLButtonElement>) => void;
  handleExecuteAction: (msgId: string, actionIndex: number, action: ChatAction) => Promise<void>;
}) {
  const { t } = useI18n();

  return (
    <>
        {messages.map((msg) => (
          <div key={msg.id} className={`chat-message ${msg.role}`}>
            <div className="chat-message-avatar">
              {msg.role === "user" ? "U" : "AI"}
            </div>
            {/* One malformed stored message must not unwind to the route
                boundary and replace the whole conversation. */}
            <ErrorBoundary resetKey={msg} fallback={() => <UnrenderableMessage content={msg.content} />}>
            <div className="chat-message-body">
              <div className="chat-message-content">
                {msg._pending ? (
                  <div>
                    <em style={{ opacity: 0.7 }} aria-live="polite">
                      {/* E2.4: three-state banner.  (a) still receiving
                          events ⇒ "Thinking"; (b) old marker with no
                          events ever seen ⇒ "interrupted" (true error);
                          (c) fresh marker with no events yet ⇒
                          "Reconnecting" (likely just reloaded during
                          stream).  Previously a false "interrupted"
                          flashed whenever the page remounted during a
                          healthy stream. */}
                      {msg._thinking && msg._thinking.length > 0
                        ? t("chat.ui.thinking")
                        // eslint-disable-next-line react-hooks/purity -- pre-split behavior kept verbatim: ChatPage.tsx used Date.now() here; the old god component was too complex for this lint pass to analyze, so the call was never flagged.
                        : Date.now() - msg._pending.started_at > 60_000
                          ? t("chat.ui.interrupted")
                          : t("chat.ui.reconnecting")}
                    </em>
                    <ToolTurnSummary actions={msg.actions} live />
                    {msg._thinking && msg._thinking.length > 0 && (
                      <ul className="chat-thinking-timeline" style={{
                        listStyle: "none",
                        padding: 0,
                        margin: "8px 0 0 0",
                        fontSize: "0.85em",
                        opacity: 0.85,
                      }}>
                        {msg._thinking.map((step, i) => (
                          <li key={i} style={{ padding: "3px 0", borderLeft: "2px solid var(--line-strong)", paddingLeft: 8, marginBottom: 2 }}>
                            {step.kind === "agent_text" && (
                              <span>💭 {step.text}</span>
                            )}
                            {step.kind === "status" && (
                              <span>
                                ⏳ <span style={{ color: "var(--text-2)" }}>{step.text}</span>
                              </span>
                            )}
                            {step.kind === "tool_call" && (
                              <span>
                                🔧 <strong>{step.tool}</strong>
                                {step.iteration && step.maxIterations ? (
                                  <code style={{ marginLeft: 6, fontSize: "0.85em", color: "var(--text-3)" }}>
                                    {step.iteration}/{step.maxIterations}
                                  </code>
                                ) : null}
                                {step.input && typeof step.input === "object" ? (
                                  <code style={{ marginLeft: 6, fontSize: "0.9em", color: "var(--text-3)" }}>
                                    {JSON.stringify(step.input).slice(0, 140)}
                                  </code>
                                ) : null}
                              </span>
                            )}
                            {step.kind === "tool_progress" && (
                              <span>
                                ↻ <strong>{step.tool}</strong>
                                <span style={{ marginLeft: 6, color: "var(--text-2)" }}>
                                  {step.text}
                                </span>
                                {step.stage ? (
                                  <code style={{ marginLeft: 6, fontSize: "0.85em", color: "var(--text-3)" }}>
                                    {step.stage}
                                  </code>
                                ) : null}
                              </span>
                            )}
                            {step.kind === "tool_result" && (
                              <span>
                                ✓ <strong>{step.tool}</strong>
                                {(() => {
                                  const r = step.result as { error?: string } | null;
                                  return r && typeof r === "object" && "error" in r && r.error
                                    ? <em style={{ color: "var(--danger)", marginLeft: 6 }}>{String(r.error).slice(0, 120)}</em>
                                    : <span style={{ marginLeft: 6, color: "var(--ok)" }}>{t("chat.ui.done")}</span>;
                                })()}
                              </span>
                            )}
                            {step.kind === "workflow_budget" && (
                              <span>
                                <strong>{t("chat.ui.budget")}</strong>
                                <span style={{ marginLeft: 6, color: "var(--text-2)" }}>{step.text}</span>
                              </span>
                            )}
                            {step.kind === "workflow_checkpoint" && (
                              <span>
                                <strong>{t("chat.ui.checkpoint")}</strong>
                                <span style={{ marginLeft: 6, color: "var(--text-2)" }}>{step.text}</span>
                                {step.cacheRefs && step.cacheRefs.length > 0 ? (
                                  <code style={{ marginLeft: 6, fontSize: "0.85em", color: "var(--text-3)" }}>
                                    {step.cacheRefs.join(", ")}
                                  </code>
                                ) : null}
                              </span>
                            )}
                            {step.kind === "tools_disabled" && step.disabled && step.disabled.length > 0 && (
                              <span style={{ color: "var(--warn)" }}>
                                🚫 <strong>{t("chat.ui.disabled_tools")}</strong>{" "}
                                <code>{step.disabled.join(", ")}</code>
                                <em style={{ marginLeft: 6, fontSize: "0.85em", color: "var(--warn)" }}>
                                  {t("chat.ui.disabled_reason")}
                                </em>
                              </span>
                            )}
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                ) : msg.role === "assistant" ? (
                  msg._abstention ? (
                    <>
                      {/* Honest abstention is useful only if the user can
                          see what was attempted first. The backend already
                          preserves auto-executed tool results in actions;
                          keep the same turn summary visible here instead
                          of showing a context-free failure card. */}
                      <ToolTurnSummary actions={msg.actions} />
                      {msg.actions && msg.actions.length > 0 && (
                        <div
                          className="chat-abstention-process-note"
                          style={{
                            margin: "0.45rem 0",
                            padding: "0.55rem 0.7rem",
                            border: "1px solid color-mix(in srgb, var(--warn) 45%, transparent)",
                            borderRadius: 6,
                            background: "var(--warn-soft)",
                            color: "var(--warn)",
                            fontSize: "0.85rem",
                          }}
                        >
                          <strong>{t("chat.ui.attempted_process")}</strong>{" "}
                          {t("chat.ui.tool_attempts").replace("{count}", String(msg.actions.length))}
                        </div>
                      )}
                      <HonestAbstentionCard
                        abstention={msg._abstention}
                        onRetry={(suggestion) => { setInput(suggestion); }}
                      />
                    </>
                  ) : (
                    <>
                      {/* F3.3: ⚠ preamble when any auto-executed tool failed
                          or returned empty, even if the prose passed the
                          claim gate.  Keeps the validation signal visible. */}
                      <ToolTurnSummary actions={msg.actions} />
                      <MarkdownText content={msg.content} />
                      {/* R11-NEW-1: CTA specific to payload_too_large errors —
                          one click to start a fresh chat and clear the current session history. */}
                      {msg._action_hint === "new_chat" && (
                        <button
                          className="btn-primary btn-small"
                          style={{ marginTop: 10 }}
                          onClick={handleNewChat}
                        >
                          🔄 {t("chat.new_chat")}
                        </button>
                      )}
                    </>
                  )
                ) : (
                  msg.content.split("\n").map((line, i) => (
                    <p key={i}>{line || "\u00A0"}</p>
                  ))
                )}
                {/* 2026-07-03 honesty surfacing: per-reply validation badge.
                    Old messages without _validation render nothing here. */}
                {msg.role === "assistant" && !msg._pending && (
                  <>
                    <EvidenceReceiptCards receipts={msg._validation?.evidence_receipts} />
                    <ValidationBadge summary={msg._validation} truncated={msg._truncated} />
                  </>
                )}
                {msg.role === "assistant" && !msg._pending && msg._interrupted && (
                  <p className="chat-reply-interrupted" role="note">⚠ {t("chat.ui.reply_interrupted")}</p>
                )}
                {/* eslint-disable-next-line react-hooks/purity -- pre-split behavior kept verbatim: ChatPage.tsx used Date.now() here; the old god component was too complex for this lint pass to analyze, so the call was never flagged. */}
                {msg._pending && Date.now() - msg._pending.started_at > 60_000 && (
                  <button
                    className="btn-secondary btn-small"
                    style={{ marginTop: 8 }}
                    onClick={() => {
                      // The shared send entry checks readiness before updating
                      // this marker. Keep all earlier results and figures.
                      const priorUser = messages
                        .slice(0, messages.indexOf(msg))
                        .reverse()
                        .find((m) => m.role === "user");
                      if (!priorUser) return;
                      void handleSend(priorUser.content, msg.id);
                    }}
                  >
                    {t("chat.ui.retry")}
                  </button>
                )}
              </div>
              {msg.actions && msg.actions.length > 0 && (
                <div className="chat-actions-list">
                  {isResearchTurn(msg.actions) ? (
                    <>
                      <ResearchStepsCard actions={msg.actions} />
                      <VisibleResearchDiagnostics
                        actions={msg.actions}
                        actionResults={msg.actionResults}
                      />
                      <VisibleResearchReport
                        actions={msg.actions}
                        actionResults={msg.actionResults}
                      />
                    </>
                  ) : (
                    <span className="chat-actions-label">
                      {t("chat.ui.suggested_actions")}
                    </span>
                  )}
                  {(() => {
                    const cards = msg.actions!.map((action, idx) => (
                      <ActionCard
                        key={idx}
                        action={action}
                        index={idx}
                        result={msg.actionResults?.get(idx)}
                        executing={executingActions.has(
                          `${msg.id}-${idx}`
                        )}
                        conversationProvenance={conversationProvenance}
                        onCopyAcknowledgement={() => showToast(t("chat.ui.copied"), "success")}
                        onExecute={(i, a) =>
                          handleExecuteAction(msg.id, i, a)
                        }
                      />
                    ));
                    // Research turns: fold the raw tool cards behind a collapsed
                    // disclosure so the clean step card leads, audit trail stays.
                    return isResearchTurn(msg.actions) ? (
                      <details className="chat-raw-actions">
                        <summary style={{ cursor: "pointer", color: "var(--text-3)", fontSize: 12, margin: "4px 0" }}>
                          {t("chat.ui.raw_cards").replace("{count}", String(msg.actions!.length))}
                        </summary>
                        {cards}
                      </details>
                    ) : (
                      cards
                    );
                  })()}
                </div>
              )}
            </div>
            </ErrorBoundary>
          </div>
        ))}

        {/* Always mounted, so assistive technology announces the change when a
            reply starts being generated. */}
        <div className="chat-sr-only" data-chat-status aria-live="polite">
          {loading ? t("chat.ui.thinking") : ""}
        </div>
        {loading && (
          <div className="chat-message assistant">
            <div className="chat-message-avatar">AI</div>
            <div className="chat-message-body">
              <div className="chat-loading" aria-hidden="true">
                <span className="chat-loading-dot" />
                <span className="chat-loading-dot" />
                <span className="chat-loading-dot" />
              </div>
            </div>
          </div>
        )}

        <div ref={messagesEndRef} />
    </>
  );
}
