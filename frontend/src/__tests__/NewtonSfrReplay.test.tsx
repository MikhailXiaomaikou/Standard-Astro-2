import { fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { TaskResult } from "../api/researchTasks";
import { I18nProvider } from "../i18n";
import TaskResultView from "../pages/ResearchTasks/TaskResultView";
import { AutoToolResult } from "../pages/Chat/AutoToolResult";

const report = "# 冻结实验报告\n\n本次未达到主要改善标准。\n<script>private_code()</script>";
const csv = "objid,split,ridge_C1,ridge_C2,ridge_C3\n123,test,-0.4,-0.41,-0.41\n";
function payload() {
  return { success: true, analysis_status: "EXPLORATORY", publication_ready: false, __do_not_claim__: true,
    markdown: report, predictions_csv: csv, newton_sfr: {
      study_id: "sdss_newton_sfr_20261004", primary_success: false,
      counts: { train: 240, validation: 80, test: 100, test_components: 34, pairs: 1200, targets: 420 },
      model_rows: ["ridge", "mlp"].flatMap((family, familyIndex) => ["baseline", "analytic", "neural"].map((variant, index) => ({
        key: `${family}_C${index + 1}`, family, variant, mae_dex: 0.2 + familyIndex * 0.1 + index * 0.01, rmse_dex: 0.4 + index * 0.01,
      }))),
      comparisons: { ridge_C1_minus_C2: { mae_dex: { difference: -0.01, ci95: [-0.03, 0.01] }, rmse_dex: { difference: -0.01, ci95: [-0.02, 0.005] } } },
      verification: { all_frozen_hashes_match: true, predictions_match_frozen: true, metrics_match_frozen: true,
        bootstrap_matches_frozen: true, no_graph_split_leakage: true, no_training_performed: true },
      limitations: ["Frozen sample only; no causal interpretation."], source: { title: "Saved SDSS sample" },
    } };
}
function taskResult(): TaskResult {
  return { task_id: "replay-task", plan_version: 1, job_id: "replay-job", read_only: true, new_turn_claim_trust: false,
    text_release: "released", publication_ready: false, scientific_status: "exploratory", result: payload() };
}
function taskView(result = taskResult()) { return <I18nProvider><TaskResultView result={result} /></I18nProvider>; }
function blobText(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = reject;
    reader.readAsText(blob);
  });
}

beforeEach(() => { localStorage.setItem("astro_lang", "en"); });
afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); localStorage.removeItem("astro_lang"); });

describe("frozen Newton–SFR replay", () => {
  it("shows all six held-out results, sample sizes and the failed primary criterion without suggesting new science", () => {
    render(taskView());
    const table = screen.getByRole("table", { name: "Grouped held-out test comparison" });
    expect(within(table).getAllByRole("row")).toHaveLength(7);
    expect(within(table).getAllByText("Ridge regression")).toHaveLength(3);
    expect(within(table).getAllByText("Neural predictor (MLP)")).toHaveLength(3);
    expect(within(table).getAllByText("Added neural gravity indicator")).toHaveLength(2);
    expect(within(table).getByText("0.22")).toBeVisible();
    expect(screen.getByText("100")).toBeVisible();
    expect(screen.getByText("34")).toBeVisible();
    expect(screen.getByText("The preset primary improvement criterion was not met.")).toBeVisible();
    expect(screen.getByText(/does not establish improved SFR prediction/)).toBeVisible();
    expect(screen.getAllByText("Verified")).toHaveLength(3);
    fireEvent.click(screen.getByText("Paired error differences · 95% intervals"));
    expect(screen.getByText("[-0.03, 0.01]")).toBeVisible();
    expect(screen.getByText(/Positive values favor the second variant/)).toBeVisible();
  });
  it("does not infer numerical reproducibility from matching file hashes alone", () => {
    const result = taskResult();
    const data = payload();
    data.newton_sfr.verification.predictions_match_frozen = false;
    result.result = data;
    render(taskView(result));
    expect(screen.getByText("Not verified")).toBeVisible();
    expect(screen.getAllByText("Verified")).toHaveLength(2);
  });
  it.each(["withheld", "pending", "writable", "trusted-new-turn"])("hides numbers, report and downloads for unsafe task projection %s", (mode) => {
    const result = { ...taskResult(), ...(mode === "writable" ? { read_only: false } : mode === "trusted-new-turn" ? { new_turn_claim_trust: true } : { text_release: mode }) } as TaskResult;
    render(taskView(result));
    expect(screen.getByText(/Report text and downloads are unavailable/)).toBeVisible();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
    expect(screen.queryByText(/冻结实验报告|objid/)).not.toBeInTheDocument();
  });
  it("downloads the returned replay CSV and Chinese report exactly, and escapes report markup", async () => {
    const create = vi.fn<(blob: Blob) => string>(() => "blob:replay-test");
    vi.stubGlobal("URL", { createObjectURL: create, revokeObjectURL: vi.fn() });
    const downloads: string[] = [];
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) { downloads.push(this.download); });
    render(taskView());
    fireEvent.click(screen.getByRole("button", { name: "Download replayed predictions · CSV" }));
    expect(await blobText(create.mock.calls[0][0])).toBe(csv);
    expect(downloads[0]).toBe("standard-astro-2-newton-sfr-predictions.csv");
    fireEvent.click(screen.getByRole("button", { name: "Download Markdown" }));
    expect(await blobText(create.mock.calls[1][0])).toBe(report);
    expect(downloads[1]).toMatch(/report-replay-task-v1\.md$/);
    fireEvent.click(screen.getByText("Read the complete report"));
    expect(screen.getByRole("heading", { name: "冻结实验报告" })).toBeVisible();
    expect(document.querySelector("script")).toBeNull();
  });
  it("provides Chinese labels for the replay and its scientific limits", () => {
    localStorage.setItem("astro_lang", "zh");
    render(taskView());
    expect(screen.getByRole("table", { name: "分组留出测试集对比" })).toBeVisible();
    expect(screen.getByText("未达到预先设定的主要改善标准。")).toBeVisible();
    expect(screen.getAllByText("加入神经网络引力指标")).toHaveLength(2);
    expect(screen.getByRole("button", { name: "下载重新计算的预测 · CSV" })).toBeVisible();
    expect(document.body.textContent).not.toContain("tasks.newton.");
  });
  it("routes successful direct tool results to the same bounded view with downloads", () => {
    render(<I18nProvider><AutoToolResult toolName="replay_newton_sfr" result={payload()} /></I18nProvider>);
    expect(screen.getByRole("table", { name: "Grouped held-out test comparison" })).toBeVisible();
    expect(screen.getByText("Chinese experiment report")).toBeVisible();
    expect(screen.getByRole("button", { name: "Download Markdown" })).toBeVisible();
    expect(screen.queryByText(/no dedicated view/)).not.toBeInTheDocument();
  });
  it.each(["withheld", "pending"])("does not reveal direct tool data when explicitly %s", (text_release) => {
    render(<I18nProvider><AutoToolResult toolName="replay_newton_sfr" result={{ ...payload(), text_release }} /></I18nProvider>);
    expect(screen.getByText(/Report text and downloads are unavailable/)).toBeVisible();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
    expect(document.body.textContent).not.toContain("objid");
  });
  it("does not reveal a failed tool's stale numeric payload", () => {
    render(<I18nProvider><AutoToolResult toolName="replay_newton_sfr" result={{ ...payload(), success: false }} /></I18nProvider>);
    expect(screen.getByText("Not verified")).toBeVisible();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });
});
