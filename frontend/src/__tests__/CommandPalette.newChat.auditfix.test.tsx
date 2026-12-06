/**
 * Audit regression: the command palette's "New Chat" must start a fresh chat
 * when the chat page is already open. It used to set a boot-time flag and
 * navigate to the route that was already mounted, so nothing happened.
 */
import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { BrowserRouter } from "react-router-dom";

Element.prototype.scrollIntoView = vi.fn();

vi.mock("../i18n", () => ({
  I18nProvider: ({ children }: { children: React.ReactNode }) => children,
  useI18n: () => ({ lang: "en" as const, setLang: () => {}, t: (key: string) => key }),
  t: (key: string) => key,
}));

vi.mock("../context/AuthContext", () => ({
  useAuth: () => ({ user: null, loading: false, logout: vi.fn() }),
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
import CommandPalette from "../components/CommandPalette";

describe("command palette New Chat (audit regression)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
    sessionStorage.clear();
    window.history.replaceState(null, "", "/chat");
  });

  it("starts a fresh chat while the chat page is already open", async () => {
    localStorage.setItem("astro_chat_history:anon", JSON.stringify([
      { id: "old-user", role: "user", content: "Old question" },
      { id: "old-reply", role: "assistant", content: "Old answer" },
    ]));

    render(
      <BrowserRouter>
        <CommandPalette />
        <ChatPage />
      </BrowserRouter>,
    );
    expect(await screen.findByText("Old answer")).toBeInTheDocument();
    expect(screen.queryByTestId("fresh-chat-ready")).not.toBeInTheDocument();

    fireEvent.keyDown(window, { key: "k", ctrlKey: true });
    fireEvent.click(await screen.findByText("cmd.new_chat"));

    await waitFor(() => expect(screen.getByTestId("fresh-chat-ready")).toBeInTheDocument());
    expect(screen.queryByText("Old answer")).not.toBeInTheDocument();
    // The boot-time flag is consumed, so a later reload does not wipe a chat.
    expect(localStorage.getItem("astro_chat_new_session")).toBeNull();
  });
});
