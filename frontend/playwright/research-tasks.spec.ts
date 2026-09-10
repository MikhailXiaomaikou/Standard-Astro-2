import { readFile } from "node:fs/promises";
import { test, expect } from "@playwright/test";

const id = "00000000-0000-4000-8000-000000000211";
const task = {
  id, title: "Recorded BAO research", goal: "Inspect the exploratory computation", workflow: "desi_dr2_bao_lcdm",
  status: "completed", version: 8, current_plan_version: 1, scientific_status: "partial", publication_ready: false,
  can_start: false, can_cancel: false, can_retry: false, executions: [], created_at: "2026-09-10T00:00:00Z", updated_at: "2026-09-10T00:01:00Z",
  plans: [{ version: 1, inputs: { dataset: "desi_dr2_bao", model: "lcdm", random_seed: 1234, n_samples: 4000 }, inputs_hash: "abc", created_at: "2026-09-10T00:00:00Z" }],
  steps: [{ id: "step-1", plan_version: 1, key: "export_report", tool_name: "export_research_report", status: "completed", inputs: {}, result_job_id: "job-1", error: null }],
};
const result = { task_id: id, plan_version: 1, job_id: "job-1", read_only: true, new_turn_claim_trust: false,
  scientific_status: "partial", publication_ready: false,
  result: { markdown: "# Exploratory BAO report\n\nPublication requirements are not met.\n", publication_ready: false },
  step_results: [{ step_id: "s", key: "run_likelihood", tool_name: "run_cosmology_likelihood_chain", job_id: "chain-1", result: { chain_tier: "exploratory", posterior_summary: { omegam: { median: .3, hdi_low_94: .2, hdi_high_94: .4 } } } }],
};
test("saved task survives reload, downloads exact records, and fits mobile", async ({ page }) => {
  const errors: string[] = []; page.on("pageerror", (error) => errors.push(error.message));
  await page.addInitScript(() => {
    localStorage.setItem("astro_token", "test-owner"); localStorage.setItem("astro_lang", "en");
    localStorage.setItem("astro_onboarded", "1"); sessionStorage.setItem("astro_backend_checked", "1");
  });
  await page.route("http://127.0.0.1:8020/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    let value: unknown = {};
    if (path === "/health") value = { status: "ok" };
    if (path === "/api/auth/me") value = { id: "owner", username: "tester", email: "", subscription_tier: "solo" };
    if (path === "/api/config") value = { research_tasks_enabled: true };
    if (path === "/api/research/tasks") value = { items: [task], total: 1 };
    if (path === `/api/research/tasks/${id}`) value = task;
    if (path === `/api/research/tasks/${id}/events`) value = { items: [], next_seq: 0 };
    if (path === `/api/research/tasks/${id}/result`) value = result;
    await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(value) });
  });
  await page.goto(`/tasks/${id}`);
  await expect(page.getByRole("heading", { name: "Recorded BAO research", exact: true })).toBeVisible();
  await expect(page.getByText("0.2 – 0.4")).toBeVisible();
  await page.reload();
  await expect(page.getByRole("heading", { name: "Recorded BAO research", exact: true })).toBeVisible();
  const markdownEvent = page.waitForEvent("download");
  await page.getByRole("button", { name: "Download Markdown", exact: true }).click();
  const markdown = await markdownEvent; expect(await readFile((await markdown.path())!, "utf8")).toBe(result.result.markdown);
  const jsonEvent = page.waitForEvent("download");
  await page.getByRole("button", { name: "Download record", exact: true }).click();
  const json = await jsonEvent; expect(JSON.parse(await readFile((await json.path())!, "utf8"))).toEqual(result);
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(page.getByRole("button", { name: "Download record", exact: true })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  expect(errors).toEqual([]);
});
