/**
 * Tests for ChatPage — the AI research assistant interface.
 *
 * Tests cover rendering, API key prompt, template cards, message input,
 * and basic UI elements. All API calls and context providers are mocked.
 */
import { describe, it, expect, vi, beforeEach } from "vitest";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { BrowserRouter } from "react-router-dom";

// ── Mock scrollIntoView (not available in jsdom) ──
Element.prototype.scrollIntoView = vi.fn();

// Keep existing key-based assertions while exercising the new chat UI copy.
const i18nState = vi.hoisted(() => ({ lang: "en" as "en" | "zh" | "fr" | "es" }));
vi.mock("../i18n", async () => {
  const { chatTranslations } = await import("../i18n/chat");
  return {
    I18nProvider: ({ children }: { children: React.ReactNode }) => children,
    useI18n: () => ({
      lang: i18nState.lang,
      setLang: () => {},
      t: (key: string) => chatTranslations[key]?.[i18nState.lang] ?? key,
    }),
  };
});

// ── Mock auth context ──
const authState = vi.hoisted(() => ({
  user: null as null | {
    id: string;
    username: string;
    email: string;
    subscription_tier: string;
    stripe_customer_id: string | null;
    display_name: string | null;
    avatar_url: string | null;
    google_linked: boolean;
  },
}));

const taskApi = vi.hoisted(() => ({ create: vi.fn(), get: vi.fn(), list: vi.fn(async () => ({ items: [], total: 0 })) }));
vi.mock("../api/researchTasks", () => ({
  createTask: taskApi.create, getTask: taskApi.get, listTasks: taskApi.list,
  getTaskEvents: async () => ({ items: [], next_seq: 0 }),
  taskError: (_error: unknown, fallback: string) => fallback,
}));

vi.mock("../context/AuthContext", () => ({
  useAuth: () => ({
    user: authState.user,
    loading: false,
    login: vi.fn(),
    register: vi.fn(),
    setupKeyLogin: vi.fn(),
    googleLogin: vi.fn(),
    logout: vi.fn(),
  }),
}));

// ── Mock tracking hook ──
vi.mock("../hooks/useTracking", () => ({
  useTracking: () => ({
    track: vi.fn(),
    sessionId: "test-session-id",
    setCurrentPage: vi.fn(),
    getEventCount: () => 0,
  }),
}));

// ── Mock workspace cache utilities ──
// Stage 3 Bug 2: API gained a scope param; buildPipelineDraft removed (no callers after M3).
vi.mock("../utils/workspaceCache", () => ({
  findWorkspaceFile: () => undefined,
  readWorkspaceCache: () => [],
  registerWorkspaceExport: () => [],
}));

// ── Mock react-plotly.js (no canvas in jsdom) ──
vi.mock("react-plotly.js", () => ({
  __esModule: true,
  default: () => <div data-testid="mock-plot" />,
}));

// ── Mock MarkdownText — just render content as text ──
vi.mock("../components/chat/MarkdownText", () => ({
  __esModule: true,
  default: ({ content }: { content: string }) => <div>{content}</div>,
}));

// ── Mock API client ──
vi.mock("../api/client", () => ({
  sendChatMessage: vi.fn(),
  executeChatAction: vi.fn(),
  getStoredApiKeys: vi.fn(() => ({})),
  saveApiKey: vi.fn(() => Promise.resolve({ saved: true, masked_key: "sk-openai-...test" })),
  writeStoredAiProvider: vi.fn(),
  getPreferredAiProvider: vi.fn(() => "openai"),
  getPreferredAiModelProfile: vi.fn(() => "openai:gpt-5.5"),
  DEFAULT_AI_PROVIDER: "deepseek",
  getAIBackendStatus: vi.fn(() => Promise.resolve({
    configured_backends: [],
    needs_setup: true,
    selected_model_status: {
      id: "openai:gpt-5.5",
      provider: "openai",
      model_id: "default",
      display_name: "GPT-5.5",
      api_ready: true,
      resolved_model_id: "gpt-5.4",
      supports_tools: true,
      supports_reasoning: true,
    },
  })),
  AI_MODEL_OPTIONS: {
    openai: [{ id: "openai:gpt-5.5", label: "GPT-5.5" }],
    deepseek: [{ id: "deepseek:v4-pro", label: "DeepSeek V4 Pro" }],
  },
  searchADS: vi.fn(),
  getBibTeX: vi.fn(),
  logOperation: vi.fn(),
  uploadFITS: vi.fn(),
  uploadGeneralFile: vi.fn(),
  saveChatSession: vi.fn(),
  listChatSessions: vi.fn(() => Promise.resolve([])),
  loadChatSession: vi.fn(),
  deleteChatSession: vi.fn(),
  importChatSession: vi.fn(),
  createSessionShare: vi.fn(),
  listSessionShares: vi.fn(() => Promise.resolve([])),
  revokeSessionShare: vi.fn(),
  createSessionSnapshot: vi.fn(),
  listSessionSnapshots: vi.fn(() => Promise.resolve([])),
  restoreSessionSnapshot: vi.fn(),
  diffSessionSnapshots: vi.fn(),
  exportChatMarkdown: vi.fn(),
  exportChatNotebook: vi.fn(),
  exportChatLatex: vi.fn(),
  exportChatBibTeX: vi.fn(),
  generatePaperDraft: vi.fn(),
  publishPaperDraft: vi.fn(),
  unpublishPaperDraft: vi.fn(),
  updatePaperDraft: vi.fn(),
  validatePaperSession: vi.fn(),
}));

vi.mock("../api/userTools", () => ({
  listUserTools: vi.fn(() => Promise.resolve([])),
}));

// ── Import component under test (after mocks) ──
import ChatPage from "../pages/Chat/ChatPage";
import {
  getAIBackendStatus,
  getStoredApiKeys,
  importChatSession,
  listSessionSnapshots,
  loadChatSession,
  restoreSessionSnapshot,
  saveApiKey,
  saveChatSession,
  sendChatMessage,
  uploadGeneralFile,
  validatePaperSession,
} from "../api/client";
import { listUserTools } from "../api/userTools";

/* ── Helper to render with providers ── */

function renderChatPage() {
  return render(
    <BrowserRouter>
      <ChatPage />
    </BrowserRouter>,
  );
}

/* ── Tests ── */

