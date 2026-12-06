/**
 * Audit regressions for the API client.
 *
 * - The transient-5xx recovery may replay only requests that are safe to
 *   send twice: idempotent methods, or requests carrying an Idempotency-Key.
 *   A chat turn or a session save must never be replayed behind the user's
 *   back.
 * - A reply stream that ends without its completion frame is interrupted,
 *   never a finished answer.
 * - The operation log is bound to the signed-in account.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import api, {
  activateBrowserUser,
  clearOperationLog,
  getOperationLog,
  logOperation,
  logout,
  sendChatMessage,
} from "../api/client";

type RejectedHandler = (error: unknown) => Promise<unknown>;

function responseErrorHandler(): RejectedHandler {
  const handlers = (api.interceptors.response as unknown as {
    handlers: Array<{ rejected: RejectedHandler }>;
  }).handlers;
  return handlers[0].rejected;
}

function sseStream(frames: Array<Record<string, unknown>>): ReadableStream<Uint8Array> {
  const encoder = new TextEncoder();
  return new ReadableStream({
    start(controller) {
      for (const frame of frames) controller.enqueue(encoder.encode(`data: ${JSON.stringify(frame)}\n\n`));
      controller.close();
    },
  });
}

describe("transient 5xx recovery replays only safe requests", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    sessionStorage.clear();
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it.each([
    { method: "post", url: "/api/chat/sessions/save" },
    { method: "post", url: "/api/chat/execute-action" },
    { method: "put", url: "/api/privacy/preferences" },
    { method: "patch", url: "/api/chat/sessions/abc" },
    { method: "delete", url: "/api/chat/sessions/abc" },
  ])("does not replay $method $url after a gateway error", async ({ method, url }) => {
    const request = vi.spyOn(api, "request").mockResolvedValue({ data: "replayed" });
    const error = { config: { method, url, headers: {} }, response: { status: 504, data: { detail: "Gateway Timeout" } } };

    const outcome = responseErrorHandler()(error).then((value) => ({ value }), (reason) => ({ reason }));
    await vi.advanceTimersByTimeAsync(10000);

    expect(await outcome).toEqual({ reason: error });
    expect(request).not.toHaveBeenCalled();
  });

  it("replays a write that carries an Idempotency-Key", async () => {
    const response = { data: { id: "session-1" } };
    const request = vi.spyOn(api, "request").mockResolvedValue(response);
    const config = { method: "post", url: "/api/chat/sessions/save", headers: { "Idempotency-Key": "save-1" } };

    const outcome = responseErrorHandler()({ config, response: { status: 503, data: {} } });
    await vi.advanceTimersByTimeAsync(5000);

    expect(await outcome).toEqual(response);
    expect(request).toHaveBeenCalledExactlyOnceWith(config);
  });

  it.each(["get", "head", "options", undefined])("still replays the idempotent method %s once", async (method) => {
    const response = { data: "recovered" };
    const request = vi.spyOn(api, "request").mockResolvedValue(response);
    const config = { ...(method ? { method } : {}), url: "/api/chat/sessions", headers: {} };

    const outcome = responseErrorHandler()({ config, response: { status: 502, data: {} } });
    await vi.advanceTimersByTimeAsync(5000);

    expect(await outcome).toEqual(response);
    expect(request).toHaveBeenCalledExactlyOnceWith(config);
  });
});

describe("chat turn stream", () => {
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("does not send the chat turn a second time after a 502", async () => {
    vi.useFakeTimers();
    const waking = vi.fn();
    window.addEventListener("astro:backend-waking", waking);
    const fetchMock = vi.fn()
      .mockResolvedValueOnce({
        ok: false,
        status: 502,
        statusText: "Bad Gateway",
        json: () => Promise.resolve({ detail: "Bad gateway" }),
      })
      .mockResolvedValueOnce({ ok: true, body: sseStream([{ type: "text", content: "ok" }, { type: "done" }]) });
    vi.stubGlobal("fetch", fetchMock);

    const outcome = sendChatMessage([{ role: "user", content: "run the DESI DR2 chain" }])
      .then((value) => ({ value }), (reason: Error) => ({ reason }));
    await vi.advanceTimersByTimeAsync(10000);
    const settled = await outcome;
    window.removeEventListener("astro:backend-waking", waking);

    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect("reason" in settled && settled.reason.message).toBe("Bad gateway");
    // The outage banner is still raised so the user knows why the turn failed.
    expect(waking).toHaveBeenCalledTimes(1);
  });

  it("reports a stream that ends after its text but before the completion frame as interrupted", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce({
      ok: true,
      body: sseStream([
        { type: "tool_result", live: true, tool: "run_cosmology_likelihood_chain", tool_call_id: "tc1", result: { success: true } },
        { type: "text", content: "H0 is" },
      ]),
    }));

    const result = await sendChatMessage([{ role: "user", content: "fit H0" }]);

    expect(result.reply).toBe("H0 is");
    expect(result.interrupted).toBe(true);
    expect(result.actions).toHaveLength(1);
  });

  it("does not accept a stream cut after a tool result as a completed turn", async () => {
    const cut = () => ({
      ok: true,
      body: sseStream([
        { type: "status", message: "Planning" },
        { type: "tool_call", tool: "run_cosmology_likelihood_chain", input: {}, iteration: 1, max_iterations: 8 },
        { type: "tool_result", live: true, tool: "run_cosmology_likelihood_chain", tool_call_id: "tc1", result: { success: true, chain_tier: "exploratory" } },
      ]),
    });
    const fetchMock = vi.fn().mockResolvedValueOnce(cut()).mockResolvedValueOnce(cut());
    vi.stubGlobal("fetch", fetchMock);
    const onActions = vi.fn();

    const error = await sendChatMessage([{ role: "user", content: "fit H0" }], {}, undefined, undefined, onActions)
      .then(() => null, (reason: Error & { error_class?: string }) => reason);

    expect(error).toBeInstanceOf(Error);
    expect(error?.error_class).toBe("stream_drop");
    // The tool evidence that did arrive stays available to the caller.
    expect(onActions).toHaveBeenCalled();
    // The single checkpoint resume is the only second request.
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(JSON.parse(String(fetchMock.mock.calls[1][1]?.body)).context.resume_from_session).toBe(true);
  });

  it("leaves a stream that delivered its completion frame unflagged", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce({
      ok: true,
      body: sseStream([{ type: "text", content: "Complete answer" }, { type: "done" }]),
    }));

    const result = await sendChatMessage([{ role: "user", content: "hello" }]);

    expect(result.reply).toBe("Complete answer");
    expect(result.interrupted).toBeUndefined();
  });
});

describe("operation log is bound to the signed-in account", () => {
  beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
  });

  it("does not show one account's prompts to the next account on a shared browser", () => {
    activateBrowserUser("alice");
    logOperation("chat", "Search: alice private prompt");
    expect(getOperationLog().map((entry) => entry.detail)).toEqual(["Search: alice private prompt"]);

    activateBrowserUser("bob");
    expect(getOperationLog()).toEqual([]);
    logOperation("chat", "Search: bob prompt");
    expect(getOperationLog().map((entry) => entry.detail)).toEqual(["Search: bob prompt"]);

    activateBrowserUser("alice");
    expect(getOperationLog().map((entry) => entry.detail)).toEqual(["Search: alice private prompt"]);
  });

  it("clears the account's log on logout and drops the legacy unscoped log", () => {
    localStorage.setItem("astro_operation_log", JSON.stringify([
      { timestamp: "2026-01-01T00:00:00.000Z", type: "chat", detail: "Search: legacy prompt from an unknown account" },
    ]));
    activateBrowserUser("alice");
    logOperation("chat", "Search: alice private prompt");

    logout();

    expect(getOperationLog()).toEqual([]);
    const leftovers = Object.keys(localStorage).filter((key) => key.startsWith("astro_operation_log"));
    expect(leftovers).toEqual([]);
    expect(JSON.stringify(localStorage)).not.toContain("private prompt");
    expect(JSON.stringify(localStorage)).not.toContain("legacy prompt");
  });

  it("never reads the legacy unscoped log into an account", () => {
    localStorage.setItem("astro_operation_log", JSON.stringify([
      { timestamp: "2026-01-01T00:00:00.000Z", type: "chat", detail: "Search: legacy prompt" },
    ]));
    activateBrowserUser("bob");

    expect(getOperationLog()).toEqual([]);
    clearOperationLog();
    expect(localStorage.getItem("astro_operation_log")).toBeNull();
  });
});
