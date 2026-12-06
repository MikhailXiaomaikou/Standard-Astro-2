/**
 * Audit regressions for chat session persistence (ChatPage).
 *
 * - A debounced save belongs to the session it was taken from. Switching
 *   sessions inside the debounce window must neither drop that save nor let
 *   its late response rebind the page to the old session id (the backend
 *   replaces a session's messages wholesale, so a wrong id is data loss).
 * - The header never reports "Saved" when the server did not take the save.
 * - Refresh-resume adopts a reply only for the same turn, never for an
 *   earlier turn that happens to share the prompt text.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { BrowserRouter } from "react-router-dom";

Element.prototype.scrollIntoView = vi.fn();

vi.mock("../i18n", () => ({
  I18nProvider: ({ children }: { children: React.ReactNode }) => children,
  useI18n: () => ({ lang: "en" as const, setLang: () => {}, t: (key: string) => key }),
  t: (key: string) => key,
}));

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

vi.mock("../context/AuthContext", () => ({
  useAuth: () => ({ user: authState.user, loading: false, logout: vi.fn() }),
}));

vi.mock("../hooks/useTracking", () => ({
  useTracking: () => ({ track: vi.fn(), sessionId: "s", setCurrentPage: vi.fn(), getEventCount: () => 0 }),
}));

vi.mock("../utils/workspaceCache", () => ({
  findWorkspaceFile: () => undefined,
  readWorkspaceCache: () => [],
  registerWorkspaceExport: () => [],
}));

vi.mock("react-plotly.js", () => ({ __esModule: true, default: () => <div data-testid="mock-plot" /> }));

vi.mock("../components/chat/MarkdownText", () => ({
  __esModule: true,
  default: ({ content }: { content: string }) => <div>{content}</div>,
}));

vi.mock("../api/researchTasks", () => ({
  createTask: vi.fn(),
  getTask: vi.fn(),
  listTasks: vi.fn(async () => ({ items: [], total: 0 })),
  getTaskEvents: async () => ({ items: [], next_seq: 0 }),
  taskError: (_error: unknown, fallback: string) => fallback,
}));

vi.mock("../api/userTools", () => ({ listUserTools: vi.fn(() => Promise.resolve([])) }));

vi.mock("../api/client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../api/client")>();
  return {
    ...actual,
    sendChatMessage: vi.fn(),
    saveChatSession: vi.fn(),
    listChatSessions: vi.fn(() => Promise.resolve([])),
    loadChatSession: vi.fn(),
    logOperation: vi.fn(),
    getStoredApiKeys: vi.fn(() => ({ anthropic: "sk-ant-test" })),
    getRuntimeConfig: vi.fn(() => Promise.resolve({ focus: "cosmology", research_tasks_enabled: false })),
    getAIBackendStatus: vi.fn(() => Promise.resolve({ configured_backends: ["anthropic"], needs_setup: false })),
  };
});

import ChatPage from "../pages/Chat/ChatPage";
import {
  listChatSessions,
  loadChatSession,
  saveChatSession,
  sendChatMessage,
  type PersistedChatMessage,
} from "../api/client";

const USER = {
  id: "u1",
  username: "u1",
  email: "u1@example.com",
  subscription_tier: "solo",
  stripe_customer_id: null,
  display_name: null,
  avatar_url: null,
  google_linked: false,
};
const HISTORY_KEY = "astro_chat_history:user:u1";
const SESSION_KEY = "astro_current_chat_session_id:user:u1";

function renderChatPage() {
  return render(
    <BrowserRouter>
      <ChatPage />
    </BrowserRouter>,
  );
}

async function sendTurn(prompt: string, reply: string) {
  const input = screen.getByLabelText("chat.ui.message_input");
  fireEvent.change(input, { target: { value: prompt } });
  fireEvent.click(screen.getByRole("button", { name: "chat.ui.send" }));
  expect(await screen.findByText(reply)).toBeInTheDocument();
}

function saveCalls(): Array<{ text: string; sessionId: string | undefined }> {
  return vi.mocked(saveChatSession).mock.calls.map(([messages, sessionId]) => ({
    text: (messages as PersistedChatMessage[]).map((message) => message.content).join(" | "),
    sessionId,
  }));
}

describe("ChatPage session persistence (audit regressions)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
    sessionStorage.clear();
    window.history.replaceState(null, "", "/chat");
    authState.user = USER;
    vi.useFakeTimers({ shouldAdvanceTime: true });
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("never writes one session's messages under another session's id after a switch inside the debounce window", async () => {
    localStorage.setItem(HISTORY_KEY, JSON.stringify([
      { id: "a-user", role: "user", content: "A question" },
      { id: "a-reply", role: "assistant", content: "A answer" },
    ]));
    localStorage.setItem(SESSION_KEY, "session-a");
    vi.mocked(listChatSessions).mockResolvedValue([
      { id: "session-a", title: "Session A", message_count: 2, updated_at: "2026-12-01T00:00:00Z" },
      { id: "session-b", title: "Session B", message_count: 2, updated_at: "2026-12-01T00:00:00Z" },
    ]);
    vi.mocked(loadChatSession).mockResolvedValue({
      id: "session-b",
      title: "Session B",
      messages: [{ role: "user", content: "B question" }, { role: "assistant", content: "B answer" }],
    });
    vi.mocked(sendChatMessage)
      .mockResolvedValueOnce({ reply: "A follow-up answer", actions: [] })
      .mockResolvedValueOnce({ reply: "B follow-up answer", actions: [] });
    vi.mocked(saveChatSession).mockImplementation(async (_messages, sessionId) => ({
      id: sessionId ?? "server-created",
      title: "saved",
    }));

    renderChatPage();
    expect(await screen.findByText("A answer")).toBeInTheDocument();

    // Edit session A; its save is now waiting in the 5 s debounce window.
    await sendTurn("A follow-up", "A follow-up answer");

    // Switch to session B before the debounce timer fires.
    fireEvent.click(await screen.findByTitle("Session B"));
    expect(await screen.findByText("B answer")).toBeInTheDocument();

    // The timer (and any late response of A's save) fires while B is shown.
    await act(async () => { await vi.advanceTimersByTimeAsync(6000); });

    // Next save: a turn in session B.
    await sendTurn("B follow-up", "B follow-up answer");
    await act(async () => { await vi.advanceTimersByTimeAsync(6000); });

    const calls = saveCalls();
    for (const call of calls) {
      if (call.text.includes("A question")) expect(call.sessionId).toBe("session-a");
      if (call.text.includes("B question")) expect(call.sessionId).toBe("session-b");
      expect(call.text.includes("A question") && call.text.includes("B question")).toBe(false);
    }
    // A's edit reached the server under A's id, B's under B's id.
    expect(calls).toContainEqual({
      text: "A question | A answer | A follow-up | A follow-up answer",
      sessionId: "session-a",
    });
    expect(calls).toContainEqual({
      text: "B question | B answer | B follow-up | B follow-up answer",
      sessionId: "session-b",
    });
    expect(localStorage.getItem(SESSION_KEY)).toBe("session-b");
  });

  it("saves the previous chat under its own id when a new chat starts inside the debounce window", async () => {
    vi.mocked(sendChatMessage).mockResolvedValueOnce({ reply: "First answer", actions: [] });
    let resolveSave: (value: { id: string; title?: string }) => void = () => {};
    vi.mocked(saveChatSession).mockImplementation(() => new Promise((resolve) => { resolveSave = resolve; }));

    renderChatPage();
    await sendTurn("First question", "First answer");

    fireEvent.click(screen.getByRole("button", { name: "chat.new_chat" }));
    await waitFor(() => expect(screen.getByTestId("fresh-chat-ready")).toBeInTheDocument());
    await act(async () => { await vi.advanceTimersByTimeAsync(6000); });

    // The unsaved turn was not dropped.
    expect(saveCalls()).toEqual([{ text: "First question | First answer", sessionId: undefined }]);

    // Its late response must not bind the fresh chat to the old session.
    await act(async () => { resolveSave({ id: "old-session", title: "First question" }); });
    expect(screen.getByTestId("fresh-chat-ready")).toBeInTheDocument();
    expect(localStorage.getItem(SESSION_KEY)).toBeNull();
  });

  it("continues a saved session opened after New chat instead of discarding its history", async () => {
    vi.mocked(listChatSessions).mockResolvedValue([
      { id: "session-b", title: "Session B", message_count: 2, updated_at: "2026-12-01T00:00:00Z" },
    ]);
    vi.mocked(loadChatSession).mockResolvedValue({
      id: "session-b",
      title: "Session B",
      messages: [{ role: "user", content: "B question" }, { role: "assistant", content: "B answer" }],
    });
    vi.mocked(sendChatMessage).mockResolvedValueOnce({ reply: "B follow-up answer", actions: [] });
    vi.mocked(saveChatSession).mockImplementation(async (_messages, sessionId) => ({ id: sessionId ?? "server-created" }));

    renderChatPage();
    fireEvent.click(screen.getByRole("button", { name: "chat.new_chat" }));
    fireEvent.click(await screen.findByTitle("Session B"));
    expect(await screen.findByText("B answer")).toBeInTheDocument();

    await sendTurn("B follow-up", "B follow-up answer");
    await act(async () => { await vi.advanceTimersByTimeAsync(6000); });

    expect(screen.getByText("B answer")).toBeInTheDocument();
    expect(saveCalls()).toEqual([{
      text: "B question | B answer | B follow-up | B follow-up answer",
      sessionId: "session-b",
    }]);
  });

  it("does not report Saved when the server rejected the save", async () => {
    localStorage.setItem(HISTORY_KEY, JSON.stringify([
      { id: "a-user", role: "user", content: "A question" },
      { id: "a-reply", role: "assistant", content: "A answer" },
    ]));
    localStorage.setItem(SESSION_KEY, "session-a");
    vi.mocked(sendChatMessage).mockResolvedValueOnce({ reply: "A follow-up answer", actions: [] });
    vi.mocked(saveChatSession).mockRejectedValue(new Error("Request failed with status code 503"));

    renderChatPage();
    await sendTurn("A follow-up", "A follow-up answer");
    await act(async () => { await vi.advanceTimersByTimeAsync(6000); });

    expect(saveChatSession).toHaveBeenCalled();
    expect(screen.queryByText(/chat\.ui\.saved$/)).not.toBeInTheDocument();
    expect(screen.getByText(/chat\.ui\.save_local_only/)).toBeInTheDocument();
    // The session binding is still the server session, not a device-local id.
    expect(localStorage.getItem(SESSION_KEY)).toBe("session-a");

    // A manual save reports the real outcome as well.
    fireEvent.click(screen.getByRole("button", { name: "chat.save" }));
    expect(await screen.findByText("chat.ui.save_failed_toast")).toBeInTheDocument();
    expect(screen.queryByText("chat.ui.saved_chat")).not.toBeInTheDocument();

    // The failed save is retried and the indicator recovers once it lands.
    vi.mocked(saveChatSession).mockResolvedValue({ id: "session-a", title: "A question" });
    await act(async () => { await vi.advanceTimersByTimeAsync(60000); });
    await waitFor(() => expect(screen.getByText(/chat\.ui\.saved$/)).toBeInTheDocument());
    expect(saveCalls().at(-1)).toEqual({
      text: "A question | A answer | A follow-up | A follow-up answer",
      sessionId: "session-a",
    });
  });

  it("confirms a manual save only after the server stored the current messages", async () => {
    localStorage.setItem(HISTORY_KEY, JSON.stringify([
      { id: "a-user", role: "user", content: "A question" },
      { id: "a-reply", role: "assistant", content: "A answer" },
    ]));
    vi.mocked(saveChatSession).mockResolvedValue({ id: "session-new", title: "A question" });

    renderChatPage();
    expect(await screen.findByText("A answer")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "chat.save" }));

    expect(await screen.findByText("chat.ui.saved_chat")).toBeInTheDocument();
    expect(saveCalls()).toEqual([{ text: "A question | A answer", sessionId: undefined }]);
    await waitFor(() => expect(localStorage.getItem(SESSION_KEY)).toBe("session-new"));
  });
});

describe("ChatPage refresh-resume (audit regression)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
    sessionStorage.clear();
    window.history.replaceState(null, "", "/chat");
    authState.user = USER;
  });

  it("does not adopt the reply of an earlier turn that used the same prompt", async () => {
    localStorage.setItem(HISTORY_KEY, JSON.stringify([
      { id: "u-1", role: "user", content: "Run it again", _turn_id: "turn-1" },
      { id: "r-1", role: "assistant", content: "First run: H0 = 67.4", _turn_id: "turn-1" },
      { id: "u-2", role: "user", content: "Run it again", _turn_id: "turn-2" },
      { id: "pending", role: "assistant", content: "", _pending: { started_at: Date.now() }, _turn_id: "turn-2" },
    ]));
    localStorage.setItem(SESSION_KEY, "session-a");
    // The server only holds the first turn; the second never finished.
    vi.mocked(loadChatSession).mockResolvedValueOnce({
      id: "session-a",
      title: "Runs",
      messages: [
        { role: "user", content: "Run it again", _turn_id: "turn-1" },
        { role: "assistant", content: "First run: H0 = 67.4", _turn_id: "turn-1" },
      ],
    });

    renderChatPage();
    await waitFor(() => expect(loadChatSession).toHaveBeenCalledExactlyOnceWith("session-a"));
    await act(async () => { await Promise.resolve(); });

    expect(screen.getAllByText("First run: H0 = 67.4")).toHaveLength(1);
    expect(screen.getByText("chat.ui.reconnecting")).toBeInTheDocument();
  });

  it("adopts the server reply that carries the pending turn's id", async () => {
    localStorage.setItem(HISTORY_KEY, JSON.stringify([
      { id: "u-1", role: "user", content: "Run it again", _turn_id: "turn-1" },
      { id: "r-1", role: "assistant", content: "First run: H0 = 67.4", _turn_id: "turn-1" },
      { id: "u-2", role: "user", content: "Run it again", _turn_id: "turn-2" },
      { id: "pending", role: "assistant", content: "", _pending: { started_at: Date.now() }, _turn_id: "turn-2" },
    ]));
    localStorage.setItem(SESSION_KEY, "session-a");
    vi.mocked(loadChatSession).mockResolvedValueOnce({
      id: "session-a",
      title: "Runs",
      messages: [
        { role: "user", content: "Run it again", _turn_id: "turn-1" },
        { role: "assistant", content: "First run: H0 = 67.4", _turn_id: "turn-1" },
        { role: "user", content: "Run it again", _turn_id: "turn-2" },
        { role: "assistant", content: "Second run: H0 = 67.6", _turn_id: "turn-2" },
      ],
    });

    renderChatPage();

    expect(await screen.findByText("Second run: H0 = 67.6")).toBeInTheDocument();
    expect(screen.getAllByText("First run: H0 = 67.4")).toHaveLength(1);
    expect(screen.queryByText("chat.ui.reconnecting")).not.toBeInTheDocument();
  });

  it("tags both messages of a new turn with one turn id and persists it", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      vi.mocked(sendChatMessage).mockResolvedValueOnce({ reply: "Answer", actions: [] });
      vi.mocked(saveChatSession).mockResolvedValue({ id: "session-new", title: "Question" });

      renderChatPage();
      await sendTurn("Question", "Answer");
      await act(async () => { await vi.advanceTimersByTimeAsync(6000); });

      const [messages] = vi.mocked(saveChatSession).mock.calls[0];
      const [userMessage, reply] = messages as PersistedChatMessage[];
      expect(typeof userMessage._turn_id).toBe("string");
      expect(userMessage._turn_id).toBeTruthy();
      expect(reply._turn_id).toBe(userMessage._turn_id);
    } finally {
      vi.useRealTimers();
    }
  });
});

describe("ChatPage title rename (audit regression, accessibility)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
    sessionStorage.clear();
    window.history.replaceState(null, "", "/chat");
    authState.user = USER;
  });

  it("offers a real button to rename the chat and labels the title field", async () => {
    vi.mocked(listChatSessions).mockResolvedValue([
      { id: "session-b", title: "Session B", message_count: 2, updated_at: "2026-12-01T00:00:00Z" },
    ]);
    vi.mocked(loadChatSession).mockResolvedValue({
      id: "session-b",
      title: "Session B",
      messages: [{ role: "user", content: "B question" }, { role: "assistant", content: "B answer" }],
    });

    renderChatPage();
    fireEvent.click(await screen.findByTitle("Session B"));
    expect(await screen.findByText("B answer")).toBeInTheDocument();

    // A native button: focusable and activated by Enter/Space without extra handlers.
    const rename = screen.getByRole("button", { name: "chat.ui.rename_chat" });
    expect(rename.tagName).toBe("BUTTON");
    expect(rename).toHaveAttribute("type", "button");
    fireEvent.click(rename);

    const field = screen.getByRole("textbox", { name: "chat.ui.chat_title" });
    expect(field).toHaveValue("Session B");
  });
});
