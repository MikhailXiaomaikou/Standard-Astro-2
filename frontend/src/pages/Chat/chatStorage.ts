// Scoped localStorage persistence and quota-aware tool-result pruning.
import type { ChatAction, ChatSessionSummary, PersistedChatMessage } from "../../api/client";
import {
  deserializeDisplayMessage,
  isChatAction,
  serializeDisplayMessage,
  type DisplayMessage,
  type StoredMessage,
} from "./chatMessages";

export type { DisplayMessage, StoredMessage, ThinkingStep } from "./chatMessages";

const ANON_CHAT_SCOPE = "anon";
const CHAT_HISTORY_STORAGE_KEY = "astro_chat_history";
export const CHAT_DRAFT_STORAGE_KEY = "astro_chat_draft";
export const CHAT_AUTOSAVE_DRAFT_STORAGE_KEY = "astro_chat_autosave_draft";
export const CURRENT_CHAT_SESSION_STORAGE_KEY = "astro_current_chat_session_id";
const LOCAL_CHAT_SESSIONS_STORAGE_KEY = "astro_local_chat_sessions";

type ChatStorageUser = { id?: string | null } | null | undefined;

export function chatStorageScope(user: ChatStorageUser): string {
  const id = String(user?.id || "").trim();
  return id ? `user:${id}` : ANON_CHAT_SCOPE;
}

export function scopedChatStorageKey(baseKey: string, scope: string): string {
  return `${baseKey}:${scope}`;
}

export function clearFreshChatStorage(scope: string): void {
  const exactKeys = new Set([
    scopedChatStorageKey(CHAT_HISTORY_STORAGE_KEY, scope),
    scopedChatStorageKey(CHAT_AUTOSAVE_DRAFT_STORAGE_KEY, scope),
    scopedChatStorageKey(CURRENT_CHAT_SESSION_STORAGE_KEY, scope),
    CHAT_HISTORY_STORAGE_KEY,
    CHAT_AUTOSAVE_DRAFT_STORAGE_KEY,
    CURRENT_CHAT_SESSION_STORAGE_KEY,
  ]);
  for (let i = localStorage.length - 1; i >= 0; i -= 1) {
    const key = localStorage.key(i);
    if (!key) continue;
    if (
      exactKeys.has(key)
      || key.startsWith(`${CHAT_HISTORY_STORAGE_KEY}:`)
      || key.startsWith(`${CHAT_AUTOSAVE_DRAFT_STORAGE_KEY}:`)
      || key.startsWith(`${CURRENT_CHAT_SESSION_STORAGE_KEY}:`)
    ) {
      localStorage.removeItem(key);
    }
  }
}

export function loadChatHistory(scope: string): DisplayMessage[] {
  try {
    const raw = localStorage.getItem(scopedChatStorageKey(CHAT_HISTORY_STORAGE_KEY, scope));
    if (!raw) return [];
    const stored = JSON.parse(raw) as StoredMessage[];
    return stored.map((m) => {
      const message = deserializeDisplayMessage(m);
      let actionResults = m.actionResults ? new Map(m.actionResults) : new Map();
      if (Array.isArray(m.actions) && (message.actions?.length ?? 0) !== m.actions.length) {
        // Results use action positions; filtering cards must move their results too.
        const storedResults = actionResults;
        actionResults = new Map();
        let actionIndex = 0;
        m.actions.forEach((action, storedIndex) => {
          if (!isChatAction(action)) return;
          const result = storedResults.get(storedIndex);
          if (result !== undefined) actionResults.set(actionIndex, result);
          actionIndex += 1;
        });
      }
      return { ...m, ...message, actionResults };
    });
  } catch {
    return [];
  }
}

// Soft cap for serialized chat history (localStorage limit is typically 5 MB).
// When we cross this threshold we prune in two passes: first strip the heavy
// `tool_result` blobs off the oldest messages, then drop entire oldest
// messages if we still overflow.  Keeps user-visible text + action names.
const CHAT_HISTORY_SOFT_CAP_BYTES = 4 * 1024 * 1024;

