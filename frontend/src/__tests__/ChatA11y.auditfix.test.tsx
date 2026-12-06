/**
 * Audit regression (accessibility quick pass on the chat UI):
 *  - the streaming status is exposed through a polite live region;
 *  - the row checkboxes of a search-result table have accessible names;
 *  - the result dialogs are announced as dialogs.
 * The keyboard-reachable chat title is covered by the "title rename" case in
 * ChatPage.sessionSave.auditfix.test.tsx, which has the page harness.
 */
import { createRef } from "react";
import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";

vi.mock("../i18n", () => ({ useI18n: () => ({ lang: "en", t: (key: string) => key }) }));
vi.mock("react-plotly.js", () => ({ __esModule: true, default: () => <div data-testid="mock-plot" /> }));
vi.mock("../api/client", () => ({
  searchADS: vi.fn(async () => []),
  getBibTeX: vi.fn(),
  logOperation: vi.fn(),
  isAuthenticated: () => true,
}));
vi.mock("../hooks/useConversationProvenance", () => ({ useConversationProvenance: () => ({}) }));

import { ChatMessageList } from "../pages/Chat/ChatMessageList";
import { ActionResult } from "../pages/Chat/ActionResultViews";
import type { DisplayMessage } from "../pages/Chat/chatMessages";

function renderList(messages: DisplayMessage[], loading: boolean) {
  return render(
    <ChatMessageList
      messages={messages}
      loading={loading}
      executingActions={new Set()}
      conversationProvenance={{} as never}
      messagesEndRef={createRef<HTMLDivElement>()}
      setInput={() => {}}
      showToast={() => {}}
      handleSend={async () => {}}
      handleNewChat={() => {}}
      handleExecuteAction={async () => {}}
    />,
  );
}

describe("chat streaming status live region (audit regression)", () => {
  it("keeps a polite live region mounted and fills it while a reply is being generated", () => {
    const user: DisplayMessage = { id: "u1", role: "user", content: "What is H0?" };
    const view = renderList([user], false);
    const region = view.container.querySelector('[data-chat-status][aria-live="polite"]');

    // Mounted before anything happens, so the later change is announced.
    expect(region).not.toBeNull();
    expect(region).toHaveTextContent("");

    view.rerender(
      <ChatMessageList
        messages={[user]}
        loading
        executingActions={new Set()}
        conversationProvenance={{} as never}
        messagesEndRef={createRef<HTMLDivElement>()}
        setInput={() => {}}
        showToast={() => {}}
        handleSend={async () => {}}
        handleNewChat={() => {}}
        handleExecuteAction={async () => {}}
      />,
    );
    expect(view.container.querySelector("[data-chat-status]")).toHaveTextContent("chat.ui.thinking");
  });

  it("announces the state of a pending reply", () => {
    const pending: DisplayMessage = {
      id: "a1", role: "assistant", content: "", _pending: { started_at: Date.now() },
      _thinking: [{ kind: "status", text: "Working" }],
    } as DisplayMessage;
    renderList([{ id: "u1", role: "user", content: "Go" }, pending], false);

    expect(screen.getByText("chat.ui.thinking").closest("[aria-live]")).toHaveAttribute("aria-live", "polite");
  });
});

describe("search result table and dialogs (audit regression)", () => {
  const result = {
    type: "search_results",
    data: [
      { name: "M31", source: "simbad", ra: 10.6847, dec: 41.2687 },
      { name: "M33", source: "simbad", ra: 23.4621, dec: 30.6599 },
    ],
  };

  it("names the row checkboxes", () => {
    render(<ActionResult result={result} />);

    expect(screen.getByRole("checkbox", { name: "Select all rows" })).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: "Select M31" })).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: "Select M33" })).toBeInTheDocument();
  });

  it("exposes the references and statistics overlays as labelled dialogs", async () => {
    render(<ActionResult result={result} />);
    fireEvent.click(screen.getByRole("checkbox", { name: "Select M31" }));

    fireEvent.click(screen.getByRole("button", { name: "Cite" }));
    const references = await screen.findByRole("dialog", { name: "References for M31" });
    expect(references).toHaveAttribute("aria-modal", "true");
    fireEvent.click(screen.getByRole("button", { name: "Close" }));

    fireEvent.click(screen.getByRole("button", { name: "Statistics" }));
    expect(screen.getByRole("dialog")).toHaveAttribute("aria-modal", "true");
  });
});
