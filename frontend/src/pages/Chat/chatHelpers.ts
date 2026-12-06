// Pure chat-page helpers: failure-message builders, export utilities,
// paper-draft section accessors, and user-tool argument scaffolding.
// Moved verbatim from ChatPage.tsx (behavior-preserving split).
import {
  getStoredApiKeys,
  getPreferredAiProvider,
  getPreferredAiModelProfile,
  AI_MODEL_OPTIONS,
  DEFAULT_AI_PROVIDER,
  type ChatMessage,
  type ChatAction,
  type AIModelProfile,
} from "../../api/client";
import type { UserToolDefinition } from "../../api/userTools";
import type { DisplayMessage } from "./chatMessages";
import { chatTranslations } from "../../i18n/chat";

export type ExportAction = "markdown" | "notebook" | "html" | "latex" | "bibtex";
export type JournalFormat = "aastex" | "mnras" | "aa";
export type ShareAccessLevel = "view" | "fork" | "comment";
export type PaperTab =
  | "abstract"
  | "introduction"
  | "data_sources"
  | "analysis_methods"
  | "results"
  | "discussion"
  | "conclusions"
  | "acknowledgments";

export interface ToastState {
  message: string;
  tone: "success" | "error" | "info";
}

type ChatTranslate = (key: string) => string;
const englishChat: ChatTranslate = (key) => chatTranslations[key]?.en ?? key;

function sanitizeAiFailureForUser(errorDetail: string, t: ChatTranslate = englishChat): string {
  const detail = String(errorDetail || "").trim();
  if (/All configured AI backends failed|backend failed|OpenAI CLI backend failed|deepseek|anthropic|openai/i.test(detail)) {
    return `${t("chat.failure.backend")} ${t("chat.failure.no_result")}`;
  }
  return detail || t("chat.failure.backend");
}

export function buildBackendFailureMessage(errorDetail: string, hint = "", t: ChatTranslate = englishChat): string {
  return [
    sanitizeAiFailureForUser(errorDetail, t),
    "",
    t("chat.failure.no_conclusion"),
    hint,
  ].filter(Boolean).join("\n");
}

export function buildToolGroundedErrorFallback(errorDetail: string, actions: ChatAction[], t: ChatTranslate = englishChat): string {
  const toolNames = Array.from(new Set(
    actions
      .map((action) => String(action.action || "").trim())
      .filter(Boolean),
  ));
  const visibleTools = toolNames.length
    ? toolNames.slice(0, 8).join(", ") + (toolNames.length > 8 ? t("chat.failure.more_tools").replace("{count}", String(toolNames.length - 8)) : "")
    : t("chat.failure.tool_cards");
  return [
    t("chat.failure.synthesis"),
    "",
    t("chat.failure.cards").replace("{tools}", visibleTools),
    "",
    t("chat.failure.no_extra_claims"),
    "",
    `${t("chat.failure.technical")} ${sanitizeAiFailureForUser(errorDetail, t)}`,
  ].join("\n");
}

export function hasStoredAiKey(): boolean {
  // Browser API-key persistence was removed. The helper remains as a narrow
  // compatibility seam for ChatPage unit tests; production always receives
  // an empty object from getStoredApiKeys().
  const keys = getStoredApiKeys();
  return Object.values(keys).some((v) => typeof v === "string" && v.trim().length > 0);
}

export function modelDisplayLabel(profile: AIModelProfile | null): string {
  const provider = getPreferredAiProvider() || DEFAULT_AI_PROVIDER;
  const profileId = getPreferredAiModelProfile(provider);
  const localOption = (AI_MODEL_OPTIONS[provider] || []).find((option) => option.id === profileId);
  const label = profile?.display_name || localOption?.label || profileId || "DeepSeek V4 Pro";
  const resolved = profile?.resolved_model_id;
  if (profileId === "openai:gpt-5.5" && resolved && resolved !== "gpt-5.5") {
    return `${label} -> ${resolved} fallback`;
  }
  return label;
}

// The server replays recorded run_python blocks through the live tool contract,
// so the inputs recorded with the code (data_source, mode, ...) travel with it.
// Only short scalar inputs are kept: the history stays small and no result or
// row payload rides along.
const REPLAY_INPUT_STRING_MAX = 512;

function replayToolInput(toolInput: Record<string, unknown>, code: string): Record<string, unknown> {
  const replay: Record<string, unknown> = { code };
  for (const [key, value] of Object.entries(toolInput)) {
    if (key === "code") continue;
    const keep = typeof value === "string"
      ? value.length <= REPLAY_INPUT_STRING_MAX
      : typeof value === "number" || typeof value === "boolean";
    if (keep) replay[key] = value;
  }
  return replay;
}