describe("ChatPage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    authState.user = null;
    i18nState.lang = "en";
    localStorage.clear();
    sessionStorage.clear();
    window.history.replaceState({}, "", "/chat");
  });

  // ── Basic rendering ──

  it("renders without crashing", () => {
    renderChatPage();
    // The page should render something visible
    expect(document.querySelector(".chat-input-area")).toBeTruthy();
  });

  it("keeps the draft and does not send on Enter when no AI backend is configured", async () => {
    vi.mocked(getStoredApiKeys).mockReturnValue({});
    vi.mocked(getAIBackendStatus).mockResolvedValue({ configured_backends: [], needs_setup: true });
    renderChatPage();
    await screen.findByText("AI backend not configured.");
    const input = document.querySelector("textarea")!;
    fireEvent.change(input, { target: { value: "Keep this research question" } });
    expect(document.querySelector(".btn-chat-send")).toBeDisabled();
    fireEvent.keyDown(input, { key: "Enter", code: "Enter" });
    expect(sendChatMessage).not.toHaveBeenCalled();
    expect(input).toHaveValue("Keep this research question");
    expect(document.querySelector(".chat-message-user")).not.toBeInTheDocument();
  });

  it("keeps Enter input while backend readiness is pending, then sends once ready", async () => {
    vi.mocked(getStoredApiKeys).mockReturnValue({});
    let resolveStatus!: (value: Awaited<ReturnType<typeof getAIBackendStatus>>) => void;
    vi.mocked(getAIBackendStatus).mockReturnValue(new Promise((resolve) => { resolveStatus = resolve; }));
    vi.mocked(sendChatMessage).mockResolvedValue({ reply: "Ready reply", actions: [] });
    renderChatPage();
    const input = document.querySelector("textarea")!;
    fireEvent.change(input, { target: { value: "Wait for the server configuration" } });
    fireEvent.keyDown(input, { key: "Enter", code: "Enter" });
    expect(sendChatMessage).not.toHaveBeenCalled();
    expect(input).toHaveValue("Wait for the server configuration");
    await waitFor(() => expect(getAIBackendStatus).toHaveBeenCalled());
    resolveStatus({ configured_backends: ["openai"], needs_setup: false });
    await waitFor(() => expect(document.querySelector(".btn-chat-send")).toBeEnabled());
    fireEvent.keyDown(input, { key: "Enter", code: "Enter" });
    await waitFor(() => expect(sendChatMessage).toHaveBeenCalledTimes(1));
    expect(input).toHaveValue("");
  });

  it.each(["openai", "local"])("allows Enter with backend-provided %s readiness and no browser key", async (backend) => {
    vi.mocked(getStoredApiKeys).mockReturnValue({});
    vi.mocked(getAIBackendStatus).mockResolvedValue({ configured_backends: [backend], needs_setup: false });
    vi.mocked(sendChatMessage).mockResolvedValue({ reply: "Ready reply", actions: [] });
    renderChatPage();
    const input = document.querySelector("textarea")!;
    fireEvent.change(input, { target: { value: "Use the configured server model" } });
    await waitFor(() => expect(document.querySelector(".btn-chat-send")).toBeEnabled());
    fireEvent.keyDown(input, { key: "Enter", code: "Enter" });
    await waitFor(() => expect(sendChatMessage).toHaveBeenCalledTimes(1));
    expect(input).toHaveValue("");
  });

  it("does not submit Enter while an input method is composing Chinese text", async () => {
    vi.mocked(getStoredApiKeys).mockReturnValue({});
    vi.mocked(getAIBackendStatus).mockResolvedValue({ configured_backends: ["local"], needs_setup: false });
    renderChatPage();
    const input = document.querySelector("textarea")!;
    fireEvent.change(input, { target: { value: "宇宙学问题" } });
    await waitFor(() => expect(document.querySelector(".btn-chat-send")).toBeEnabled());
    fireEvent.keyDown(input, { key: "Enter", code: "Enter", isComposing: true });
    expect(sendChatMessage).not.toHaveBeenCalled();
    expect(input).toHaveValue("宇宙学问题");
  });

  it("explains the missing AI configuration in Chinese and preserves the question", async () => {
    i18nState.lang = "zh";
    vi.mocked(getStoredApiKeys).mockReturnValue({});
    vi.mocked(getAIBackendStatus).mockResolvedValue({ configured_backends: [], needs_setup: true });
    renderChatPage();
    await screen.findByText("尚未配置 AI 服务。");
    const input = screen.getByRole("textbox", { name: "消息输入框" });
    fireEvent.change(input, { target: { value: "请保留我的研究问题" } });
    fireEvent.keyDown(input, { key: "Enter", code: "Enter" });
    expect(screen.getByRole("status")).toHaveTextContent("请先配置 AI 服务再发送。输入框中的消息已保留。");
    expect(input).toHaveValue("请保留我的研究问题");
    expect(sendChatMessage).not.toHaveBeenCalled();
  });

  it("keeps the interrupted reply unchanged when Retry has no configured backend", async () => {
    vi.mocked(getStoredApiKeys).mockReturnValue({});
    vi.mocked(getAIBackendStatus).mockResolvedValue({ configured_backends: [], needs_setup: true });
    localStorage.setItem("astro_chat_history:anon", JSON.stringify([
      { id: "old-question", role: "user", content: "Preserve the previous evidence" },
      { id: "old-pending", role: "assistant", content: "", _pending: { started_at: Date.now() - 120_000 } },
    ]));
    renderChatPage();
    await screen.findByText("AI backend not configured.");
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(sendChatMessage).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Retry" })).toBeInTheDocument();
    expect(screen.getByText("The previous reply was interrupted before the backend responded.")).toBeInTheDocument();
    expect(screen.queryByText(/retrying below/)).not.toBeInTheDocument();
  });

  it("marks an old attempt as retried only after a ready backend accepts Retry", async () => {
    vi.mocked(getStoredApiKeys).mockReturnValue({});
    vi.mocked(getAIBackendStatus).mockResolvedValue({ configured_backends: ["local"], needs_setup: false });
    vi.mocked(sendChatMessage).mockResolvedValue({ reply: "New response without a scientific claim", actions: [] });
    localStorage.setItem("astro_chat_history:anon", JSON.stringify([
      { id: "old-evidence", role: "assistant", content: "Original evidence and its limitations remain unchanged.", _validation: { numeric_gate: "blocked" } },
      { id: "old-question", role: "user", content: "Retry this research question" },
      { id: "old-pending", role: "assistant", content: "", _pending: { started_at: Date.now() - 120_000 } },
    ]));
    renderChatPage();
    await screen.findByText(/Using server-side AI backend/);
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(sendChatMessage).toHaveBeenCalledTimes(1));
    expect(screen.getByText("Original evidence and its limitations remain unchanged.")).toBeInTheDocument();
    expect(await screen.findByText("New response without a scientific claim")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Retry" })).not.toBeInTheDocument();
  });

  it("keeps scientific non-claim warnings in the Chinese backend failure message", async () => {
    i18nState.lang = "zh";
    vi.mocked(getStoredApiKeys).mockReturnValue({});
    vi.mocked(getAIBackendStatus).mockResolvedValue({ configured_backends: ["local"], needs_setup: false });
    vi.mocked(sendChatMessage).mockRejectedValueOnce(new Error("All configured AI backends failed: openai: timeout"));
    renderChatPage();
    const input = screen.getByRole("textbox", { name: "消息输入框" });
    fireEvent.change(input, { target: { value: "检查本轮证据" } });
    await waitFor(() => expect(screen.getByRole("button", { name: "发送消息" })).toBeEnabled());
    fireEvent.keyDown(input, { key: "Enter", code: "Enter" });
    expect(await screen.findByText(/本轮没有得出工具证据支持的科学结论/)).toHaveTextContent("不能从本轮失败的对话推断任何科学结果。");
    expect(screen.queryByText(/All configured AI backends failed/)).not.toBeInTheDocument();
  });

  it("opens an unsent study draft only for its owner and clears it on account change", async () => {
    authState.user = { id: "owner-a", username: "a", email: "a@example.com", subscription_tier: "solo",
      stripe_customer_id: null, display_name: null, avatar_url: null, google_linked: false };
    const state = { galaxyOwner: "owner-a", galaxyPrompt: "Private study summary" };
    window.history.replaceState({ usr: state }, "", "/chat");
    localStorage.setItem("astro_chat_history:user:owner-a", JSON.stringify([
      { id: "previous", role: "user", content: "Previous conversation" },
    ]));
    const view = renderChatPage();
    const input = () => screen.getByRole("textbox", { name: "Message input" });
    await waitFor(() => expect(input()).toHaveValue(state.galaxyPrompt));
    expect(screen.queryByText("Previous conversation")).not.toBeInTheDocument();
    expect(window.history.state.usr).toBeNull();
    authState.user = { ...authState.user, id: "owner-b" };
    view.rerender(<BrowserRouter><ChatPage /></BrowserRouter>);
    await waitFor(() => expect(input()).toHaveValue(""));
    view.unmount();
    window.history.replaceState({ usr: state }, "", "/chat");
    renderChatPage();
    await waitFor(() => expect(input()).toHaveValue(""));
    expect(sendChatMessage).not.toHaveBeenCalled();
  });

  it("does not show legacy global chat history to a signed-in account", async () => {
    vi.mocked(getStoredApiKeys).mockReturnValue({ openai: "sk-openai-test" });
    authState.user = {
      id: "user-b",
      username: "user-b",
      email: "user-b@example.com",
      subscription_tier: "solo",
      stripe_customer_id: null,
      display_name: "User B",
      avatar_url: null,
      google_linked: false,
    };
    localStorage.setItem(
      "astro_chat_history",
      JSON.stringify([{ id: "legacy", role: "user", content: "other account secret" }]),
    );
    localStorage.setItem(
      "astro_chat_history:user:user-b",
      JSON.stringify([{ id: "own", role: "user", content: "my account chat" }]),
    );

    renderChatPage();

    expect(screen.queryByText("other account secret")).not.toBeInTheDocument();
    expect(await screen.findByText("my account chat")).toBeInTheDocument();
  });

  it("offers a task goal from only the current account's latest user message", async () => {
    authState.user = {
      id: "task-owner-a", username: "owner-a", email: "a@example.com",
      subscription_tier: "solo", stripe_customer_id: null, display_name: null,
      avatar_url: null, google_linked: false,
    };
    localStorage.setItem("astro_chat_history:user:task-owner-a", JSON.stringify([
      { id: "a-user", role: "user", content: "Owner A private research goal" },
      { id: "a-ai", role: "assistant", content: "Assistant text is not a research goal" },
    ]));
    localStorage.setItem("astro_chat_history:user:task-owner-b", JSON.stringify([
      { id: "b-user", role: "user", content: "Owner B separate research goal" },
    ]));
    const view = renderChatPage();
    const goal = () => new URL(screen.getByRole("link", { name: "tasks.channel.create_page →" }).getAttribute("href")!, "https://example.invalid").searchParams.get("goal");
    await waitFor(() => expect(goal()).toBe("Owner A private research goal"));
    authState.user = { ...authState.user!, id: "task-owner-b" };
    view.rerender(<BrowserRouter><ChatPage /></BrowserRouter>);
    await waitFor(() => expect(goal()).toBe("Owner B separate research goal"));
    expect(sendChatMessage).not.toHaveBeenCalled();
    authState.user = null;
    view.rerender(<BrowserRouter><ChatPage /></BrowserRouter>);
    expect(screen.queryByRole("link", { name: "tasks.channel.create_page →" })).not.toBeInTheDocument();
  });

  it("saves a reviewed chat draft as a persistent task without an AI key", async () => {
    authState.user = { id: "task-owner", username: "owner", email: "owner@example.com", subscription_tier: "solo",
      stripe_customer_id: null, display_name: null, avatar_url: null, google_linked: false };
    vi.mocked(getStoredApiKeys).mockReturnValue({});
    vi.mocked(getAIBackendStatus).mockResolvedValue({ configured_backends: [], needs_setup: true });
    vi.mocked(saveChatSession).mockResolvedValue({ id: "task-session" });
    const savedTask = { id: "persisted-task", title: "Reviewed draft", goal: "Compare the registered anchors", workflow: "h0_anchor_comparison",
      status: "draft", version: 1, current_plan_version: 1, scientific_status: "unverified", publication_ready: false,
      text_release: "pending", can_start: true, can_cancel: false, can_retry: false, stop_confirmed: false, error: null,
      created_at: "2026-09-10T00:00:00Z", updated_at: "2026-09-10T00:00:00Z", plans: [], steps: [], executions: [] };
    taskApi.create.mockResolvedValue(savedTask); taskApi.get.mockResolvedValue(savedTask);
    renderChatPage();
    await screen.findByText("AI backend not configured.");
    fireEvent.change(screen.getByRole("textbox", { name: "Message input" }), { target: { value: savedTask.goal } });
    fireEvent.click(screen.getByRole("button", { name: "tasks.channel.create_here" }));
    fireEvent.change(screen.getByLabelText("tasks.name"), { target: { value: "Reviewed draft" } });
    fireEvent.change(screen.getByLabelText("tasks.workflow"), { target: { value: "h0_anchor_comparison" } });
    // Flush the mocked session save and task creation before querying the new controls.
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "tasks.create" }));
    });
    expect(await screen.findByRole("button", { name: "tasks.start" })).toBeInTheDocument();
    expect(saveChatSession).toHaveBeenCalledWith([expect.objectContaining({ role: "user", content: savedTask.goal })], undefined);
    expect(taskApi.create).toHaveBeenCalledWith(expect.objectContaining({ chat_session_id: "task-session", goal: savedTask.goal, workflow: "h0_anchor_comparison" }));
    expect(sendChatMessage).not.toHaveBeenCalled();
  });

  it.each([true, false])("restores a pending reply after refresh (validation metadata: %s)", async (hasMetadata) => {
    vi.mocked(getStoredApiKeys).mockReturnValue({ openai: "sk-openai-test" });
    authState.user = {
      id: "restore-user",
      username: "restore-user",
      email: "restore@example.com",
      subscription_tier: "solo",
      stripe_customer_id: null,
      display_name: null,
      avatar_url: null,
      google_linked: false,
    };
    const historyKey = "astro_chat_history:user:restore-user";
    const prompt = "Check whether the current data support this conclusion";
    const validation = { numeric_gate: "blocked", citation_gate: "not_run" };
    const restoredReply = {
      role: "assistant",
      content: "The available evidence does not support a scientific conclusion.",
      ...(hasMetadata ? { _validation: validation, _truncated: true } : {}),
    };
    localStorage.setItem(historyKey, JSON.stringify([
      { id: "restore-user-message", role: "user", content: prompt },
      { id: "restore-pending", role: "assistant", content: "", _pending: { started_at: Date.now() } },
    ]));
    localStorage.setItem("astro_current_chat_session_id:user:restore-user", "restore-session");
    vi.mocked(loadChatSession).mockResolvedValueOnce({
      id: "restore-session",
      title: "Evidence check",
      messages: [{ role: "user", content: prompt }, restoredReply],
    });

    renderChatPage();

    const pendingBubble = screen.getByText("Reconnecting to your in-flight reply…").closest(".chat-message");
    const restoredContent = await screen.findByText(restoredReply.content);
    expect(loadChatSession).toHaveBeenCalledExactlyOnceWith("restore-session");
    expect(restoredContent.closest(".chat-message")).toBe(pendingBubble);
    expect(screen.queryByText("Reconnecting to your in-flight reply…")).not.toBeInTheDocument();

    if (hasMetadata) {
      expect(screen.getByText(/chat.validation.badge_blocked/)).toBeInTheDocument();
      expect(screen.getByText(/chat.validation.truncated/)).toBeInTheDocument();
    } else {
      expect(document.querySelector(".chat-validation-badge")).not.toBeInTheDocument();
    }
    await waitFor(() => {
      const stored = JSON.parse(localStorage.getItem(historyKey) || "[]");
      expect(stored[1]).toMatchObject({ id: "restore-pending", content: restoredReply.content });
      expect(stored[1]._pending).toBeUndefined();
      expect(stored[1]._validation).toEqual(hasMetadata ? validation : undefined);
      expect(stored[1]._truncated).toBe(hasMetadata ? true : undefined);
    });
  });

  // ── API key prompt ──

  it("shows API key prompt when no key is stored", () => {
    vi.mocked(getStoredApiKeys).mockReturnValue({});
    renderChatPage();

    expect(screen.getByText("Configure API Key")).toBeInTheDocument();
    expect(
      screen.getByText(
        "To use the AI assistant, enter an API key from any supported provider.",
      ),
    ).toBeInTheDocument();
  });

  it("shows provider selection buttons in API key prompt", () => {
    vi.mocked(getStoredApiKeys).mockReturnValue({});
    renderChatPage();

    expect(
      screen.queryByText(/Anthropic \(Claude\)/),
    ).not.toBeInTheDocument();
    expect(screen.getByText(/OpenAI \(GPT\)/)).toBeInTheDocument();
    expect(screen.getByText(/DeepSeek/)).toBeInTheDocument();
  });

  it("shows Save & Start button in API key prompt", () => {
    vi.mocked(getStoredApiKeys).mockReturnValue({});
    renderChatPage();

    const saveBtn = screen.getByRole("button", { name: /Save & Start/i });
    expect(saveBtn).toBeInTheDocument();
    expect(saveBtn).toBeDisabled(); // empty input = disabled
  });

  it("saves an inline API key through the encrypted server settings API", async () => {
    vi.mocked(getStoredApiKeys).mockReturnValue({});
    renderChatPage();

    fireEvent.change(document.querySelector(".chat-apikey-input") as HTMLInputElement, {
      target: { value: "sk-openai-secret-sentinel" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Save & Start/i }));

    await waitFor(() => {
      expect(saveApiKey).toHaveBeenCalledWith("openai", "sk-openai-secret-sentinel");
    });
    expect(sessionStorage.getItem("astro_api_keys")).toBeNull();
    expect(localStorage.getItem("astro_api_keys")).toBeNull();
  });

  it("hides API key prompt when a server-side backend is ready", async () => {
    vi.mocked(getStoredApiKeys).mockReturnValue({});
    vi.mocked(getAIBackendStatus).mockResolvedValueOnce({
      configured_backends: ["local"],
      needs_setup: false,
      selected_model_status: {
        id: "local:openai-cli",
        provider: "local",
        model_id: "openai-cli",
        display_name: "OpenAI CLI (local subscription)",
        api_ready: true,
        resolved_model_id: "codex-config-default",
        supports_tools: true,
        supports_reasoning: false,
      },
    });

    renderChatPage();

    await waitFor(() => {
      expect(screen.queryByText("Configure API Key")).not.toBeInTheDocument();
    });
    expect(screen.getByText(/How can I help with your research/)).toBeInTheDocument();
  });

  it("does not hard-lock chat when backend status probing fails", async () => {
    vi.mocked(getStoredApiKeys).mockReturnValue({});
    vi.mocked(getAIBackendStatus).mockRejectedValueOnce(new Error("status unavailable"));

    renderChatPage();

    await waitFor(() => {
      expect(screen.queryByText("Configure API Key")).not.toBeInTheDocument();
    });
    expect(screen.getByText(/How can I help with your research/)).toBeInTheDocument();
  });

  // ── New chat / Import buttons ──

  it("shows new chat button", () => {
    vi.mocked(getStoredApiKeys).mockReturnValue({ openai: "sk-openai-test" });
    renderChatPage();

    expect(screen.getByText("chat.new_chat")).toBeInTheDocument();
  });

  it("shows import button", () => {
    vi.mocked(getStoredApiKeys).mockReturnValue({ openai: "sk-openai-test" });
    renderChatPage();

    expect(screen.getByText("chat.import")).toBeInTheDocument();
  });

  it("sends an immediate post-new-chat message with empty history and no session id", async () => {
    vi.mocked(getStoredApiKeys).mockReturnValue({ openai: "sk-openai-test" });
    localStorage.setItem(
      "astro_chat_history:anon",
      JSON.stringify([
        { id: "old-u", role: "user", content: "old contaminated prompt" },
        { id: "old-a", role: "assistant", content: "old fitted result" },
        { id: "old-u2", role: "user", content: "old follow-up that would have triggered unsaved confirm" },
      ]),
    );
    localStorage.setItem("astro_current_chat_session_id:anon", "old-session");
    vi.mocked(sendChatMessage).mockResolvedValue({ reply: "Fresh reply", actions: [] });

    renderChatPage();
    expect(await screen.findByText("old contaminated prompt")).toBeInTheDocument();

    fireEvent.click(screen.getAllByText("chat.new_chat")[0]);
    expect(screen.queryByText("old contaminated prompt")).not.toBeInTheDocument();
    expect(screen.getByTestId("fresh-chat-ready")).toBeInTheDocument();
    const textarea = document.querySelector("textarea.chat-input") as HTMLTextAreaElement;
    const sendBtn = document.querySelector(".btn-chat-send") as HTMLButtonElement;
    fireEvent.change(textarea, { target: { value: "fresh prompt" } });
    fireEvent.click(sendBtn);

    await waitFor(() => expect(sendChatMessage).toHaveBeenCalled());
    const [history, context] = vi.mocked(sendChatMessage).mock.calls[0];
    expect(history).toEqual([
      { role: "user", content: "fresh prompt" },
      { role: "assistant", content: "" },
    ]);
    expect(context).toEqual(expect.objectContaining({ current_session_id: null }));
    expect(JSON.stringify(history)).not.toContain("old contaminated prompt");
  });

  it("sidebar new chat clears local session state immediately", async () => {
    vi.mocked(getStoredApiKeys).mockReturnValue({ openai: "sk-openai-test" });
    localStorage.setItem(
      "astro_chat_history:anon",
      JSON.stringify([{ id: "old-u", role: "user", content: "old sidebar contamination" }]),
    );
    localStorage.setItem("astro_current_chat_session_id:anon", "old-session");
    localStorage.setItem("astro_chat_open_session", "old-session");

    renderChatPage();
    expect(await screen.findByText("old sidebar contamination")).toBeInTheDocument();

    fireEvent.click(screen.getByTitle("New chat"));

    expect(screen.queryByText("old sidebar contamination")).not.toBeInTheDocument();
    expect(screen.getByTestId("fresh-chat-ready")).toBeInTheDocument();
    expect(localStorage.getItem("astro_current_chat_session_id:anon")).toBeNull();
    expect(localStorage.getItem("astro_chat_open_session")).toBeNull();
  });

  // ── Template cards ──

  it("renders template cards when key is configured and no messages", () => {
    vi.mocked(getStoredApiKeys).mockReturnValue({ openai: "sk-openai-test" });
    renderChatPage();

    // Should show the research assistant prompt
    expect(
      screen.getByText("How can I help with your research?"),
    ).toBeInTheDocument();

    // Template titles should be rendered (as i18n keys)
    expect(screen.getByText("template.hr_diagram")).toBeInTheDocument();
    expect(screen.getByText("template.galaxy_redshift")).toBeInTheDocument();
    expect(screen.getByText("template.variable_star")).toBeInTheDocument();
    expect(screen.getByText("template.spectral")).toBeInTheDocument();
    expect(screen.getByText("template.highz")).toBeInTheDocument();
    expect(screen.getByText("template.supernova")).toBeInTheDocument();
  });

  it("renders difficulty badges on template cards", () => {
    vi.mocked(getStoredApiKeys).mockReturnValue({ openai: "sk-openai-test" });
    const { container } = renderChatPage();

    // Check that difficulty badges exist (6 templates = 6 badges)
    const badges = container.querySelectorAll("[class*='chat-template-badge']");
    expect(badges.length).toBe(6);
  });

  // ── Message input ──

  it("renders message input textarea when key is configured", () => {
    vi.mocked(getStoredApiKeys).mockReturnValue({ openai: "sk-openai-test" });
    renderChatPage();

    const textarea = document.querySelector("textarea.chat-input");
    expect(textarea).toBeTruthy();
    expect(textarea).not.toBeDisabled();
  });

  it("renders send button (disabled when input is empty)", () => {
    vi.mocked(getStoredApiKeys).mockReturnValue({ openai: "sk-openai-test" });
    renderChatPage();

    const sendBtn = document.querySelector(".btn-chat-send");
    expect(sendBtn).toBeTruthy();
    expect((sendBtn as HTMLButtonElement).disabled).toBe(true);
  });

  it("shows chat hint text", () => {
    vi.mocked(getStoredApiKeys).mockReturnValue({ openai: "sk-openai-test" });
    renderChatPage();

    // The hint is rendered with the i18n key
    expect(screen.getByText("chat.hint")).toBeInTheDocument();
  });

  it("persists streamed tool actions to localStorage before the turn finishes", async () => {
    vi.mocked(getStoredApiKeys).mockReturnValue({ openai: "sk-openai-test" });
    vi.mocked(sendChatMessage).mockImplementation(async (
      _messages,
      _context,
      _onThinking,
      _signal,
      onActions,
    ) => {
      onActions?.([{
        action: "run_adql",
        tool_result: { row_count: 3 },
        _auto_executed: true,
        _stream_preview: true,
      }]);
      await new Promise((resolve) => setTimeout(resolve, 25));
      return {
        reply: "Done",
        actions: [{
          action: "run_adql",
          tool_result: { row_count: 3, rows: [{ id: 1 }] },
          _auto_executed: true,
        }],
      };
    });

    renderChatPage();

    const textarea = document.querySelector("textarea.chat-input") as HTMLTextAreaElement;
    const sendBtn = document.querySelector(".btn-chat-send") as HTMLButtonElement;
    fireEvent.change(textarea, { target: { value: "query Gaia" } });
    fireEvent.click(sendBtn);

    await waitFor(() => {
      const raw = localStorage.getItem("astro_chat_history:anon");
      expect(raw).toBeTruthy();
      const stored = JSON.parse(raw || "[]") as Array<{
        role?: string;
        actions?: Array<{ action?: string; _stream_preview?: boolean }>;
      }>;
      const assistant = stored.find((m) => m.role === "assistant" && m.actions?.length);
      expect(assistant?.actions?.[0]).toEqual(expect.objectContaining({
        action: "run_adql",
        _stream_preview: true,
      }));
    });
    await screen.findByText("Done");
  });

  it("does not drop a later streamed ADQL success when earlier final actions replay", async () => {
    vi.mocked(getStoredApiKeys).mockReturnValue({ openai: "sk-openai-test" });
    vi.mocked(sendChatMessage).mockImplementation(async (
      _messages,
      _context,
      _onThinking,
      _signal,
      onActions,
    ) => {
      onActions?.([
        {
          action: "run_adql",
          tool_result: { success: false, error: "timeout" },
          _auto_executed: true,
          _stream_preview: true,
          _tool_call_id: "adql-1",
        },
        {
          action: "run_adql",
          tool_result: { row_count: 1000, columns: ["ra"] },
          _auto_executed: true,
          _stream_preview: true,
          _tool_call_id: "adql-2",
        },
      ]);
      onActions?.([
        {
          action: "run_adql",
          tool_result: { success: false, error: "timeout", __tool_status__: "FAILED" },
          _auto_executed: true,
          _tool_call_id: "adql-1",
        },
        {
          action: "run_adql",
          tool_result: { row_count: 1000, columns: ["ra"], attempt_log: [{ stage: "mirror_success", message: "fallback succeeded" }] },
          _auto_executed: true,
          _tool_call_id: "adql-2",
        },
      ]);
      await new Promise((resolve) => setTimeout(resolve, 10));
      return {
        reply: "Done",
        actions: [
          {
            action: "run_adql",
            tool_result: { success: false, error: "timeout", __tool_status__: "FAILED" },
            _auto_executed: true,
            _tool_call_id: "adql-1",
          },
          {
            action: "run_adql",
            tool_result: { row_count: 1000, columns: ["ra"], attempt_log: [{ stage: "mirror_success", message: "fallback succeeded" }] },
            _auto_executed: true,
            _tool_call_id: "adql-2",
          },
        ],
      };
    });

    renderChatPage();

    const textarea = document.querySelector("textarea.chat-input") as HTMLTextAreaElement;
    const sendBtn = document.querySelector(".btn-chat-send") as HTMLButtonElement;
    fireEvent.change(textarea, { target: { value: "query Gaia" } });
    fireEvent.click(sendBtn);

    await waitFor(() => {
      const raw = localStorage.getItem("astro_chat_history:anon");
      const stored = JSON.parse(raw || "[]") as Array<{
        role?: string;
        actions?: Array<{ _tool_call_id?: string; tool_result?: { row_count?: number } }>;
      }>;
      const assistant = stored.find((m) => m.role === "assistant" && m.actions?.length === 2);
      expect(assistant?.actions?.[1]).toEqual(expect.objectContaining({
        _tool_call_id: "adql-2",
        tool_result: expect.objectContaining({ row_count: 1000 }),
      }));
    });
    await screen.findByText("Done");
  });

  it("shows a tool-grounded fallback when synthesis fails after streamed tools", async () => {
    vi.mocked(getStoredApiKeys).mockReturnValue({ openai: "sk-openai-test" });
    vi.mocked(sendChatMessage).mockImplementationOnce(async (
      _messages,
      _context,
      _onThinking,
      _signal,
      onActions,
    ) => {
      onActions?.([{
        action: "run_cosmology_likelihood_chain",
        tool_result: {
          publication_ready: true,
          parameters: { H0: { median: 67.4 } },
        },
        _auto_executed: true,
        _stream_preview: true,
      }]);
      throw new Error("All configured AI backends failed: deepseek:");
    });

    renderChatPage();

    const textarea = document.querySelector("textarea.chat-input") as HTMLTextAreaElement;
    const sendBtn = document.querySelector(".btn-chat-send") as HTMLButtonElement;
    fireEvent.change(textarea, { target: { value: "run cosmology matrix" } });
    fireEvent.click(sendBtn);

    await screen.findByText(/The research tools streamed results/);
    expect(screen.queryByText(/^Sorry, I encountered an error/)).not.toBeInTheDocument();
    expect(screen.getByText(/run_cosmology_likelihood_chain/)).toBeInTheDocument();
  });

  it("surfaces a genuine backend outage as an outage, not payload-too-large advice", async () => {
    // Regression: ChatPage used to substring-match the English
    // "Could not reach the backend server" text and rewrite real outages
    // into "payload too large — start a new chat (clears history)".
    vi.mocked(getStoredApiKeys).mockReturnValue({ openai: "sk-openai-test" });
    const outage = new Error(
      "Could not reach the backend server. Check whether the API service is up.",
    ) as Error & { error_class?: string };
    outage.error_class = "backend_unreachable";
    vi.mocked(sendChatMessage).mockRejectedValueOnce(outage);

    renderChatPage();

    const textarea = document.querySelector("textarea.chat-input") as HTMLTextAreaElement;
    const sendBtn = document.querySelector(".btn-chat-send") as HTMLButtonElement;
    fireEvent.change(textarea, { target: { value: "hello" } });
    fireEvent.click(sendBtn);

    await screen.findByText(/Could not reach the backend server/);
    expect(screen.queryByText(/payload was likely rejected/)).not.toBeInTheDocument();
    expect(screen.queryByText(/开始新聊天/)).not.toBeInTheDocument();
  });

  it("localizes the payload-too-large recovery button", async () => {
    vi.mocked(getStoredApiKeys).mockReturnValue({ openai: "sk-openai-test" });
    const payloadTooLarge = new Error("Request payload too large") as Error & {
      error_class?: string;
    };
    payloadTooLarge.error_class = "payload_too_large";
    vi.mocked(sendChatMessage).mockRejectedValueOnce(payloadTooLarge);

    renderChatPage();

    const textarea = document.querySelector("textarea.chat-input") as HTMLTextAreaElement;
    const sendBtn = document.querySelector(".btn-chat-send") as HTMLButtonElement;
    fireEvent.change(textarea, { target: { value: "hello" } });
    fireEvent.click(sendBtn);

    await screen.findByText(/chat.new_chat_hint/);
    const assistantMessages = document.querySelectorAll(".chat-message.assistant");
    const errorMessage = assistantMessages[assistantMessages.length - 1] as HTMLElement;
    expect(
      within(errorMessage).getByRole("button", { name: /chat.new_chat/ }),
    ).toBeInTheDocument();
    expect(within(errorMessage).queryByText(/开始新聊天/)).not.toBeInTheDocument();
  });

  it("does not expose provider internals when synthesis fails before tools stream", async () => {
    vi.mocked(getStoredApiKeys).mockReturnValue({ openai: "sk-openai-test" });
    vi.mocked(sendChatMessage).mockRejectedValueOnce(
      new Error("All configured AI backends failed: deepseek: upstream timeout"),
    );

    renderChatPage();

    const textarea = document.querySelector("textarea.chat-input") as HTMLTextAreaElement;
    const sendBtn = document.querySelector(".btn-chat-send") as HTMLButtonElement;
    fireEvent.change(textarea, { target: { value: "run cosmology matrix" } });
    fireEvent.click(sendBtn);

    await screen.findByText(/The selected AI backend failed before it could produce a verified final answer/);
    expect(screen.queryByText(/All configured AI backends failed/)).not.toBeInTheDocument();
    expect(screen.queryByText(/upstream timeout/)).not.toBeInTheDocument();
  });

  it("renders run_python stderr even when the tool succeeds", async () => {
    vi.mocked(getStoredApiKeys).mockReturnValue({ openai: "sk-openai-test" });
    vi.mocked(sendChatMessage).mockResolvedValueOnce({
      reply: "Done",
      actions: [{
        action: "run_python",
        tool_result: {
          success: true,
          stdout: "stdout value=42\n",
          stderr: "UserWarning: check this warning\n",
        },
        _auto_executed: true,
      }],
    });

    renderChatPage();

    const textarea = document.querySelector("textarea.chat-input") as HTMLTextAreaElement;
    const sendBtn = document.querySelector(".btn-chat-send") as HTMLButtonElement;
    fireEvent.change(textarea, { target: { value: "show stderr" } });
    fireEvent.click(sendBtn);

    await screen.findByText("STDERR / WARNINGS");
    expect(screen.getByText(/UserWarning: check this warning/)).toBeInTheDocument();
    expect(document.querySelectorAll("[class*='stderr']").length).toBeGreaterThan(0);
  });

  it("folds repeated run_python stderr warnings", async () => {
    vi.mocked(getStoredApiKeys).mockReturnValue({ openai: "sk-openai-test" });
    vi.mocked(sendChatMessage).mockResolvedValueOnce({
      reply: "Done",
      actions: [{
        action: "run_python",
        tool_result: {
          success: true,
          stdout: "ok\n",
          stderr: [
            "UserWarning: duplicate warning",
            "UserWarning: duplicate warning",
            "UserWarning: duplicate warning",
          ].join("\n"),
        },
        _auto_executed: true,
      }],
    });

    renderChatPage();

    const textarea = document.querySelector("textarea.chat-input") as HTMLTextAreaElement;
    const sendBtn = document.querySelector(".btn-chat-send") as HTMLButtonElement;
    fireEvent.change(textarea, { target: { value: "show repeated stderr" } });
    fireEvent.click(sendBtn);

    await screen.findByText(/Folded repeated warnings/);
    expect(screen.getByText(/repeated 3 times/)).toBeInTheDocument();
  });

  it("does not render literal undefined in search_objects cards", async () => {
    vi.mocked(getStoredApiKeys).mockReturnValue({ openai: "sk-openai-test" });
    vi.mocked(sendChatMessage).mockResolvedValueOnce({
      reply: "Done",
      actions: [{
        action: "search_objects",
        tool_result: {
          total: 1,
          results: [{ source: "sdss", object_id: "SDSS-J001" }],
        },
        _auto_executed: true,
      }],
    });

    renderChatPage();

    const textarea = document.querySelector("textarea.chat-input") as HTMLTextAreaElement;
    const sendBtn = document.querySelector(".btn-chat-send") as HTMLButtonElement;
    fireEvent.change(textarea, { target: { value: "search sdss" } });
    fireEvent.click(sendBtn);

    await screen.findByText("SDSS-J001");
    expect(screen.queryByText("undefined")).not.toBeInTheDocument();
  });

  it("labels synthetic run_python stdout as audit-only", async () => {
    vi.mocked(getStoredApiKeys).mockReturnValue({ openai: "sk-openai-test" });
    vi.mocked(sendChatMessage).mockResolvedValueOnce({
      reply: "I cannot cite that output.",
      actions: [{
        action: "run_python",
        tool_result: {
          success: true,
          stdout: "mean=3.0\n",
          __tool_status__: "SYNTHETIC",
          __do_not_claim__: true,
          data_origin: "synthetic",
        },
        _auto_executed: true,
      }],
    });

    renderChatPage();

    const textarea = document.querySelector("textarea.chat-input") as HTMLTextAreaElement;
    const sendBtn = document.querySelector(".btn-chat-send") as HTMLButtonElement;
    fireEvent.change(textarea, { target: { value: "synthetic diagnostic" } });
    fireEvent.click(sendBtn);

    await screen.findByText(/Synthetic stdout is shown for audit only/);
    expect(screen.getByText(/Facts, numbers, and conclusions from synthetic tools/)).toBeInTheDocument();
    expect(screen.getByText(/mean=3.0/)).toBeInTheDocument();
  });

  it("shows literature table measurements as fit-ready and renders line-fit results", async () => {
    vi.mocked(getStoredApiKeys).mockReturnValue({ openai: "sk-openai-test" });
    vi.mocked(sendChatMessage).mockResolvedValueOnce({
      reply: "Fit completed.",
      actions: [
        {
          action: "extract_literature_tables",
          tool_result: {
            success: true,
            cache_key: "latest_literature_tables:test",
            tables: [{
              name: "Table 2",
              columns: ["Source", "log L[CII]", "FWHM"],
              rows: [["ALPINE_001", "8.1", "240"]],
              row_count: 1,
            }],
            line_measurements: [
              { source_name: "ALPINE_001", log_luminosity: 8.1, fwhm_km_s: 240 },
            ],
            line_measurement_count: 1,
          },
          _auto_executed: true,
          _tool_call_id: "tables-1",
        },
        {
          action: "fit_line_lfr",
          tool_result: {
            success: true,
            publication_ready: true,
            n_used: 6,
            cache_key: "latest_literature_tables:test",
            alpha: 8.0,
            beta: 0.5,
            pearson_r: 0.92,
            pearson_p: 0.001,
            scatter_dex: 0.12,
            plot_data: {
              x: [0, 0.3, 0.6],
              y: [8.0, 8.15, 8.3],
              labels: ["A", "B", "C"],
              fit_line: { x: [0, 0.6], y: [8.0, 8.3] },
              n_points: 3,
              x_label: "log10(FWHM / 100 km/s)",
              y_label: "log L",
            },
            citation_summary: { citations: ["arXiv:2211.04968"] },
          },
          _auto_executed: true,
          _tool_call_id: "fit-1",
        },
      ],
    });

    renderChatPage();

    const textarea = document.querySelector("textarea.chat-input") as HTMLTextAreaElement;
    const sendBtn = document.querySelector(".btn-chat-send") as HTMLButtonElement;
    fireEvent.change(textarea, { target: { value: "fit cii relation" } });
    fireEvent.click(sendBtn);

    await screen.findByText("Ready for fitting");
    expect(screen.getByText("Publication-ready")).toBeInTheDocument();
    expect(screen.getByText(/log L = 8\.000 \+ 0\.500/)).toBeInTheDocument();
    expect(screen.getByLabelText("Line relation fit preview")).toBeInTheDocument();
    expect(screen.getByText(/arXiv:2211\.04968/)).toBeInTheDocument();
  });

  it("labels extraction/schema warnings as data warnings", async () => {
    vi.mocked(getStoredApiKeys).mockReturnValue({ openai: "sk-openai-test" });
    vi.mocked(sendChatMessage).mockResolvedValueOnce({
      reply: "Tables extracted.",
      actions: [{
        action: "extract_literature_tables",
        tool_result: {
          success: true,
          tables: [{ columns: ["w_0", "w_a"], rows: [["-1", "0"]] }],
          warnings: [
            "Raw paper tables were extracted, but no reliable line-measurement schema was detected.",
          ],
        },
        _auto_executed: true,
      }],
    });

    renderChatPage();

    const textarea = document.querySelector("textarea.chat-input") as HTMLTextAreaElement;
    const sendBtn = document.querySelector(".btn-chat-send") as HTMLButtonElement;
    fireEvent.change(textarea, { target: { value: "extract paper tables" } });
    fireEvent.click(sendBtn);

    const warningChip = await screen.findByText(/1 data warning/);
    expect(warningChip).toBeInTheDocument();
    expect(warningChip).toHaveAttribute(
      "title",
      "Raw paper tables were extracted, but no reliable line-measurement schema was detected.",
    );
    expect(warningChip).toHaveAttribute(
      "aria-label",
      "data warning: Raw paper tables were extracted, but no reliable line-measurement schema was detected.",
    );
    expect(screen.queryByText(/1 sanity warning/)).not.toBeInTheDocument();
  });

  it("keeps physical range warnings labeled as sanity warnings", async () => {
    vi.mocked(getStoredApiKeys).mockReturnValue({ openai: "sk-openai-test" });
    vi.mocked(sendChatMessage).mockResolvedValueOnce({
      reply: "Done",
      actions: [{
        action: "run_adql",
        tool_result: {
          row_count: 1,
          warnings: [
            "results[0].parallax = -2 is negative; Gaia allows it but derived distance is meaningless without a prior.",
          ],
        },
        _auto_executed: true,
      }],
    });

    renderChatPage();

    const textarea = document.querySelector("textarea.chat-input") as HTMLTextAreaElement;
    const sendBtn = document.querySelector(".btn-chat-send") as HTMLButtonElement;
    fireEvent.change(textarea, { target: { value: "query parallax" } });
    fireEvent.click(sendBtn);

    expect(await screen.findByText(/1 sanity warning/)).toBeInTheDocument();
  });

  it("does not render literal undefined in object info cards", async () => {
    vi.mocked(getStoredApiKeys).mockReturnValue({ openai: "sk-openai-test" });
    vi.mocked(sendChatMessage).mockResolvedValueOnce({
      reply: "Done",
      actions: [{
        action: "get_object_info",
        tool_result: {
          name: "Pleiades",
          object_type: "undefined",
          cross_ids: ["M 45"],
        },
        _auto_executed: true,
      }],
    });

    renderChatPage();

    const textarea = document.querySelector("textarea.chat-input") as HTMLTextAreaElement;
    const sendBtn = document.querySelector(".btn-chat-send") as HTMLButtonElement;
    fireEvent.change(textarea, { target: { value: "object info pleiades" } });
    fireEvent.click(sendBtn);

    await screen.findByText("Pleiades");
    expect(screen.queryByText("undefined")).not.toBeInTheDocument();
  });

  it("marks malformed run_python crash output as failed", async () => {
    vi.mocked(getStoredApiKeys).mockReturnValue({ openai: "sk-openai-test" });
    vi.mocked(sendChatMessage).mockResolvedValueOnce({
      reply: "The sandbox crashed.",
      actions: [{
        action: "run_python",
        tool_result: {
          error: "run_python returned an empty response (tool response malformed; check backend logs)",
          error_class: "SubprocessCrash",
          stdout: "",
          stderr: "",
        },
        _auto_executed: true,
      }],
    });

    renderChatPage();

    const textarea = document.querySelector("textarea.chat-input") as HTMLTextAreaElement;
    const sendBtn = document.querySelector(".btn-chat-send") as HTMLButtonElement;
    fireEvent.change(textarea, { target: { value: "crash python" } });
    fireEvent.click(sendBtn);

    await screen.findByText("❌ Failed");
    expect(screen.queryByText("auto")).not.toBeInTheDocument();
  });

  it("marks synthetic-declared sandbox crashes as failed", async () => {
    vi.mocked(getStoredApiKeys).mockReturnValue({ openai: "sk-openai-test" });
    vi.mocked(sendChatMessage).mockResolvedValueOnce({
      reply: "The sandbox failed.",
      actions: [{
        action: "run_python",
        tool_result: {
          success: false,
          error: "MemoryError: process hit its address-space limit",
          error_class: "oom",
          __tool_status__: "FAILED",
          data_origin: "synthetic",
          __do_not_claim__: true,
          stdout: "",
          stderr: "",
        },
        _auto_executed: true,
      }],
    });

    renderChatPage();

    const textarea = document.querySelector("textarea.chat-input") as HTMLTextAreaElement;
    const sendBtn = document.querySelector(".btn-chat-send") as HTMLButtonElement;
    fireEvent.change(textarea, { target: { value: "synthetic crash" } });
    fireEvent.click(sendBtn);

    await screen.findByText("❌ Failed");
    expect(screen.queryByText("⚠ SYNTHETIC")).not.toBeInTheDocument();
    expect(screen.getByText(/MemoryError/)).toBeInTheDocument();
  });

  it("marks suppressed run_python fallback as empty", async () => {
    vi.mocked(getStoredApiKeys).mockReturnValue({ openai: "sk-openai-test" });
    vi.mocked(sendChatMessage).mockResolvedValueOnce({
      reply: "No citeable data was returned.",
      actions: [{
        action: "run_python",
        tool_result: {
          __tool_status__: "EMPTY",
          __do_not_claim__: true,
          data_origin: "unavailable",
          analysis_status: "empty",
          success: true,
          stdout: "",
        },
        _auto_executed: true,
      }],
    });

    renderChatPage();

    const textarea = document.querySelector("textarea.chat-input") as HTMLTextAreaElement;
    const sendBtn = document.querySelector(".btn-chat-send") as HTMLButtonElement;
    fireEvent.change(textarea, { target: { value: "fallback after failed data" } });
    fireEvent.click(sendBtn);

    await screen.findByText("∅ Empty");
    expect(screen.getByText("Tool returned no data")).toBeInTheDocument();
  });

  it("surfaces provenance controls on auto-executed tool results", async () => {
    vi.mocked(getStoredApiKeys).mockReturnValue({ openai: "sk-openai-test" });
    vi.mocked(sendChatMessage).mockResolvedValueOnce({
      reply: "Gaia result ready.",
      actions: [{
        action: "run_adql",
        tool_result: {
          row_count: 1,
          columns: ["source_id", "parallax"],
          provenance: {
            datasets: [{
              service_key: "gaia",
              service_name: "Gaia DR3",
              archive_version: "Gaia DR3",
              ivoid: "ivo://esavo/gaia/dr3",
              article: "2023A&A...674A...1G",
              publisher: "European Space Agency / Gaia Archive",
              credits_page_url: "https://www.cosmos.esa.int/web/gaia-users/archive/credits",
              source_authority: "datacenter_non_standard_tag",
            }],
            field_bibcodes: {
              columns: {
                plx_bibcode: ["2020yCat.1350....0G"],
              },
            },
          },
        },
        _auto_executed: true,
      }],
    });

    renderChatPage();

    const textarea = document.querySelector("textarea.chat-input") as HTMLTextAreaElement;
    const sendBtn = document.querySelector(".btn-chat-send") as HTMLButtonElement;
    fireEvent.change(textarea, { target: { value: "query Gaia with provenance" } });
    fireEvent.click(sendBtn);

    await screen.findByText("Data Sources");
    expect(screen.getAllByText("Gaia DR3").length).toBeGreaterThan(0);
    expect(screen.getByText("2023A&A...674A...1G")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Copy Acknowledgement" })).toBeInTheDocument();
  });

  it("renders unavailable sources as maintenance rather than failed", async () => {
    vi.mocked(getStoredApiKeys).mockReturnValue({ openai: "sk-openai-test" });
    vi.mocked(sendChatMessage).mockResolvedValueOnce({
      reply: "SDSS is temporarily unavailable.",
      actions: [{
        action: "run_sdss_sql",
        tool_result: {
          __tool_status__: "UNAVAILABLE",
          __do_not_claim__: true,
          data_origin: "unavailable",
          analysis_status: "failed",
          error: "Connector(s) under maintenance during the provenance v2 rollout: sdss.",
          unavailable_sources: ["sdss"],
          available_alternatives: ["vizier", "gaia", "simbad", "ned", "2mass", "alma"],
        },
        _auto_executed: true,
      }],
    });

    renderChatPage();

    const textarea = document.querySelector("textarea.chat-input") as HTMLTextAreaElement;
    const sendBtn = document.querySelector(".btn-chat-send") as HTMLButtonElement;
    fireEvent.change(textarea, { target: { value: "query SDSS" } });
    fireEvent.click(sendBtn);

    await screen.findByText("Unavailable");
    expect(screen.getByText("Tool or source unavailable")).toBeInTheDocument();
    expect(screen.getByText(/Available alternatives: vizier, gaia, simbad, ned, 2mass, alma/)).toBeInTheDocument();
    expect(screen.queryByText("❌ Failed")).not.toBeInTheDocument();
    expect(screen.queryByText(/Error: Connector/)).not.toBeInTheDocument();
  });

  it("shows attempted tool process before an honest abstention card", async () => {
    vi.mocked(getStoredApiKeys).mockReturnValue({ openai: "sk-openai-test" });
    vi.mocked(sendChatMessage).mockImplementationOnce(async (
      _history,
      _context,
      onThinking,
    ) => {
      onThinking?.({
        type: "honest_abstention",
        payload: {
          reason: "mixed",
          failed_tools: "fit_line_lfr",
          empty_tools: "extract_literature_tables",
          rationale: "The tools did not return citeable measurements.",
          suggested_next_step: "Try a paper with machine-readable tables.",
        },
      });
      return {
        reply: "No unsupported numerical claims were made.",
        actions: [
          {
            action: "extract_literature_tables",
            tool_result: {
              __tool_status__: "EMPTY",
              row_count: 0,
              error: "No usable tables found",
            },
            _auto_executed: true,
          },
          {
            action: "fit_line_lfr",
            tool_result: {
              __tool_status__: "FAILED",
              error: "No cached line measurements found",
            },
            _auto_executed: true,
          },
        ],
      };
    });

    renderChatPage();

    const textarea = document.querySelector("textarea.chat-input") as HTMLTextAreaElement;
    const sendBtn = document.querySelector(".btn-chat-send") as HTMLButtonElement;
    fireEvent.change(textarea, { target: { value: "run unsupported paper analysis" } });
    fireEvent.click(sendBtn);

    await screen.findByText(/Process before honest failure/);
    expect(screen.getByText(/2 tool attempts are shown below/)).toBeInTheDocument();
    expect(screen.getByText(/2 no-data/)).toBeInTheDocument();
    expect(screen.getByText(/Honest reply/)).toBeInTheDocument();
    expect(screen.getAllByText("extract_literature_tables").length).toBeGreaterThan(0);
    expect(screen.getAllByText("fit_line_lfr").length).toBeGreaterThan(0);
  });

  it("shows signed-in user tools in the chat sidebar and prepares a run prompt", async () => {
    vi.mocked(getStoredApiKeys).mockReturnValue({ openai: "sk-openai-test" });
    authState.user = {
      id: "user-tools-owner",
      username: "tool-user",
      email: "tool-user@example.com",
      subscription_tier: "solo",
      stripe_customer_id: null,
      display_name: "Tool User",
      avatar_url: null,
      google_linked: false,
    };
    vi.mocked(listUserTools).mockResolvedValueOnce([
      {
        tool_id: "quick_simbad_lookup",
        display_name: "Quick SIMBAD lookup",
        description: "Search a target in SIMBAD using a saved tool macro.",
        input_schema: {
          type: "object",
          properties: { target: { type: "string" } },
          required: ["target"],
          additionalProperties: false,
        },
        steps: [{
          tool_name: "search_objects",
          input: { query: "{{target}}", sources: ["simbad"] },
        }],
      },
    ]);

    renderChatPage();

    const toolButton = await screen.findByRole("button", { name: /Quick SIMBAD lookup/i });
    fireEvent.click(toolButton);

    const textarea = document.querySelector("textarea.chat-input") as HTMLTextAreaElement;
    expect(textarea.value).toContain("Run my saved user tool `quick_simbad_lookup`");
    expect(textarea.value).toContain('"target": ""');
  });
});