function serializeStored(messages: DisplayMessage[]): StoredMessage[] {
  return messages.map((m) => ({
    id: m.id,
    ...serializeDisplayMessage(m),
    role: m.role,
    // _pruneToolResults mutates tool_result objects in place (delete heavy
    // fields, replace figures with a marker).  Clone the actions array and
    // each action's tool_result so the pruner never touches the live React
    // state objects we are still rendering — otherwise an over-cap save
    // would blank out tool cards mid-session.
    actions: m.actions?.map((a) => {
      const rec = a as Record<string, unknown>;
      const tr = rec.tool_result;
      if (tr && typeof tr === "object") {
        return { ...rec, tool_result: { ...(tr as Record<string, unknown>) } } as unknown as ChatAction;
      }
      return { ...rec } as unknown as ChatAction;
    }),
    actionResults: m.actionResults ? Array.from(m.actionResults.entries()) : undefined,
    _pending: m._pending,
  }));
}

// Heavy non-figure fields we strip first under memory pressure.  Figures
// are the USER-VISIBLE product of run_python and must not be stripped
// until absolutely necessary (the reviewer found plots vanishing from
// history on reload — they were collateral damage of this pruner).
const _STRIP_ORDER: string[][] = [
  // Pass A: strip the heaviest non-user-visible fields.  These are
  // assistant-facing caches (e.g. full ADQL rows, verbose variable
  // reprs) that the AI can re-fetch via get_cached_results.
  ["rows", "data", "raw_data", "results", "traceback"],
  // Pass B: trim variables (can carry large ndarray reprs even after
  // our sandbox-side _safe_var_repr cap).
  ["variables", "variable_types"],
  // Pass C: stdout (usually small, but can be 50 KB).
  ["stdout"],
  // Pass D: figures — LAST resort.  We replace the array with a marker
  // dict {__figures_offloaded__: N} so the UI can render a
  // "N figures were offloaded to save space" placeholder + trigger a
  // server rehydrate via getChatSession.
  ["figures"],
];

// What a tool card needs to classify a result as failed, unavailable,
// empty, partial, synthetic or withheld. These survive every pruning tier:
// a result whose payload was offloaded must still not reload as a normal
// successful card.
const _STATUS_MARKER_KEYS = [
  "__tool_status__",
  "analysis_status",
  "data_origin",
  "success",
  "error",
  "error_class",
  "chain_tier",
  "publication_ready",
  "text_release",
  "__do_not_claim__",
  "__message_to_model__",
] as const;
const _STATUS_MARKER_TEXT_CAP = 500;

function _offloadedPlaceholder(result: Record<string, unknown>): Record<string, unknown> {
  const placeholder: Record<string, unknown> = { __offloaded__: true };
  for (const key of _STATUS_MARKER_KEYS) {
    const value = result[key];
    if (typeof value === "string") {
      placeholder[key] = value.length > _STATUS_MARKER_TEXT_CAP ? `${value.slice(0, _STATUS_MARKER_TEXT_CAP)}…` : value;
    } else if (typeof value === "boolean") {
      placeholder[key] = value;
    }
  }
  return placeholder;
}

function _pruneToolResults(stored: StoredMessage[]): boolean {
  // Walk from oldest to newest; strip the heaviest field from the first
  // un-pruned tool_result we find. Returns true if anything was changed.
  // New order: strip non-figure fields FIRST; figures only as last resort.
  // This fixes the reviewer-reported regression where every tool_result
  // (including its figures) was collapsed to {__offloaded__: true} on the
  // first pruning pass, losing user-visible plots on page reload.
  for (const keySet of _STRIP_ORDER) {
    for (let i = 0; i < stored.length; i++) {
      const actions = stored[i].actions;
      if (!actions) continue;
      for (const action of actions) {
        const tr = (action as { tool_result?: unknown }).tool_result;
        if (!tr || typeof tr !== "object") continue;
        const trObj = tr as Record<string, unknown>;
        if (trObj.__offloaded__) continue;  // already fully offloaded
        let changed = false;
        for (const key of keySet) {
          if (key in trObj) {
            if (key === "figures" && Array.isArray(trObj[key])) {
              const n = (trObj[key] as unknown[]).length;
              if (n > 0) {
                trObj.__figures_offloaded__ = n;
                trObj.figures = [];
                changed = true;
              }
            } else if (trObj[key] !== undefined) {
              delete trObj[key];
              // Mark that a heavy non-figure field was offloaded so the
              // boot-time server rehydrate fires (it gates on __offloaded__
              // / __figures_offloaded__ / __fields_offloaded__).  Without
              // this marker, rows/data/results stripped here would render as
              // empty after reload and never be refetched from the server.
              trObj.__fields_offloaded__ = true;
              changed = true;
            }
          }
        }
        if (changed) return true;
      }
    }
  }
  // Final fallback: nothing left to strip selectively — collapse the whole
  // result, keeping only its status markers.
  for (let i = 0; i < stored.length; i++) {
    const actions = stored[i].actions;
    if (!actions) continue;
    for (const action of actions) {
      const tr = (action as { tool_result?: unknown }).tool_result;
      if (tr && typeof tr === "object" && !(tr as { __offloaded__?: true }).__offloaded__) {
        (action as { tool_result?: unknown }).tool_result = _offloadedPlaceholder(tr as Record<string, unknown>);
        return true;
      }
    }
  }
  return false;
}

