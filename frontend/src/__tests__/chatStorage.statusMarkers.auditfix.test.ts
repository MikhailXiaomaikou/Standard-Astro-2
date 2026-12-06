/**
 * Audit regression: when local history has to shed tool-result payloads
 * (soft cap or a full localStorage), the stored cards must still say that a
 * result was synthetic, failed, unavailable or blocked. Otherwise a reload
 * shows a failed or synthetic result as an ordinary one.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { loadChatHistory, safeSetChatHistory } from "../pages/Chat/chatStorage";
import type { DisplayMessage } from "../pages/Chat/chatMessages";

const SCOPE = "user:quota";

function toolMessage(id: string, toolResult: Record<string, unknown>): DisplayMessage {
  return {
    id,
    role: "assistant",
    content: `reply ${id}`,
    actions: [{ action: "run_python", _auto_executed: true, _tool_call_id: id, tool_result: toolResult }],
  };
}

function statusMessages(padding = ""): DisplayMessage[] {
  return [
    toolMessage("synthetic", {
      success: true,
      __tool_status__: "SYNTHETIC",
      data_origin: "synthetic",
      __message_to_model__: "Synthetic data detected: np.random was used to fabricate rows.",
      stdout: `H0 = 73.2${padding}`,
    }),
    toolMessage("failed", {
      success: false,
      __tool_status__: "FAILED",
      error: "TAP service timed out",
      error_class: "timeout",
      note: padding,
    }),
    toolMessage("unavailable", { analysis_status: "UNAVAILABLE", user_facing_message: `Source not installed${padding}` }),
    toolMessage("blocked", { success: true, chain_tier: "blocked", publication_ready: false, __do_not_claim__: true, summary: padding }),
    toolMessage("normal", { success: true, __tool_status__: "COMPLETED", summary: `fine${padding}` }),
  ];
}

function storedResult(messages: DisplayMessage[], id: string): Record<string, unknown> {
  const message = messages.find((item) => item.id === id);
  return message?.actions?.[0].tool_result as Record<string, unknown>;
}

function expectStatusMarkers(loaded: DisplayMessage[]) {
  expect(storedResult(loaded, "synthetic")).toMatchObject({
    __offloaded__: true,
    __tool_status__: "SYNTHETIC",
    data_origin: "synthetic",
    __message_to_model__: "Synthetic data detected: np.random was used to fabricate rows.",
  });
  expect(storedResult(loaded, "failed")).toMatchObject({
    __offloaded__: true,
    __tool_status__: "FAILED",
    success: false,
    error: "TAP service timed out",
    error_class: "timeout",
  });
  expect(storedResult(loaded, "unavailable")).toMatchObject({ __offloaded__: true, analysis_status: "UNAVAILABLE" });
  expect(storedResult(loaded, "blocked")).toMatchObject({
    __offloaded__: true,
    chain_tier: "blocked",
    publication_ready: false,
    __do_not_claim__: true,
  });
  // A normal result stays a normal result.
  expect(storedResult(loaded, "normal")).toMatchObject({ __offloaded__: true, __tool_status__: "COMPLETED", success: true });
}

describe("tool status markers survive every local-history fallback tier", () => {
  beforeEach(() => localStorage.clear());
  afterEach(() => vi.restoreAllMocks());

  it("keeps them when a full localStorage forces the last-20-messages fallback", () => {
    const realSetItem = Storage.prototype.setItem;
    let historyWrites = 0;
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(function (this: Storage, key: string, value: string) {
      if (key.startsWith("astro_chat_history:")) {
        historyWrites += 1;
        if (historyWrites === 1) throw new DOMException("quota", "QuotaExceededError");
      }
      realSetItem.call(this, key, value);
    });

    const messages = statusMessages();
    const outcome = safeSetChatHistory(messages, SCOPE);

    expect(outcome.written).toBe(true);
    expect(historyWrites).toBe(2);
    expectStatusMarkers(loadChatHistory(SCOPE));
    // The live objects still being rendered are untouched.
    expect(storedResult(messages, "failed").__offloaded__).toBeUndefined();
  });

  it("keeps them when the soft cap collapses whole tool results", () => {
    // Every result carries ~1 MB in a field the selective passes do not strip,
    // so the pruner has to fall back to collapsing whole results.
    const messages = statusMessages("x".repeat(1024 * 1024));

    expect(safeSetChatHistory(messages, SCOPE).written).toBe(true);
    const loaded = loadChatHistory(SCOPE);
    const collapsed = loaded.filter((message) => storedResult(loaded, message.id).__offloaded__ === true);

    expect(collapsed.length).toBeGreaterThan(0);
    for (const message of collapsed) {
      const live = storedResult(messages, message.id);
      const stored = storedResult(loaded, message.id);
      for (const key of ["__tool_status__", "analysis_status", "data_origin", "success", "error", "chain_tier", "__do_not_claim__"]) {
        if (key in live) expect(stored[key]).toEqual(live[key]);
      }
    }
    // Oldest results are collapsed first, so the synthetic one is among them.
    expect(storedResult(loaded, "synthetic")).toMatchObject({ __offloaded__: true, __tool_status__: "SYNTHETIC", data_origin: "synthetic" });
  });

  it("caps a long error text instead of dropping it", () => {
    const realSetItem = Storage.prototype.setItem;
    let historyWrites = 0;
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(function (this: Storage, key: string, value: string) {
      if (key.startsWith("astro_chat_history:") && (historyWrites += 1) === 1) {
        throw new DOMException("quota", "QuotaExceededError");
      }
      realSetItem.call(this, key, value);
    });

    safeSetChatHistory([toolMessage("failed", { success: false, error: "E".repeat(5000) })], SCOPE);
    const stored = storedResult(loadChatHistory(SCOPE), "failed");

    expect(stored.success).toBe(false);
    expect(String(stored.error).startsWith("E".repeat(500))).toBe(true);
    expect(String(stored.error).length).toBeLessThan(600);
  });
});