describe("NextStepsPanel (W6 PART W) next-step actions", () => {
  it("exports NEXT_STEPS_PANEL_ACTIONS with Validate assumptions first as the leading action", async () => {
    const { NEXT_STEPS_PANEL_ACTIONS } = await import("../pages/Chat/ChatPage");
    expect(NEXT_STEPS_PANEL_ACTIONS.length).toBe(4);
    expect(NEXT_STEPS_PANEL_ACTIONS[0].label).toBe("Validate assumptions first");
    const prompt = NEXT_STEPS_PANEL_ACTIONS[0].prompt;
    expect(prompt).toMatch(/re-verify each of our key assumptions/i);
    expect(prompt).toMatch(/tool_result supplied the value/);
    expect(prompt).toMatch(/not measured this turn/);
  });

  it("keeps the three legacy next-step actions in place", async () => {
    const { NEXT_STEPS_PANEL_ACTIONS } = await import("../pages/Chat/ChatPage");
    const labels = NEXT_STEPS_PANEL_ACTIONS.map((s) => s.label);
    expect(labels).toContain("Export as notebook");
    expect(labels).toContain("Run sensitivity analysis");
    expect(labels).toContain("Search related literature");
  });
});

/* ── 3B (2026-06-11): chat attachment button — user CSV → fit_line_lfr ── */

