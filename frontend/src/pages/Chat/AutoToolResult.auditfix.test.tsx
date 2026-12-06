// Audit fix N1: the live chat stream delivers a bounded copy of the frozen
// Newton–SFR replay. The card must render it as verified, must not offer a
// download the stream did not carry, and must still fail closed without data.
import { render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { I18nProvider } from "../../i18n";
import { AutoToolResult } from "./AutoToolResult";

// Shape and values of a real result after backend `_slim_tool_result_for_sse`
// (captured 2026-12-03); long text fields are shortened.
function streamedPayload(): Record<string, unknown> {
  return {
    success: true, __preview__: true, __original_size__: 207261, __do_not_claim__: true, __tool_status__: "EXPLORATORY",
    analysis_status: "exploratory", data_origin: "cached_real", publication_ready: false,
    claim_scope: "Recomputed frozen derived local observational sample, not a fresh archive query.",
    publication_gate_reasons: ["exploratory_internal_grouped_test", "no_external_validation"],
    source_urls: ["https://www.sdss3.org/dr12/"],
    markdown: "# NewtonNet × SDSS：冻结实验复算报告\n\n## 全部预定比较\n\n| mlp | C0 − C3 | 后者误差更大，区间不含零 |\n",
    predictions_csv__preview__: { n_chars: 174313, n_rows: 292, truncated: true },
    newton_sfr: {
      study_id: "sdss_newton_sfr_20261004", primary_success: false, primary_comparison: "ridge_C1_minus_C2",
      primary_threshold_mae_dex: 0.01,
      counts: { train: 1416, validation: 295, test: 292, test_components: 223, targets: 2003, pairs: 2224 },
      model_rows: [
        { key: "ridge_C1", family: "ridge", variant: "baseline", mae_dex: 0.17962061388109965, rmse_dex: 0.2798698336781145 },
        { key: "ridge_C2", family: "ridge", variant: "analytic", mae_dex: 0.1798910114810408, rmse_dex: 0.28008196989654033 },
        { key: "ridge_C3", family: "ridge", variant: "neural", mae_dex: 0.1798910114810408, rmse_dex: 0.2800819698965404 },
        { key: "mlp_C1", family: "mlp", variant: "baseline", mae_dex: 0.17665839165791175, rmse_dex: 0.2790470288445976 },
        { key: "mlp_C2", family: "mlp", variant: "analytic", mae_dex: 0.17793952274241587, rmse_dex: 0.27771261974522776 },
        { key: "mlp_C3", family: "mlp", variant: "neural", mae_dex: 0.17793952274241587, rmse_dex: 0.27771261974522776 },
      ],
      comparisons: {
        ridge_C1_minus_C2: { mae_dex: { difference: -0.00027039759994115786, ci95: [-0.0009359368522833623, 0.0003638969708471586] },
          rmse_dex: { difference: -0.00021213621842580688, ci95: [-0.0008911439253183176, 0.00039322799481583817] } },
        mlp_C0_minus_C3: { mae_dex: { difference: -0.004045515801156835, ci95: [-0.008063636373727558, -0.00025863861036429117] },
          rmse_dex: { difference: -0.0014188423681144036, ci95: [-0.00497236607680246, 0.0023847407632320494] } },
      },
      verification: {
        bundle_manifest_sha256: "60209b0c35d160eb606099c740471aa02ac05b38138a47c4aeac1a2236d25e71", verified_bundle_files: 67,
        all_frozen_hashes_match: true, predictions_match_frozen: true, metrics_match_frozen: true,
        bootstrap_matches_frozen: true, no_graph_split_leakage: true, no_training_performed: true,
      },
      limitations: ["Historical labels were already exposed; this is a post-primary exploratory internal grouped test."],
      source: { kind: "frozen_observational_exploratory_replay", urls: ["https://www.sdss3.org/dr12/"] },
      __stream_omitted__: ["metrics", "source.gravity_metadata", "verification.prediction_errors_by_model_dex"],
    },
  };
}

function card(result: Record<string, unknown>) {
  return render(<I18nProvider><AutoToolResult toolName="replay_newton_sfr" result={result} /></I18nProvider>);
}

beforeEach(() => { localStorage.setItem("astro_lang", "en"); });
afterEach(() => { localStorage.removeItem("astro_lang"); });

describe("Newton–SFR replay card on the live chat stream", () => {
  it("renders the slimmed stream payload as the verified replay and explains the missing CSV", () => {
    card(streamedPayload());
    const table = screen.getByRole("table", { name: "Grouped held-out test comparison" });
    expect(within(table).getAllByRole("row")).toHaveLength(7);
    expect(within(table).getAllByText("0.179621")).toHaveLength(1);
    expect(screen.getAllByText("Verified")).toHaveLength(3);
    expect(screen.queryByText("Not verified")).not.toBeInTheDocument();
    expect(screen.getByText("The preset primary improvement criterion was not met.")).toBeVisible();
    expect(screen.getByText(/does not establish improved SFR prediction/)).toBeVisible();
    expect(screen.getByText("292")).toBeVisible();
    // The report travelled with the stream, so its download is real.
    expect(screen.getByText("Chinese experiment report")).toBeVisible();
    expect(screen.getByRole("button", { name: "Download Markdown" })).toBeVisible();
    // The CSV did not: no button, and the card says where to get it.
    expect(screen.queryByRole("button", { name: /CSV/ })).not.toBeInTheDocument();
    expect(screen.getByText(/prediction table \(CSV\) is too large for the live chat stream.*run this replay under Research tasks/)).toBeVisible();
    expect(screen.queryByText(/experiment report is too large/)).not.toBeInTheDocument();
  });

  it("offers the CSV download and no omission note when the full result is present", () => {
    const full = { ...streamedPayload(), predictions_csv: "objID,ridge_C1\n1237648720142401611,-0.4\n" };
    delete (full as Record<string, unknown>).predictions_csv__preview__;
    card(full);
    expect(screen.getByRole("button", { name: "Download replayed predictions · CSV" })).toBeVisible();
    expect(screen.queryByText(/too large for the live chat stream/)).not.toBeInTheDocument();
  });

  it("says so when the report itself was too large for the stream", () => {
    const payload = streamedPayload();
    delete payload.markdown;
    payload.markdown__preview__ = { n_chars: 90000, truncated: true };
    card(payload);
    expect(screen.getAllByText("Verified")).toHaveLength(3);
    expect(screen.queryByText("Chinese experiment report")).not.toBeInTheDocument();
    expect(screen.getByText(/experiment report is too large for the live chat stream/)).toBeVisible();
  });

  it.each([
    ["no study block at all", (payload: Record<string, unknown>) => { delete payload.newton_sfr; }],
    ["an oversized study withheld by the stream", (payload: Record<string, unknown>) => {
      delete payload.newton_sfr; payload.newton_sfr__preview__ = { n_keys: 13, truncated: true };
    }],
    ["a study block that is not an object", (payload: Record<string, unknown>) => { payload.newton_sfr = ["sdss_newton_sfr_20261004"]; }],
    ["a failed replay with stale numbers", (payload: Record<string, unknown>) => { payload.success = false; }],
  ])("stays unverified with %s", (_label, mutate) => {
    const payload = streamedPayload();
    mutate(payload);
    card(payload);
    expect(screen.getByText("Not verified")).toBeVisible();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
    expect(screen.queryByText("Verified")).not.toBeInTheDocument();
    expect(screen.queryByText(/too large for the live chat stream/)).not.toBeInTheDocument();
  });

  it("gives the omission note in Chinese without leaking translation keys", () => {
    localStorage.setItem("astro_lang", "zh");
    card(streamedPayload());
    expect(screen.getByRole("table", { name: "按组留出的测试集对比" })).toBeVisible();
    expect(screen.getByText(/逐星系预测表（CSV）体积较大.*请在“研究任务”中运行这项重算/)).toBeVisible();
    expect(document.body.textContent).not.toContain("tasks.newton.");
  });
});
