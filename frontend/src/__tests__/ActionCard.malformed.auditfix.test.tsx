/**
 * Audit regression: a malformed tool result (or stored message) must not
 * take down the whole chat page. Each tool card and each message renders
 * inside its own error boundary and falls back to a compact card that still
 * shows the result's raw status, so a failed or synthetic result is never
 * silently hidden.
 */
import { createRef } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import type { ChatAction } from "../api/client";

vi.mock("react-plotly.js", () => ({ __esModule: true, default: () => <div data-testid="mock-plot" /> }));
vi.mock("../i18n", () => ({
  I18nProvider: ({ children }: { children: React.ReactNode }) => children,
  useI18n: () => ({ lang: "en" as const, setLang: () => {}, t: (key: string) => key }),
  t: (key: string) => key,
}));
vi.mock("../components/chat/MarkdownText", () => ({
  __esModule: true,
  default: ({ content }: { content: string }) => <div>{content}</div>,
}));

import { ActionCard } from "../pages/Chat/ActionCard";
import { ChatMessageList } from "../pages/Chat/ChatMessageList";
import { deserializeDisplayMessage } from "../pages/Chat/chatMessages";
import { useConversationProvenance } from "../hooks/useConversationProvenance";
import type { DisplayMessage } from "../pages/Chat/chatMessages";

// A result whose body throws while rendering, whatever the renderer tolerates:
// only the result view reads `figures`.
function unrenderable(result: Record<string, unknown>): Record<string, unknown> {
  return Object.defineProperty({ ...result }, "figures", {
    enumerable: false,
    get() {
      throw new Error("result body cannot be rendered");
    },
  });
}

// Shapes a backend bug, a truncated stream or a hand-edited import can produce.
const MALFORMED_ACTIONS: Record<string, Record<string, unknown>> = {
  "search sources is a string": { action: "search", query: "m31", sources: "simbad" },
  "pipeline nodes is an object": { action: "run_pipeline", nodes: { a: 1 } },
  "generated dag nodes is a string": { action: "generate_pipeline", dag: { nodes: "x" } },
  "pipeline modifications is a string": { action: "modify_pipeline", modifications: "x" },
  "mcmc tensions contain null": {
    action: "fit_cosmology_mcmc",
    _auto_executed: true,
    tool_result: { success: true, chain_tier: "blocked", pairwise_tensions: [null], parameters: { H0: 5 } },
  },
  "mcmc chain files is a string": {
    action: "run_cosmology_likelihood_chain",
    _auto_executed: true,
    tool_result: { success: true, parameters: "oops", chain_downloads: { files: "x", status: "persisted" } },
  },
  "adql columns is a number": {
    action: "run_adql",
    _auto_executed: true,
    tool_result: { success: true, rows: "oops", columns: 7, row_count: "x" },
  },
  "python figures is a string": {
    action: "run_python",
    _auto_executed: true,
    tool_result: { success: true, figures: "oops", stdout: 5, variables: "x" },
  },
  "python stdout is an object": {
    action: "run_python",
    _auto_executed: true,
    tool_result: { success: true, figures: [null, 5, { data: "x" }], stdout: { a: 1 } },
  },
  "literature papers contain null": {
    action: "search_literature",
    _auto_executed: true,
    tool_result: { success: true, papers: [null, 5], results: [null] },
  },
  "dataset list contains null": {
    action: "list_cosmology_datasets",
    _auto_executed: true,
    tool_result: { success: true, datasets: [null, 5] },
  },
  "likelihood datasets contain null": {
    action: "build_cosmology_likelihood",
    _auto_executed: true,
    tool_result: { success: true, datasets: [null], components: "x", likelihood: 4 },
  },
  "robustness matrix contains null": {
    action: "run_cosmology_robustness_matrix",
    _auto_executed: true,
    tool_result: { success: true, matrix: [null], cells: "x", runs: [null] },
  },
};

