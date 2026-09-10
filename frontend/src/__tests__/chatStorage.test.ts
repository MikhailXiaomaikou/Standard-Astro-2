import { beforeEach, describe, expect, it } from "vitest";
import {
  loadChatHistory,
  loadLocalChatSession,
  safeSetChatHistory,
  saveLocalChatSession,
  summarizeLocalSessions,
} from "../pages/Chat/chatStorage";
import {
  deserializeDisplayMessage,
  serializeDisplayMessage,
  type DisplayMessage,
} from "../pages/Chat/chatMessages";
import { buildMinimalChatHistory } from "../pages/Chat/chatHelpers";

function evidenceMessage(): DisplayMessage {
  return {
    id: "evidence-reply",
    role: "assistant",
    content: "The exploratory run is incomplete.",
    actions: [{
      action: "run_python",
      _auto_executed: true,
      _tool_call_id: "tool-1",
      tool_input: { code: "print('exploratory')" },
      tool_result: { success: true, figures: ["data:image/png;base64,plot"], data: [1, 2] },
    }],
    _validation: {
      numeric_gate: "blocked",
      citation_gate: "not_run",
      interventions: [{ gate: "numeric", action: "withhold", reason: "Missing evidence" }],
    },
    _truncated: true,
  };
}

describe("chat storage evidence", () => {
  beforeEach(() => localStorage.clear());

  it("round-trips evidence, pending identity, and executed action results through local history", () => {
    const message = evidenceMessage();
    message._pending = { started_at: 1234 };
    message._thinking = [{ kind: "status", text: "Working" }];
    message.actionResults = new Map([[0, { success: false, error: "Not enough data" }]]);

    expect(safeSetChatHistory([message], "user:a").written).toBe(true);
    const [loaded] = loadChatHistory("user:a");

    expect(loaded).toMatchObject({
      id: message.id,
      actions: message.actions,
      _pending: message._pending,
      _validation: message._validation,
      _truncated: true,
    });
    expect(loaded.actionResults).toEqual(message.actionResults);
    expect(loaded._thinking).toBeUndefined();
    expect(loadChatHistory("user:b")).toEqual([]);
  });

  it("retains evidence in named local sessions without crossing account scopes", () => {
    const message = evidenceMessage();
    const saved = saveLocalChatSession([serializeDisplayMessage(message)], "user:a");
    const loaded = loadLocalChatSession(saved.id, "user:a");

    expect(loaded?.messages[0]).toEqual(serializeDisplayMessage(message));
    expect(deserializeDisplayMessage(loaded!.messages[0])).toMatchObject({
      actions: message.actions, _validation: message._validation, _truncated: true,
    });
    expect(summarizeLocalSessions("user:a")).toHaveLength(1);
    expect(loadLocalChatSession(saved.id, "user:b")).toBeNull();
    expect(summarizeLocalSessions("user:b")).toEqual([]);
  });

  it("retains an explicit non-truncated flag when reading older stored messages", () => {
    const message = evidenceMessage();
    message._truncated = false;
    safeSetChatHistory([message], "anon");

    const [loaded] = loadChatHistory("anon");
    expect(loaded._truncated).toBe(false);
    expect(serializeDisplayMessage(loaded)._truncated).toBe(false);
  });

  it("loads legacy history while filtering malformed tool cards", () => {
    localStorage.setItem("astro_chat_history:anon", JSON.stringify([
      { id: "old", role: "assistant", content: "Old reply", actions: [null, { action: 7 }, { action: "run_python" }] },
    ]));

    const [loaded] = loadChatHistory("anon");
    expect(loaded.id).toBe("old");
    expect(loaded.content).toBe("Old reply");
    expect(loaded.actions).toEqual([{ action: "run_python" }]);
    expect(loaded._validation).toBeUndefined();
    expect(loaded._truncated).toBeUndefined();
    expect(loaded.actionResults).toEqual(new Map());
  });

  it("loads legacy history with a false action-result marker", () => {
    localStorage.setItem("astro_chat_history:anon", JSON.stringify([
      { ...evidenceMessage(), actionResults: false },
    ]));

    const [loaded] = loadChatHistory("anon");
    expect(loaded).toMatchObject(evidenceMessage());
    expect(loaded.actionResults).toEqual(new Map());
  });

  it("keeps executed results attached to their actions when filtering legacy history", () => {
    const firstAction = { action: "run_python", tool_input: { code: "print('first')" } };
    const unexecutedAction = { action: "run_python", tool_input: { code: "print('not run')" } };
    const lastAction = { action: "run_adql", params: { query: "SELECT TOP 1 * FROM stars" } };
    const firstResult = { success: true, stdout: "First result" };
    const lastResult = { success: false, error: "Last action failed" };
    localStorage.setItem("astro_chat_history:anon", JSON.stringify([{
      ...evidenceMessage(),
      actions: [null, firstAction, { action: 7 }, unexecutedAction, lastAction],
      actionResults: [
        [0, { stdout: "Invalid action result" }],
        [1, firstResult],
        [2, { stdout: "Another invalid action result" }],
        [4, lastResult],
      ],
    }]));

    const [loaded] = loadChatHistory("anon");
    expect(loaded.actions).toEqual([firstAction, unexecutedAction, lastAction]);
    expect(loaded.actionResults).toEqual(new Map<number, Record<string, unknown>>([[0, firstResult], [2, lastResult]]));
    expect(loaded.actionResults?.has(1)).toBe(false);

    expect(safeSetChatHistory([loaded], "anon").written).toBe(true);
    const [reloaded] = loadChatHistory("anon");
    expect(reloaded.actions).toEqual(loaded.actions);
    expect(reloaded.actionResults).toEqual(loaded.actionResults);
  });

  it("prunes large cached data before figures without mutating live evidence", () => {
    const message = evidenceMessage();
    const result = message.actions![0].tool_result as Record<string, unknown>;
    result.data = "x".repeat(4 * 1024 * 1024);

    expect(safeSetChatHistory([message], "anon")).toEqual({ written: true, droppedMessages: 0 });
    const [loaded] = loadChatHistory("anon");
    const storedResult = loaded.actions![0].tool_result as Record<string, unknown>;

    expect(storedResult.data).toBeUndefined();
    expect(storedResult.__fields_offloaded__).toBe(true);
    expect(storedResult.figures).toEqual(result.figures);
    expect(loaded._validation).toEqual(message._validation);
    expect(loaded._truncated).toBe(true);
    expect(result.data).toHaveLength(4 * 1024 * 1024);
    expect(result.__fields_offloaded__).toBeUndefined();
  });

  it("keeps stored evidence out of the model replay payload", () => {
    const message = evidenceMessage();
    safeSetChatHistory([message], "anon");

    expect(buildMinimalChatHistory(loadChatHistory("anon"))).toEqual([{
      role: "assistant",
      content: message.content,
      actions: [{
        action: "run_python",
        tool_input: { code: "print('exploratory')" },
        tool_result: { success: true },
      }],
    }]);
  });
});
