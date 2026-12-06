/**
 * Audit regression: the server rebuilds a Python session by replaying the
 * run_python blocks recorded in the chat history, and it validates each
 * replayed block like a live run_python call. The history used to carry only
 * `{code}`, so a block that ran live with a declared data source could be
 * refused on replay. The inputs recorded with the code must travel with it.
 */
import { describe, expect, it } from "vitest";
import { buildMinimalChatHistory } from "../pages/Chat/chatHelpers";
import type { DisplayMessage } from "../pages/Chat/chatMessages";

function assistantWith(action: Record<string, unknown>): DisplayMessage {
  return { id: "reply-1", role: "assistant", content: "Ran the block.", actions: [action] } as unknown as DisplayMessage;
}

function replayedInput(message: DisplayMessage): Record<string, unknown> {
  const [entry] = buildMinimalChatHistory([message]);
  const [action] = (entry.actions ?? []) as unknown as Array<{ tool_input: Record<string, unknown> }>;
  return action.tool_input;
}

describe("buildMinimalChatHistory run_python inputs (audit regression)", () => {
  it("keeps the data source and mode recorded with the code", () => {
    const input = replayedInput(assistantWith({
      action: "run_python",
      tool_input: { code: "print(h0)", data_source: "tool_result:fit_cosmology_mcmc", mode: "slow" },
      tool_result: { success: true, stdout: "67.4" },
    }));

    expect(input).toEqual({ code: "print(h0)", data_source: "tool_result:fit_cosmology_mcmc", mode: "slow" });
  });

  it("keeps the other scalar inputs the action recorded", () => {
    const input = replayedInput(assistantWith({
      action: "run_python",
      tool_input: { code: "x = 1", description: "Set x", data_source: "none: arithmetic only", mode: "fast" },
      tool_result: { success: true },
    }));

    expect(input).toEqual({ code: "x = 1", description: "Set x", data_source: "none: arithmetic only", mode: "fast" });
  });

  it("reads the same fields from the legacy params shape", () => {
    const input = replayedInput(assistantWith({
      action: "run_python",
      params: { code: "y = 2", data_source: "synthetic: demo", mode: "normal" },
    }));

    expect(input).toEqual({ code: "y = 2", data_source: "synthetic: demo", mode: "normal" });
  });

  it("still keeps results and non-scalar or oversized inputs out of the replay payload", () => {
    const [entry] = buildMinimalChatHistory([assistantWith({
      action: "run_python",
      _tool_call_id: "tool-1",
      tool_input: {
        code: "z = 3",
        data_source: "tool_result:query_catalog",
        rows: [{ ra: 1, dec: 2 }],
        nested: { secret: "value" },
        description: "d".repeat(5000),
      },
      tool_result: { success: true, stdout: "big output", figures: ["data:image/png;base64,plot"] },
    })]);

    expect(entry.actions).toEqual([{
      action: "run_python",
      tool_input: { code: "z = 3", data_source: "tool_result:query_catalog" },
      tool_result: { success: true },
    }]);
  });
});
