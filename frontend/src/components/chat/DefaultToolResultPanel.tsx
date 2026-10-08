// Fallback renderer for tool results whose toolName does not match any of
// the specialised panel routes in ChatPage.AutoToolResult. Replaces a
// previous bare ``<pre>`` JSON dump that gave users no signal about what
// they were looking at (no header, no status, no actionable next step).
//
// Triggers in two situations:
// 1. Backend ships a new tool the frontend hasn't routed yet — without
//    this, the result silently rendered as 500 chars of JSON.
// 2. A tool returns an unexpected payload shape that the specialised
//    panel's gate can't recognise (e.g. analysis_status not in the
//    whitelist after backend domain changes).
//
// Keep this card visually consistent with the other chat/* panels:
// header chip + brief context + collapsible payload.

import type { CSSProperties } from "react";

interface DefaultToolResultPanelProps {
  toolName: string;
  result: Record<string, unknown>;
}

function statusTone(status: string): { color: string; bg: string; border: string } {
  const key = status.toUpperCase();
  if (key === "COMPLETED" || key === "READY") {
    return { color: "var(--ok)", bg: "color-mix(in srgb, var(--ok) 10%, transparent)", border: "color-mix(in srgb, var(--ok) 45%, transparent)" };
  }
  if (key === "FAILED" || key === "ERROR") {
    return { color: "var(--danger)", bg: "color-mix(in srgb, var(--danger) 10%, transparent)", border: "color-mix(in srgb, var(--danger) 45%, transparent)" };
  }
  if (key === "PARTIAL" || key === "EMPTY" || key === "UNAVAILABLE" || key === "EXPLORATORY") {
    return { color: "var(--warn)", bg: "color-mix(in srgb, var(--warn) 13%, transparent)", border: "color-mix(in srgb, var(--warn) 45%, transparent)" };
  }
  return { color: "var(--color-text-tertiary)", bg: "color-mix(in srgb, var(--text) 8%, transparent)", border: "var(--color-border)" };
}

const PRE_STYLE: CSSProperties = {
  margin: 0,
  padding: 8,
  background: "color-mix(in srgb, var(--text) 4%, transparent)",
  borderRadius: 4,
  fontSize: "0.7rem",
  maxHeight: 280,
  overflow: "auto",
  whiteSpace: "pre-wrap",
  wordBreak: "break-word",
  color: "var(--color-text-secondary)",
};

export default function DefaultToolResultPanel({ toolName, result }: DefaultToolResultPanelProps) {
  const status = String(result.__tool_status__ || result.analysis_status || "").toUpperCase();
  const tone = statusTone(status);
  const message = typeof result.__message_to_model__ === "string"
    ? result.__message_to_model__
    : typeof result.user_facing_message === "string"
      ? result.user_facing_message
      : "";
  const error = typeof result.error === "string" ? result.error : "";
  const warnings = Array.isArray(result.warnings)
    ? result.warnings.filter((w): w is string => typeof w === "string")
    : [];

  let prettyJson = "";
  try {
    prettyJson = JSON.stringify(result, null, 2);
  } catch {
    prettyJson = String(result);
  }
  // Hard-cap to keep the DOM cheap; users can still copy/paste the visible portion.
  const truncated = prettyJson.length > 12000;
  const previewJson = truncated ? prettyJson.slice(0, 12000) + "\n… (truncated)" : prettyJson;

  return (
    <div style={{ fontSize: "0.78rem", color: "var(--color-text-secondary)", lineHeight: 1.45 }}>
      <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap", marginBottom: 8 }}>
        <strong style={{ color: "var(--color-text-primary)" }}>{toolName}</strong>
        {status ? (
          <span
            style={{
              color: tone.color,
              background: tone.bg,
              border: `1px solid ${tone.border}`,
              borderRadius: 4,
              padding: "1px 6px",
              fontSize: "0.7rem",
              fontWeight: 600,
            }}
          >
            {status}
          </span>
        ) : null}
        <span style={{ fontSize: "0.7rem", color: "var(--color-text-tertiary)" }}>
          (no dedicated view for this tool yet — showing raw payload)
        </span>
      </div>

      {error ? (
        <div style={{ color: "var(--danger)", marginBottom: 6 }}>{error}</div>
      ) : null}

      {message ? (
        <div style={{ marginBottom: 6, color: "var(--color-text-secondary)" }}>{message}</div>
      ) : null}

      {warnings.length > 0 ? (
        <ul style={{ margin: "0 0 8px 18px", padding: 0, color: "var(--warn)" }}>
          {warnings.slice(0, 4).map((w) => (
            <li key={w}>⚠ {w}</li>
          ))}
        </ul>
      ) : null}

      <details>
        <summary style={{ cursor: "pointer", color: "var(--color-text-tertiary)", fontSize: "0.72rem" }}>
          Show raw payload ({prettyJson.length.toLocaleString()} chars)
        </summary>
        <pre style={PRE_STYLE}>{previewJson}</pre>
      </details>
    </div>
  );
}
