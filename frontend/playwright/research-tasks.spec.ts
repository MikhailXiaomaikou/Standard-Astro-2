import { readFile } from "node:fs/promises";
import { test, expect } from "@playwright/test";

const id = "00000000-0000-4000-8000-000000000211";
const task = {
  id, title: "Recorded BAO research", goal: "Inspect the exploratory computation", workflow: "desi_dr2_bao_lcdm",
  status: "completed", version: 8, current_plan_version: 1, scientific_status: "partial", publication_ready: false, text_release: "released",
  scientific_summary: { status: "exploratory", source_kind: "tool_result", source_id: "matrix-1", scientific_verdict: null, review_status: null,
    machine_support_eligible: false, reproduction_ready: false, publication_ready: false,
    reasons: ["research_matrix_is_diagnostic_only", "Original server restriction is preserved."] },
  can_start: false, can_cancel: false, can_retry: false, executions: [], created_at: "2026-09-10T00:00:00Z", updated_at: "2026-09-10T00:01:00Z",
  plans: [{ version: 1, inputs: { dataset: "desi_dr2_bao", model: "lcdm", random_seed: 1234, n_samples: 4000 }, inputs_hash: "abc", created_at: "2026-09-10T00:00:00Z" }],
  steps: [
    ["plan_research", "plan_research_program"], ["prepare_likelihood", "build_cosmology_likelihood"], ["run_matrix", "run_research_matrix"],
    ["evidence_graph", "build_evidence_graph"], ["verify_facts", "verify_research_facts"], ["export_report", "export_research_report"],
  ].map(([key, tool_name], index) => ({ id: `step-${index}`, plan_version: 1, key, tool_name, status: "completed", inputs: {}, result_job_id: `job-${index}`, error: null })),
};
const result = { task_id: id, plan_version: 1, job_id: "job-1", read_only: true, new_turn_claim_trust: false,
  scientific_status: "partial", publication_ready: false, text_release: "released",
  result: { markdown: "# Exploratory BAO report\n\nPublication requirements are not met.\n", publication_ready: false },
  // API fixtures exercise display contracts; these values are not a scientific run.
  step_results: [{ step_id: "step-2", key: "run_matrix", tool_name: "run_research_matrix", job_id: "matrix-1", result: {
    analysis_status: "partial", __tool_status__: "PARTIAL", claim_scope: "research_matrix_diagnostic", publication_ready: false, __do_not_claim__: true,
    do_not_claim_reasons: ["Research-matrix aggregates are diagnostic only."], matrix_size: 1, ready_cells: 0,
    matrix: [{ label: "BAO only", model: "lcdm", dataset_keys: ["desi_dr2_bao"], execution_level: "executed_not_ready", runnable: false,
      publication_ready: false, config_hash: "fixture-config", warnings: ["BAO-only H0 requires independent calibration."], result: { chain_tier: "exploratory",
        publication_ready: false, posterior_summary: { omegam: { median: .3, hdi_low_94: .2, hdi_high_94: .4 } },
        chain_diagnostics: { n_independent_chains: 0, rhat: null }, publication_gate: { eligible: false, reasons: ["fewer_than_four_independent_chains"] } } }],
  } }],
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
  await expect(page.getByText("Run the registered research matrix", { exact: true })).toBeVisible();
  await expect(page.getByText("The research matrix provides diagnostic information only.", { exact: true })).toBeVisible();
  await expect(page.getByText("Original server restriction is preserved.", { exact: true })).toBeVisible();
  await expect(page.getByRole("table", { name: "Research matrix diagnostics", exact: true })).toContainText("Executed · publication requirements unmet");
  await expect(page.getByText("This matrix and its nested results are diagnostic records, not independently signed evidence for scientific claims. They do not establish publication readiness.", { exact: true })).toBeVisible();
  await expect(page.getByText("0.2 – 0.4")).not.toBeVisible();
  await page.getByText("BAO only · Inspect cell diagnostics", { exact: true }).click();
  await expect(page.getByText("0.2 – 0.4")).toBeVisible();
  await expect(page.getByText("BAO-only H0 requires independent calibration.", { exact: true })).toBeVisible();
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