function renderCard(action: Record<string, unknown>, result?: Record<string, unknown>) {
  return render(
    <MemoryRouter>
      <ActionCard action={action as unknown as ChatAction} index={0} result={result} executing={false} onExecute={() => {}} />
    </MemoryRouter>,
  );
}

function MessageList({ messages }: { messages: DisplayMessage[] }) {
  const conversationProvenance = useConversationProvenance(messages);
  return (
    <MemoryRouter>
      <ChatMessageList
        messages={messages}
        loading={false}
        executingActions={new Set()}
        conversationProvenance={conversationProvenance}
        messagesEndRef={createRef<HTMLDivElement>()}
        setInput={() => {}}
        showToast={() => {}}
        handleSend={async () => {}}
        handleNewChat={() => {}}
        handleExecuteAction={async () => {}}
      />
    </MemoryRouter>
  );
}

describe("malformed tool results do not crash the chat (audit regression)", () => {
  beforeEach(() => {
    // React logs every error a boundary catches; keep the test output readable.
    vi.spyOn(console, "error").mockImplementation(() => {});
  });
  afterEach(() => vi.restoreAllMocks());

  it.each(Object.keys(MALFORMED_ACTIONS))("renders a card instead of throwing: %s", (name) => {
    expect(() => renderCard(MALFORMED_ACTIONS[name])).not.toThrow();
    expect(document.querySelector(".chat-action-card")).not.toBeNull();
  });

  it("keeps the partial-failure status visible when the result body cannot be rendered", () => {
    renderCard({
      action: "run_python",
      _auto_executed: true,
      tool_result: unrenderable({ success: true, __tool_status__: "PARTIAL", error_class: "timeout" }),
    });

    expect(screen.getByText("⚠ Partial")).toBeInTheDocument();
    const fallback = screen.getByRole("alert");
    expect(fallback).toHaveTextContent("chat.card.render_failed");
    expect(fallback).toHaveTextContent("__tool_status__=PARTIAL");
    expect(fallback).toHaveTextContent("success=true");
    expect(fallback).toHaveTextContent("error_class=timeout");
  });

  it("keeps the synthetic marker visible when the result body cannot be rendered", () => {
    renderCard({
      action: "run_python",
      _auto_executed: true,
      tool_result: unrenderable({ success: true, __tool_status__: "SYNTHETIC", data_origin: "synthetic" }),
    });

    expect(screen.getByText("⚠ SYNTHETIC")).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("data_origin=synthetic");
  });

  it("falls back to a whole-card notice when the card itself cannot be rendered", () => {
    // A manually executed action whose stored result has the wrong shape
    // throws outside the auto-result body.
    renderCard({ action: "adql", query: "SELECT 1" }, { type: "adql_results", data: { columns: 7, data: null, row_count: 3 } });

    expect(document.querySelector(".chat-action-card")).not.toBeNull();
    expect(screen.getByRole("alert")).toHaveTextContent("chat.card.render_failed");
    expect(screen.getByRole("alert")).toHaveTextContent("adql");
  });

  it("keeps the other messages on screen when one stored message is malformed", () => {
    const messages = [
      deserializeDisplayMessage({ id: "ok-user", role: "user", content: "A healthy question" }),
      deserializeDisplayMessage({
        id: "broken",
        role: "assistant",
        content: "Reply with broken metadata",
        _validation: { numeric_gate: "passed", interventions: "oops", evidence_receipts: "oops" },
      }),
      deserializeDisplayMessage({ id: "ok-reply", role: "assistant", content: "A healthy answer" }),
    ];

    expect(() => render(<MessageList messages={messages} />)).not.toThrow();
    expect(screen.getByText("A healthy question")).toBeInTheDocument();
    expect(screen.getByText("A healthy answer")).toBeInTheDocument();
    // The broken message keeps its text and never shows a "validated" badge.
    expect(screen.getByText("Reply with broken metadata")).toBeInTheDocument();
  });
});
