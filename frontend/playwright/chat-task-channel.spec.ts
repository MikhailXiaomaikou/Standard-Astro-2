import { readFile } from "node:fs/promises";
import { expect, test } from "@playwright/test";

test("chat and research page operate one task and release only the verified report", async ({ page }) => {
  const taskId = "00000000-0000-4000-8000-000000000901";
  const sessionId = "00000000-0000-4000-8000-000000000902";
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  const creations: Array<Record<string, unknown>> = [];
  const commands: Array<{ id: string; command: string; expected_version: number }> = [];
  let ordinaryChatRequests = 0;
  let sessionMessages: Array<Record<string, unknown>> = [];
  let state = {
    id: taskId, title: "One saved anchor study", goal: "Compare published anchors without creating a new measurement",
    workflow: "h0_anchor_comparison", status: "draft", version: 1, current_plan_version: 1, chat_session_id: sessionId,
    mode: "execute", scientific_status: "unverified", publication_ready: false, text_release: "pending",
    can_start: true, can_cancel: false, can_retry: false, stop_confirmed: false, error: null,
    created_at: "2026-09-10T00:00:00Z", updated_at: "2026-09-10T00:00:00Z", executions: [], linked_records: [],
    plans: [{ version: 1, inputs: { baseline_cosmology: "planck18", target_cosmology: "riess22_shoes" }, inputs_hash: "original-input-hash", created_at: "2026-09-10T00:00:00Z" }],
    steps: [{ id: "step-one", plan_version: 1, key: "compare_anchors", tool_name: "compare_luminosity_distances", status: "pending", inputs: {}, result_job_id: null, error: null }],
  };
  const result = { task_id: taskId, plan_version: 1, job_id: "original-job", read_only: true, new_turn_claim_trust: false,
    publication_ready: false, scientific_status: "withheld", text_release: "released", step_results: [],
    result: { markdown: "# Verified restricted report\n\nWITHHELD: this comparison is not a new H₀ measurement. Publication requirements remain unmet.\n" } };
  await page.addInitScript(() => {
    localStorage.setItem("astro_token", "isolated-task-channel-owner"); localStorage.setItem("astro_lang", "en");
    localStorage.setItem("astro_onboarded", "1"); sessionStorage.setItem("astro_backend_checked", "1");
  });
  await page.route("http://127.0.0.1:8020/**", async (route) => {
    const request = route.request(), url = new URL(request.url()), path = url.pathname;
    const json = (body: unknown, status = 200) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
    if (path === "/health") return json({ status: "ok" });
    if (path === "/api/auth/me") return json({ id: "channel-owner", username: "Channel test", email: "", subscription_tier: "solo" });
    if (path === "/api/config") return json({ research_tasks_enabled: true });
    if (path === "/api/chat/ai_backend_status") return json({ configured_backends: [], needs_setup: true });
    if (path === "/api/chat/sessions") return json(sessionMessages.length ? [{ id: sessionId, title: "Task session", message_count: sessionMessages.length }] : []);
    if (path === "/api/chat/sessions/save") { sessionMessages = request.postDataJSON().messages; return json({ id: sessionId, title: "Task session" }); }
    if (path === `/api/chat/sessions/${sessionId}`) return json({ id: sessionId, title: "Task session", messages: sessionMessages });
    if (path === "/api/chat" || path === "/api/chat/stream") { ordinaryChatRequests++; return json({ error: "No model call belongs to this test" }, 500); }
    if (path === "/api/research/tasks") {
      if (request.method() === "POST") { creations.push(request.postDataJSON()); return json(state); }
      return json({ items: creations.length ? [state] : [], total: creations.length ? 1 : 0 });
    }
    if (path === `/api/research/tasks/${taskId}`) return json(state);
    if (path === `/api/research/tasks/${taskId}/events`) return json({ items: [], next_seq: 0 });
    if (path === `/api/research/tasks/${taskId}/result`) return state.text_release === "released" ? json(result) : json({ detail: "Result is not released" }, 409);
    const command = path.match(new RegExp(`^/api/research/tasks/(${taskId})/(start|cancel|retry)$`));
    if (command) {
      commands.push({ id: command[1], command: command[2], expected_version: request.postDataJSON().expected_version });
      if (command[2] === "cancel") state = { ...state, version: state.version + 1, status: "cancelled", can_start: false, can_cancel: false, can_retry: true, stop_confirmed: true };
      else state = { ...state, version: state.version + 1, status: "running", can_start: false, can_cancel: true, can_retry: false, stop_confirmed: false };
      return json(state);
    }
    return json({});
  });
  await page.goto("/chat");
  await expect(page.getByText("AI backend not configured.", { exact: true })).toBeVisible();
  await page.getByRole("textbox", { name: "Message input" }).fill(state.goal);
  await page.getByRole("button", { name: "Create a task here", exact: true }).click();
  await page.getByLabel("Task name", { exact: true }).fill(state.title);
  await page.getByRole("combobox", { name: "Research workflow", exact: true }).selectOption("h0_anchor_comparison");
  await page.locator('.task-create button[type="submit"]').click();
  await expect(page.getByRole("heading", { name: state.title, exact: true })).toBeVisible();
  expect(creations).toHaveLength(1);
  expect(creations[0]).toMatchObject({ workflow: "h0_anchor_comparison", chat_session_id: sessionId, goal: state.goal });
  expect(sessionMessages).toEqual([expect.objectContaining({ role: "user", content: state.goal })]);
  await page.getByRole("link", { name: "Open research task", exact: false }).click();
  await expect(page).toHaveURL(new RegExp(`/tasks/${taskId}$`));
  await page.getByRole("button", { name: "Run this plan", exact: true }).click();
  await expect(page.locator(".task-status")).toHaveText("Running");
  await page.locator(".task-chat-link").click();
  await expect(page).toHaveURL(new RegExp(`task=${taskId}`));
  await expect(page.locator(".chat-task-context .task-status")).toHaveText("Running");
  await page.getByRole("button", { name: "Stop task", exact: true }).click();
  await expect(page.locator(".task-status")).toHaveText("Cancelled");
  await page.getByRole("button", { name: "Retry failed step", exact: true }).click();
  await expect(page.locator(".task-status")).toHaveText("Running");
  await page.reload();
  await expect(page.locator(".task-status")).toHaveText("Running");
  expect(creations).toHaveLength(1);
  expect(commands).toEqual([{ id: taskId, command: "start", expected_version: 1 }, { id: taskId, command: "cancel", expected_version: 2 }, { id: taskId, command: "retry", expected_version: 3 }]);
  state = { ...state, status: "completed", version: 5, can_cancel: false };
  await page.locator(".task-detail").getByRole("button", { name: "Refresh", exact: true }).click();
  await expect(page.locator(".task-status")).toHaveText("Completed");
  await expect(page.getByRole("button", { name: "Download record", exact: true })).toHaveCount(0);
  await expect(page.getByText("Verified restricted report", { exact: true })).toHaveCount(0);
  state = { ...state, version: 6, text_release: "released", scientific_status: "withheld" };
  await page.locator(".task-detail").getByRole("button", { name: "Refresh", exact: true }).click();
  await page.getByText("Read the complete report", { exact: true }).click();
  await expect(page.getByRole("heading", { name: "Verified restricted report", exact: true })).toBeVisible();
  await expect(page.locator(".task-report")).toContainText("Publication requirements remain unmet.");
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Download record", exact: true }).click();
  expect(JSON.parse(await readFile((await (await download).path())!, "utf8"))).toEqual(result);
  expect(ordinaryChatRequests).toBe(0);
  expect(errors).toEqual([]);
});
