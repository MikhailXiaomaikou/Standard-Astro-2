import { expect, test, type Page } from "@playwright/test";

// Synthetic data keeps these interactions independent of external services
// and the signed-in user's projects.
const project = { id: "demo", title: "Test galaxies", created_at: "2026-10-01T12:00:00Z" };
const magnitudes = [-21, -20, -19];
const groups = [0.02, 0.04].map((z, i) => {
  const intercept = i ? 0.1 : -0.1;
  return {
    n: 3, z_min: z, z_max: i ? 0.06 : 0.04,
    analysis: {
      n: 3, slope: -0.5, intercept, mr_min: -21, mr_max: -19, r2: 1, rmse: 0, pearson: -1, spearman: -1,
      bins: magnitudes.map(mr => ({ mr, median: intercept - 0.5 * (mr + 20), n: 1 })), warnings: [],
    },
  };
});
const run = {
  id: "saved", project_id: project.id, created_at: project.created_at, source: "sample",
  z_min: 0.02, z_max: 0.06, n: 6, publication_ready: false,
  analysis: {
    ...groups[0].analysis, n: 6, intercept: 0, r2: 50 / 53, rmse: 0.1, pearson: -Math.sqrt(50 / 53),
    spearman: -Math.sqrt(32 / 35),
    bins: magnitudes.map(mr => ({ mr, median: -0.5 * (mr + 20), n: 2 })),
    points: groups.flatMap((g, i) => g.analysis.bins.map(({ mr, median }, j) => ({
      objID: String(1 + 3 * i + j), Mr: mr, z: g.z_min, sfr_tot_p50: median,
    }))),
  },
  metadata: {
    source: "sample", input_count: 6, valid_count: 6, sha256: "fixture", normalized_sha256: "table",
    quality_filters: [], notes: [], excluded: { invalid: 0, quality: 0, duplicate: 0 }, magnitude_method: "provided",
  },
};

async function openSample(page: Page) {
  await page.addInitScript(() => {
    localStorage.setItem("astro_token", "isolated-galaxy-test");
    localStorage.setItem("astro_lang", "zh");
    localStorage.setItem("astro_onboarded", "1");
    sessionStorage.setItem("astro_backend_checked", "1");
  });
  const writes: string[] = [];
  await page.route(url => url.pathname === "/health" || url.pathname.startsWith("/api/"), async route => {
    const path = new URL(route.request().url()).pathname;
    const write = route.request().method() === "POST";
    if (write && path.startsWith("/api/galaxy/")) writes.push(path);
    const responses: Record<string, unknown> = {
      "/health": { status: "ok" },
      "/api/config": { research_tasks_enabled: true },
      "/api/auth/me": { id: "test-owner", username: "Fixture", subscription_tier: "solo" },
      "/api/galaxy/projects": write ? project : [],
      "/api/galaxy/projects/demo/experiments": write ? run : [run],
      "/api/galaxy/experiments/saved": run,
      "/api/galaxy/experiments/saved/redshift-split": { split: 0.04, groups },
    };
    await route.fulfill({ status: write ? 201 : 200, json: responses[path] ?? {} });
  });
  await page.goto("/galaxy");
  await page.getByRole("button", { name: "用内置样本开始" }).click();
  await expect(page.getByText("已保存", { exact: true })).toBeVisible();
  return writes;
}

test("comparison ruler and focus survive expanding and closing the plot", async ({ page }) => {
  await page.setViewportSize({ width: 1366, height: 768 });
  const writes = await openSample(page);
  await expect(page.getByRole("img", { name: /绝对星等与恒星形成率/ })).toBeInViewport({ ratio: 1 });
  await page.getByRole("button", { name: "分组对比" }).click();
  const slider = page.getByRole("slider");
  await expect(slider).toHaveAttribute("aria-valuetext", /−20, 低红移 0.794, 高红移 1.26/);
  await slider.press("End");
  const expand = page.getByRole("button", { name: "放大图表" });
  await expand.click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByRole("slider")).toHaveAttribute("aria-valuetext", /−21,/);
  await dialog.getByRole("slider").press("Home");
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
  await expect(expand).toBeFocused();
  await expect(slider).toHaveAttribute("aria-valuetext", /−19,/);
  expect(writes).toEqual(["/api/galaxy/projects", "/api/galaxy/projects/demo/experiments"]);
});

test.describe("narrow touch layout", () => {
  test.use({ viewport: { width: 390, height: 844 }, hasTouch: true, reducedMotion: "reduce" });
  test("shows a pending edit while settings are collapsed and inspects a residual on tap", async ({ page }) => {
    const writes = await openSample(page);
    const settings = page.getByRole("button", { name: /实验设置与记录/ });
    await settings.tap();
    await page.getByRole("button", { name: "低红移" }).tap();
    await settings.tap();
    await expect(settings).toHaveAccessibleName(/未运行/);
    await expect(page.getByText("上次结果", { exact: true })).toBeVisible();
    await expect(page.getByText("已保存", { exact: true })).toBeHidden();
    await page.getByRole("button", { name: "残差图" }).tap();
    await page.locator(".galaxy-chart__point circle").first().tap();
    await expect(page.getByRole("tooltip")).toContainText("残差（dex）");
    await page.getByRole("button", { name: "分组对比" }).tap();
    await expect(page.getByRole("slider")).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
    await settings.tap();
    await page.getByRole("button", { name: "还原设置" }).tap();
    await expect(page.getByText("已保存", { exact: true })).toBeVisible();
    await expect(page.getByText("上次结果", { exact: true })).toBeHidden();
    await expect(page.getByRole("button", { name: "全部", exact: true })).toHaveAttribute("aria-pressed", "true");
    expect(writes).toHaveLength(2);
  });
});
