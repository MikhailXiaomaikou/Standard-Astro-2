import { test, expect, type Page } from "@playwright/test";

const taskId = "00000000-0000-4000-8000-000000000303";
const task = {
  id: taskId, title: "Published H₀ anchor comparison", goal: "Compare the published anchors with their scientific limitations",
  workflow: "h0_anchor_comparison", status: "completed", version: 4, current_plan_version: 1,
  scientific_status: "partial", publication_ready: false, text_release: "released", can_start: false, can_cancel: false, can_retry: false,
  stop_confirmed: false, error: null, executions: [], created_at: "2026-09-10T00:00:00Z", updated_at: "2026-09-10T00:01:00Z",
  plans: [{ version: 1, inputs: { baseline_cosmology: "planck18", target_cosmology: "riess22_shoes" }, inputs_hash: "anchor-inputs", created_at: "2026-09-10T00:00:00Z" }],
  steps: [{ id: "anchor-step", plan_version: 1, key: "compare_anchors", tool_name: "compare_luminosity_distances", status: "completed", inputs: {}, result_job_id: "anchor-job", error: null }],
};

async function mockResearchAccount(page: Page, language: "zh" | "en" = "zh") {
  const creations: Array<{ inputs: { random_seed: number } }> = [];
  await page.addInitScript((lang) => {
    localStorage.setItem("astro_token", "isolated-research-layout-test"); localStorage.setItem("astro_lang", lang);
    localStorage.setItem("astro_onboarded", "1"); sessionStorage.setItem("astro_backend_checked", "1");
  }, language);
  const tasks = [task, ...[1, 2, 3].map((index) => ({ ...task, id: `other-research-${index}`, title: `DESI DR2 BAO research with saved plan ${index}` }))];
  await page.route("http://127.0.0.1:8020/**", async (route) => {
    const url = new URL(route.request().url()), path = url.pathname;
    let value: unknown = {};
    if (path === "/health") value = { status: "ok" };
    if (path === "/api/auth/me") value = { id: "layout-owner", username: "Layout test", email: "", subscription_tier: "solo" };
    if (path === "/api/config") value = { research_tasks_enabled: true };
    if (path === "/api/research/tasks") {
      value = { items: tasks, total: tasks.length };
      if (route.request().method() === "POST") { creations.push(route.request().postDataJSON()); value = task; }
    }
    if (path === `/api/research/tasks/${taskId}`) value = task;
    if (path === `/api/research/tasks/${taskId}/events`) value = {
      items: Number(url.searchParams.get("after_seq")) < 1 ? [{ seq: 1, kind: "task.retry_queued", state_version: 2, payload: {}, created_at: task.created_at }] : [], next_seq: 1,
    };
    if (path === `/api/research/tasks/${taskId}/result`) value = {
      task_id: taskId, plan_version: 1, job_id: "anchor-job", read_only: true, new_turn_claim_trust: false,
      scientific_status: "partial", publication_ready: false, text_release: "released",
      result: { anchor_comparison: { baseline_H0_km_s_Mpc: 67.36, baseline_H0_err: .54, target_H0_km_s_Mpc: 73.04, target_H0_err: 1.04 } },
    };
    await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(value) });
  });
  return creations;
}

for (const width of [390, 360]) {
  test(`scientific caveats stay inside every clipping ancestor with four tasks at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 844 });
    await mockResearchAccount(page);
    await page.goto(`/tasks/${taskId}`);
    await expect(page.locator(".task-result-numbers strong").first()).toContainText("67.36");
    await expect(page.locator(".tasks-list button")).toHaveCount(4);
    await expect(page.locator(".task-events")).toContainText("已加入重试队列");
    await expect(page.locator(".task-events")).not.toContainText("task.retry");
    const caveats = page.locator(".task-result > .task-scope, .task-result > .tasks-muted");
    await expect(caveats).toHaveCount(2);
    const clippedLines = await caveats.evaluateAll((paragraphs) => paragraphs.flatMap((paragraph) => {
      const range = document.createRange(); range.selectNodeContents(paragraph);
      const lines = [...range.getClientRects()].filter((rect) => rect.width > 0);
      const violations: Array<{ text: string | null; ancestor: string; lineRight: number; clipRight: number }> = [];
      for (let ancestor = paragraph.parentElement; ancestor; ancestor = ancestor.parentElement) {
        if (getComputedStyle(ancestor).overflowX === "visible") continue;
        const bounds = ancestor.getBoundingClientRect();
        const left = bounds.left + ancestor.clientLeft, right = left + ancestor.clientWidth;
        for (const line of lines) if (line.left < left - .5 || line.right > right + .5) {
          violations.push({ text: paragraph.textContent, ancestor: ancestor.className || ancestor.tagName, lineRight: line.right, clipRight: right });
        }
      }
      return violations;
    }));
    expect(clippedLines).toEqual([]);
    const list = page.locator(".tasks-list");
    expect(await list.evaluate((node) => node.scrollWidth > node.clientWidth)).toBe(true);
    await list.locator("button").last().scrollIntoViewIfNeeded();
    const last = await list.locator("button").last().boundingBox(), listBounds = await list.boundingBox();
    expect(last!.x).toBeGreaterThanOrEqual(listBounds!.x - 1);
    expect(last!.x + last!.width).toBeLessThanOrEqual(listBounds!.x + listBounds!.width + 1);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  });
}

test("native form validation allows the maximum backend seed to be submitted unchanged", async ({ page }) => {
  const creations = await mockResearchAccount(page, "en");
  await page.goto("/tasks");
  await page.locator(".task-create > label input").fill("Largest supported random seed");
  await page.locator(".task-create textarea").fill("Explore the fixed DESI DR2 BAO workflow");
  const seed = page.locator('.task-create input[type="number"]');
  await seed.fill("4294967295");
  expect(await seed.evaluate((input: HTMLInputElement) => ({ valid: input.checkValidity(), overflow: input.validity.rangeOverflow }))).toEqual({ valid: true, overflow: false });
  await page.locator('.task-create button[type="submit"]').click();
  await expect.poll(() => creations.length).toBe(1);
  expect(creations[0].inputs.random_seed).toBe(4294967295);
});