export function buildMinimalChatHistory(messages: DisplayMessage[]): ChatMessage[] {
  return messages.map((message) => {
    if (message.role !== "assistant" || !message.actions?.length) {
      return { role: message.role, content: message.content };
    }

    const pythonReplayActions = message.actions
      .filter((action) => action.action === "run_python")
      .map((action) => {
        const raw = action as unknown as Record<string, unknown>;
        const toolInput = (raw.tool_input && typeof raw.tool_input === "object")
          ? raw.tool_input as Record<string, unknown>
          : (raw.params && typeof raw.params === "object" ? raw.params as Record<string, unknown> : {});
        const code = typeof toolInput.code === "string" ? toolInput.code : "";
        if (!code.trim()) {
          return null;
        }
        const rawResult = raw.tool_result && typeof raw.tool_result === "object"
          ? raw.tool_result as Record<string, unknown>
          : undefined;
        return {
          action: "run_python",
          tool_input: replayToolInput(toolInput, code),
          tool_result: rawResult ? { success: rawResult.success !== false } : { success: true },
        } as unknown as ChatAction;
      })
      .filter((action): action is ChatAction => action !== null);

    return {
      role: message.role,
      content: message.content,
      actions: pythonReplayActions.length > 0 ? pythonReplayActions : undefined,
    };
  });
}

export function downloadBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function generateLatexFallback(msgs: DisplayMessage[]): string {
  const esc = (s: string) => s.replace(/[&%$#_{}~^\\]/g, (c) => {
    const map: Record<string, string> = {
      "&": "\\&", "%": "\\%", "$": "\\$", "#": "\\#", "_": "\\_",
      "{": "\\{", "}": "\\}", "~": "\\textasciitilde{}", "^": "\\textasciicircum{}", "\\": "\\textbackslash{}",
    };
    return map[c] ?? c;
  });
  const lines: string[] = [
    "\\documentclass[12pt]{article}",
    "\\usepackage[utf8]{inputenc}",
    "\\usepackage{amsmath,graphicx,hyperref}",
    `\\title{Standard Astro Research Report}`,
    "\\author{Standard Astro User}",
    "\\date{\\today}",
    "\\begin{document}",
    "\\maketitle",
    "",
  ];
  for (const m of msgs) {
    if (m.role === "user") {
      lines.push("\\subsection*{User}", esc(m.content), "");
    } else {
      lines.push("\\subsection*{AI Assistant}", esc(m.content), "");
    }
  }
  lines.push("\\end{document}");
  return lines.join("\n");
}

export function getPaperSectionText(paperJson: Record<string, unknown>, tab: PaperTab): string {
  switch (tab) {
    case "abstract":
      return String(paperJson.abstract || "");
    case "introduction":
      return String(((paperJson.introduction as Record<string, unknown> | undefined)?.text) || "");
    case "data_sources":
      return String(((paperJson.data_and_methods as Record<string, unknown> | undefined)?.data_sources) || "");
    case "analysis_methods":
      return String(((paperJson.data_and_methods as Record<string, unknown> | undefined)?.analysis_methods) || "");
    case "results":
      return String(((paperJson.results as Record<string, unknown> | undefined)?.text) || "");
    case "discussion":
      return String(((paperJson.discussion as Record<string, unknown> | undefined)?.text) || "");
    case "conclusions":
      return String(paperJson.conclusions || "");
    case "acknowledgments":
      return String(paperJson.acknowledgments || "");
    default:
      return "";
  }
}

export function setPaperSectionText(
  paperJson: Record<string, unknown>,
  tab: PaperTab,
  value: string,
): Record<string, unknown> {
  const next = structuredClone(paperJson);
  switch (tab) {
    case "abstract":
      next.abstract = value;
      break;
    case "introduction":
      next.introduction = {
        ...((next.introduction as Record<string, unknown> | undefined) || {}),
        text: value,
      };
      break;
    case "data_sources":
      next.data_and_methods = {
        ...((next.data_and_methods as Record<string, unknown> | undefined) || {}),
        data_sources: value,
      };
      break;
    case "analysis_methods":
      next.data_and_methods = {
        ...((next.data_and_methods as Record<string, unknown> | undefined) || {}),
        analysis_methods: value,
      };
      break;
    case "results":
      next.results = {
        ...((next.results as Record<string, unknown> | undefined) || {}),
        text: value,
      };
      break;
    case "discussion":
      next.discussion = {
        ...((next.discussion as Record<string, unknown> | undefined) || {}),
        text: value,
      };
      break;
    case "conclusions":
      next.conclusions = value;
      break;
    case "acknowledgments":
      next.acknowledgments = value;
      break;
  }
  return next;
}

function defaultValueForJsonSchema(schema: unknown): unknown {
  if (!schema || typeof schema !== "object" || Array.isArray(schema)) return "";
  const record = schema as Record<string, unknown>;
  const type = String(record.type || "string");
  if (type === "number" || type === "integer") return 0;
  if (type === "boolean") return false;
  if (type === "array") return [];
  if (type === "object") return {};
  return "";
}

export function exampleArgsForUserTool(tool: UserToolDefinition): Record<string, unknown> {
  const schema = tool.input_schema || {};
  const props = schema.properties;
  if (!props || typeof props !== "object" || Array.isArray(props)) return {};
  return Object.fromEntries(
    Object.entries(props as Record<string, unknown>).map(([key, value]) => [
      key,
      defaultValueForJsonSchema(value),
    ]),
  );
}