export function safeSetChatHistory(messages: DisplayMessage[], scope: string): { written: boolean; droppedMessages: number } {
  let stored = serializeStored(messages);
  let payload = JSON.stringify(stored);
  let droppedMessages = 0;
  const storageKey = scopedChatStorageKey(CHAT_HISTORY_STORAGE_KEY, scope);

  // Pass 1: if over cap, strip heavy tool_result payloads oldest-first.
  while (payload.length > CHAT_HISTORY_SOFT_CAP_BYTES && _pruneToolResults(stored)) {
    payload = JSON.stringify(stored);
  }
  // Pass 2: if still over, drop oldest messages entirely.
  while (payload.length > CHAT_HISTORY_SOFT_CAP_BYTES && stored.length > 2) {
    stored.shift();
    droppedMessages++;
    payload = JSON.stringify(stored);
  }

  try {
    localStorage.setItem(storageKey, payload);
    localStorage.removeItem(CHAT_HISTORY_STORAGE_KEY);
    return { written: true, droppedMessages };
  } catch {
    // QuotaExceededError — fall back to keeping only the last 20 messages
    // with tool_results stripped.
    try {
      stored = serializeStored(messages.slice(-20));
      while (_pruneToolResults(stored)) {
        /* strip all tool results */
      }
      localStorage.setItem(storageKey, JSON.stringify(stored));
      localStorage.removeItem(CHAT_HISTORY_STORAGE_KEY);
      return { written: true, droppedMessages: Math.max(droppedMessages, messages.length - 20) };
    } catch {
      return { written: false, droppedMessages };
    }
  }
}

export function saveChatHistory(messages: DisplayMessage[], scope: string): void {
  safeSetChatHistory(messages, scope);
}

export interface LocalChatSession {
  id: string;
  title: string;
  updated_at: string;
  message_count: number;
  messages: PersistedChatMessage[];
}

function localChatSessionsKey(scope: string): string {
  return scopedChatStorageKey(LOCAL_CHAT_SESSIONS_STORAGE_KEY, scope);
}

function readLocalChatSessions(scope: string): LocalChatSession[] {
  try {
    const raw = localStorage.getItem(localChatSessionsKey(scope));
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

function writeLocalChatSessions(sessions: LocalChatSession[], scope: string): boolean {
  try {
    localStorage.setItem(localChatSessionsKey(scope), JSON.stringify(sessions));
    localStorage.removeItem(LOCAL_CHAT_SESSIONS_STORAGE_KEY);
    return true;
  } catch {
    // Storage is full or unavailable; the caller reports that nothing was saved.
    return false;
  }
}

export function summarizeLocalSessions(scope: string): ChatSessionSummary[] {
  return readLocalChatSessions(scope).map(({ id, title, message_count, updated_at }) => ({
    id,
    title,
    message_count,
    updated_at,
  }));
}

export function saveLocalChatSession(
  messages: PersistedChatMessage[],
  scope: string,
  sessionId?: string | null,
): { id: string; written: boolean } {
  const sessions = readLocalChatSessions(scope);
  const id = sessionId || crypto.randomUUID();
  const title = messages.find((m) => m.role === "user")?.content.slice(0, 60) || "New Chat";
  const updated_at = new Date().toISOString();
  const session: LocalChatSession = {
    id,
    title,
    updated_at,
    message_count: messages.length,
    messages,
  };
  const next = [session, ...sessions.filter((s) => s.id !== id)].slice(0, 20);
  return { id, written: writeLocalChatSessions(next, scope) };
}

export function loadLocalChatSession(id: string, scope: string): LocalChatSession | null {
  return readLocalChatSessions(scope).find((session) => session.id === id) || null;
}

export function deleteLocalChatSession(id: string, scope: string): void {
  writeLocalChatSessions(readLocalChatSessions(scope).filter((session) => session.id !== id), scope);
}
