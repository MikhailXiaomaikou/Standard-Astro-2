// Message conversion shared by session APIs, local history, and read-only replay.
// Runtime-only state stays separate from the persisted message contract.
import type { ChatAction, PersistedChatMessage } from "../../api/client";

export interface ThinkingStep {
  kind: "agent_text" | "tool_call" | "tool_progress" | "tool_result" | "status" | "tools_disabled" | "workflow_budget" | "workflow_checkpoint";
  agent?: string;
  tool?: string;
  text?: string;
  input?: unknown;
  stage?: string;
  result?: unknown;
  mode?: string;
  cacheRefs?: string[];
  disabled?: string[];
  iteration?: number;
  maxIterations?: number;
}

export interface DisplayMessage extends PersistedChatMessage {
  id: string;
  role: "user" | "assistant";
  actions?: ChatAction[];
  actionResults?: Map<number, Record<string, unknown>>;
  // Local history retains the pending marker so refresh can recover a reply.
  _pending?: { started_at: number };
  // Live UI state is not part of a saved server session.
  _thinking?: ThinkingStep[];
  _abstention?: {
    failed_tools?: string;
    empty_tools?: string;
    rationale?: string;
    suggested_next_step?: string;
    reason?: string;
  };
  _action_hint?: "new_chat";
}

export interface StoredMessage extends PersistedChatMessage {
  id: string;
  role: "user" | "assistant";
  actions?: ChatAction[];
  actionResults?: [number, Record<string, unknown>][];
  _pending?: { started_at: number };
}

export function isChatAction(raw: unknown): raw is ChatAction {
  return raw !== null
    && typeof raw === "object"
    && typeof (raw as { action?: unknown }).action === "string";
}

/** Discard malformed tool cards without changing the tool-result payload. */
export function validateActions(raw: unknown): ChatAction[] {
  if (!Array.isArray(raw)) return [];
  return raw.filter(isChatAction);
}

/** One evidence-preserving decoder for saved session messages. */
export function deserializeDisplayMessage(raw: PersistedChatMessage | Record<string, unknown>): DisplayMessage {
  const actions = validateActions(raw.actions);
  return {
    id: typeof raw.id === "string" && raw.id ? raw.id : crypto.randomUUID(),
    role: raw.role === "assistant" ? "assistant" : "user",
    content: typeof raw.content === "string" ? raw.content : String(raw.content ?? ""),
    actions: actions.length > 0 ? actions : undefined,
    _validation: raw._validation && typeof raw._validation === "object"
      ? raw._validation as DisplayMessage["_validation"]
      : undefined,
    _truncated: typeof raw._truncated === "boolean" ? raw._truncated : undefined,
    ...(typeof raw._turn_id === "string" && raw._turn_id ? { _turn_id: raw._turn_id } : {}),
    ...(raw._interrupted === true ? { _interrupted: true } : {}),
  };
}

/** Keep saved evidence attached without exporting local UI state. */
export function serializeDisplayMessage(message: DisplayMessage): PersistedChatMessage {
  return {
    role: message.role,
    content: message.content,
    actions: message.actions,
    _validation: message._validation,
    _truncated: message._truncated,
    // Optional markers are omitted when unset so older messages keep their stored shape.
    ...(message._turn_id ? { _turn_id: message._turn_id } : {}),
    ...(message._interrupted ? { _interrupted: true } : {}),
  };
}
