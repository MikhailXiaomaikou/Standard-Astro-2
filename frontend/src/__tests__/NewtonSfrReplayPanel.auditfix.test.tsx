/**
 * Audit regression: the paired-differences table of the Newton–SFR replay
 * card must list every comparison the replay returned, including the B and
 * C0 control comparisons. The card used to match only C1–C3 keys, so the
 * unfavourable control comparison `mlp_C0_minus_C3` was visible only in the
 * Markdown report underneath.
 */
import { fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { I18nProvider } from "../i18n";
import NewtonSfrReplayPanel from "../components/chat/NewtonSfrReplayPanel";

// Keys and order as the frozen study returns them.
const COMPARISONS: Record<string, { mae_dex: { difference: number; ci95: number[] }; rmse_dex: { difference: number; ci95: number[] } }> = {
  ridge_B_minus_C0: { mae_dex: { difference: 0.012373, ci95: [0.001439, 0.023019] }, rmse_dex: { difference: 0.021229, ci95: [0.005622, 0.034666] } },
  ridge_C0_minus_C1: { mae_dex: { difference: -0.00488, ci95: [-0.010734, 0.002148] }, rmse_dex: { difference: -0.004795, ci95: [-0.011028, 0.002148] } },
  ridge_C1_minus_C2: { mae_dex: { difference: -0.00027, ci95: [-0.000936, 0.000364] }, rmse_dex: { difference: -0.000212, ci95: [-0.000891, 0.0005] } },
  ridge_C0_minus_C3: { mae_dex: { difference: -0.005151, ci95: [-0.011209, 0.002121] }, rmse_dex: { difference: -0.005007, ci95: [-0.011313, 0.001841] } },
  ridge_C2_minus_C3: { mae_dex: { difference: 0, ci95: [0, 0] }, rmse_dex: { difference: 0, ci95: [0, 0] } },
  mlp_C0_minus_C1: { mae_dex: { difference: -0.002764, ci95: [-0.006558, 0.000824] }, rmse_dex: { difference: -0.002753, ci95: [-0.005647, 0.000159] } },
  mlp_C1_minus_C2: { mae_dex: { difference: -0.001281, ci95: [-0.003223, 0.000659] }, rmse_dex: { difference: 0.001334, ci95: [-0.001008, 0.003528] } },
  mlp_C0_minus_C3: { mae_dex: { difference: -0.004046, ci95: [-0.008064, -0.000259] }, rmse_dex: { difference: -0.001419, ci95: [-0.004972, 0.002385] } },
  mlp_C2_minus_C3: { mae_dex: { difference: 0, ci95: [0, 0] }, rmse_dex: { difference: 0, ci95: [0, 0] } },
};

function replayResult() {
  return {
    success: true,
    analysis_status: "EXPLORATORY",
    newton_sfr: {
      study_id: "sdss_newton_sfr_20261004",
      primary_success: false,
      counts: {},
      // The replay reports model rows for C1–C3 only.
      model_rows: ["ridge", "mlp"].flatMap((family) => ["baseline", "analytic", "neural"].map((variant, index) => ({
        key: `${family}_C${index + 1}`, family, variant, mae_dex: 0.2, rmse_dex: 0.4,
      }))),
      comparisons: COMPARISONS,
      verification: {},
    },
  };
}

function differenceRows(): HTMLElement[] {
  const summary = screen.getByText("Paired error differences · 95% intervals");
  fireEvent.click(summary);
  const table = within(summary.closest("details") as HTMLElement).getByRole("table");
  return within(table).getAllByRole("row").slice(1);
}

describe("Newton–SFR replay differences table (audit regression)", () => {
  beforeEach(() => { localStorage.setItem("astro_lang", "en"); });
  afterEach(() => { localStorage.removeItem("astro_lang"); });

  it("renders the mlp_C0_minus_C3 control comparison with its interval", () => {
    render(<I18nProvider><NewtonSfrReplayPanel result={replayResult()} /></I18nProvider>);
    const row = differenceRows().find((item) => item.getAttribute("data-comparison") === "mlp_C0_minus_C3");

    expect(row).toBeDefined();
    expect(row).toHaveTextContent("Neural predictor (MLP)");
    expect(row).toHaveTextContent("Target-only controls · no neighbour inputs (C0) − Added neural gravity indicator");
    expect(row).toHaveTextContent("-0.004046");
    expect(row).toHaveTextContent("[-0.008064, -0.000259]");
  });

  it("renders every returned comparison, in the order the replay returned them", () => {
    render(<I18nProvider><NewtonSfrReplayPanel result={replayResult()} /></I18nProvider>);
    const rows = differenceRows();

    expect(rows.map((row) => row.getAttribute("data-comparison"))).toEqual(Object.keys(COMPARISONS));
    const luminosity = rows.find((row) => row.getAttribute("data-comparison") === "ridge_B_minus_C0");
    expect(luminosity).toHaveTextContent("Ridge regression");
    expect(luminosity).toHaveTextContent("Luminosity reference · Mr only (B) − Target-only controls · no neighbour inputs (C0)");
    expect(luminosity).toHaveTextContent("[0.001439, 0.023019]");
  });

  it("ignores keys that are not a known comparison", () => {
    const result = replayResult();
    result.newton_sfr.comparisons = {
      ...COMPARISONS,
      ridge_C9_minus_C1: COMPARISONS.ridge_C1_minus_C2,
      svm_C1_minus_C2: COMPARISONS.ridge_C1_minus_C2,
    };
    render(<I18nProvider><NewtonSfrReplayPanel result={result} /></I18nProvider>);

    expect(differenceRows()).toHaveLength(Object.keys(COMPARISONS).length);
  });
});