describe("ChatPage attachment button", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    authState.user = null;
    localStorage.clear();
    sessionStorage.clear();
  });

  function signIn() {
    authState.user = {
      id: "u1",
      username: "tester",
      email: "t@example.com",
      subscription_tier: "free",
      stripe_customer_id: null,
      display_name: null,
      avatar_url: null,
      google_linked: false,
    };
  }

  it("renders the attach button disabled when signed out", () => {
    renderChatPage();
    const btn = screen.getByRole("button", { name: "chat.attach_file" });
    expect(btn).toBeTruthy();
    expect((btn as HTMLButtonElement).disabled).toBe(true);
    expect(btn.getAttribute("title")).toBe("chat.attach_sign_in");
  });

  it("uploads a selected CSV and steers the composer to fit_line_lfr user_file", async () => {
    signIn();
    vi.mocked(uploadGeneralFile).mockResolvedValue({
      id: "f1",
      filename: "mine.csv",
      path: "uploads/u1/abc_mine.csv",
      size_bytes: 64,
    });
    renderChatPage();
    const fileInput = document.querySelector('input[type="file"]') as HTMLInputElement;
    expect(fileInput).toBeTruthy();
    const file = new File(["source_name,redshift\nA,4.5\n"], "mine.csv", { type: "text/csv" });
    fireEvent.change(fileInput, { target: { files: [file] } });
    await waitFor(() => expect(uploadGeneralFile).toHaveBeenCalledTimes(1));
    // The composer message must reference the stored path and the user_file
    // entry — the auto-send then forwards it (sendChatMessage is mocked).
    await waitFor(() => {
      const sent = vi.mocked(sendChatMessage).mock.calls.length > 0
        ? JSON.stringify(vi.mocked(sendChatMessage).mock.calls[0])
        : (document.querySelector(".chat-input") as HTMLTextAreaElement | null)?.value ?? "";
      expect(sent).toContain("uploads/u1/abc_mine.csv");
      expect(sent).toContain("user_file");
    });
  });

  it("shows an error toast when the CSV upload fails", async () => {
    signIn();
    vi.mocked(uploadGeneralFile).mockRejectedValue(new Error("boom"));
    renderChatPage();
    const fileInput = document.querySelector('input[type="file"]') as HTMLInputElement;
    const file = new File(["x"], "mine.csv", { type: "text/csv" });
    fireEvent.change(fileInput, { target: { files: [file] } });
    await waitFor(() => expect(uploadGeneralFile).toHaveBeenCalledTimes(1));
    await waitFor(() => {
      expect(document.body.textContent).toContain("chat.csv_upload_failed");
    });
  });
});

describe("ChatPage saved evidence flows", () => {
  const historyKey = "astro_chat_history:user:evidence-user";
  const sessionKey = "astro_current_chat_session_id:user:evidence-user";

  function savedReply(content = "This saved run remains incomplete.") {
    return {
      role: "assistant" as const,
      content,
      actions: [{
        action: "run_python",
        _auto_executed: true,
        _tool_call_id: "evidence-tool",
        tool_result: { success: true, stdout: "Recorded tool output" },
      }],
      _validation: { numeric_gate: "blocked", citation_gate: "not_run" },
      _truncated: true,
    };
  }

  function seedHistory() {
    const reply = savedReply();
    localStorage.setItem(historyKey, JSON.stringify([
      { id: "user-message", role: "user", content: "Check the evidence" },
      { id: "assistant-message", ...reply },
    ]));
    return reply;
  }

  async function expectRestoredEvidence(reply: ReturnType<typeof savedReply>) {
    expect(await screen.findByText(reply.content)).toBeInTheDocument();
    expect(screen.getByText(/chat.validation.badge_blocked/)).toBeInTheDocument();
    expect(screen.getByText(/chat.validation.truncated/)).toBeInTheDocument();
    expect(await screen.findByText("Recorded tool output")).toBeInTheDocument();
    await waitFor(() => {
      const stored = JSON.parse(localStorage.getItem(historyKey) || "[]");
      expect(stored.at(-1)).toMatchObject(reply);
    });
  }

  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
    sessionStorage.clear();
    window.history.replaceState(null, "", "/chat");
    vi.mocked(getStoredApiKeys).mockReturnValue({ openai: "sk-openai-test" });
    authState.user = {
      id: "evidence-user",
      username: "evidence-user",
      email: "evidence@example.com",
      subscription_tier: "solo",
      stripe_customer_id: null,
      display_name: null,
      avatar_url: null,
      google_linked: false,
    };
  });

  it.each(["history", "autosave_draft"])("loads evidence from local %s", async (source) => {
    const reply = savedReply();
    localStorage.setItem(`astro_chat_${source}:user:evidence-user`, JSON.stringify([
      { id: "assistant-message", ...reply },
    ]));

    renderChatPage();

    await expectRestoredEvidence(reply);
    expect(loadChatSession).not.toHaveBeenCalled();
    expect(localStorage.getItem("astro_chat_autosave_draft:user:evidence-user")).toBeNull();
  });

  it("saves evidence before validating a paper draft", async () => {
    const reply = seedHistory();
    vi.mocked(saveChatSession).mockResolvedValueOnce({ id: "paper-session" });
    vi.mocked(validatePaperSession).mockResolvedValueOnce({ overall_status: "FAIL", score: 0, checks: [] });
    renderChatPage();

    fireEvent.click(screen.getByRole("button", { name: "Generate Paper Draft" }));

    expect(await screen.findByText("Validation: FAIL (0%)")).toBeInTheDocument();
    expect(validatePaperSession).toHaveBeenCalledExactlyOnceWith("paper-session");
    expect(vi.mocked(saveChatSession).mock.calls[0][0][1]).toEqual(reply);
    await expectRestoredEvidence(reply);
  });

  it("restores snapshot evidence through the collaboration controls", async () => {
    const originalReply = seedHistory();
    localStorage.setItem(sessionKey, "snapshot-session");
    vi.mocked(saveChatSession).mockResolvedValueOnce({ id: "snapshot-session" });
    vi.mocked(listSessionSnapshots).mockResolvedValueOnce([
      { id: "snapshot-1", name: "Before the last run", created_at: null },
    ]);
    vi.mocked(restoreSessionSnapshot).mockResolvedValueOnce({ restored: true });
    const reply = savedReply("The restored snapshot remains incomplete.");
    vi.mocked(loadChatSession).mockResolvedValueOnce({
      id: "snapshot-session", title: "Evidence", messages: [reply],
    });
    renderChatPage();

    fireEvent.click(screen.getByRole("button", { name: "Share / Snapshots" }));
    fireEvent.click(await screen.findByRole("button", { name: "Restore" }));

    await expectRestoredEvidence(reply);
    expect(restoreSessionSnapshot).toHaveBeenCalledExactlyOnceWith("snapshot-session", "snapshot-1");
    expect(vi.mocked(saveChatSession).mock.calls[0][0][1]).toEqual(originalReply);
  });

  it("imports a JSON session without dropping its evidence before replay", async () => {
    const reply = savedReply("The imported run remains incomplete.");
    const payload = { title: "Imported evidence", messages: [reply] };
    vi.mocked(importChatSession).mockResolvedValueOnce({ id: "import-session", title: payload.title, message_count: 1 });
    vi.mocked(loadChatSession).mockResolvedValueOnce({ id: "import-session", ...payload });
    renderChatPage();
    const fileInput = document.createElement("input");
    const createInput = vi.spyOn(document, "createElement").mockReturnValueOnce(fileInput);
    fireEvent.click(screen.getByTitle("chat.import_title"));
    createInput.mockRestore();
    const file = new File([JSON.stringify(payload)], "session.json", { type: "application/json" });
    Object.defineProperty(file, "text", { value: () => Promise.resolve(JSON.stringify(payload)) });

    fireEvent.change(fileInput, { target: { files: [file] } });

    await expectRestoredEvidence(reply);
    expect(importChatSession).toHaveBeenCalledExactlyOnceWith(payload);
    expect(loadChatSession).toHaveBeenCalledExactlyOnceWith("import-session");
  });

  it("rehydrates offloaded figures without losing locally stored validation", async () => {
    const reply = savedReply();
    const fullResult = { success: true, stdout: "Recorded tool output", figures: ["restored-figure"] };
    const serverReply = { ...reply, actions: [{ ...reply.actions[0], tool_result: fullResult }] };
    localStorage.setItem(historyKey, JSON.stringify([{
      id: "figure-message",
      ...reply,
      actions: [{ ...reply.actions[0], tool_result: { __figures_offloaded__: 1, figures: [] } }],
    }]));
    localStorage.setItem(sessionKey, "figure-session");
    vi.mocked(loadChatSession).mockResolvedValueOnce({
      id: "figure-session", title: "Figures", messages: [serverReply],
    });

    renderChatPage();

    await expectRestoredEvidence(serverReply);
    expect(loadChatSession).toHaveBeenCalledExactlyOnceWith("figure-session");
  });
});
