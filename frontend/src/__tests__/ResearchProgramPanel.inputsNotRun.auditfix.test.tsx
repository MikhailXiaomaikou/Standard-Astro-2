// Audit fix (research matrix silently dropped requested inputs): the backend
// now reports every requested dataset/model it did not run. The card must show
// that list, the per-cell tier and gate reasons, and an unverified ESS as such.
import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import ResearchProgramPanel from "../components/chat/ResearchProgramPanel";

const MATRIX_RESULT = {
  analysis_status: "RESEARCH_MATRIX_DIAGNOSTIC",
  matrix_size: 1,
  ready_cells: 1,
  inputs_not_run: [
    { kind: "dataset", key: "not_a_dataset", reason: "unknown dataset key" },
    { kind: "model", key: "w0wz", reason: "unknown model" },
  ],
  plan_candidates_not_run: [{ kind: "dataset", key: "kids1000", reason: "not placed in any cell" }],
  matrix: [
    {
      label: "BAO + CMB",
      model: "wcdm",
      dataset_keys: ["desi_dr1_bao", "planck2018_compressed"],
      result: {
        chain_tier: "exploratory",
        publication_gate_reasons: ["compressed_or_approximate_likelihood", "emcee_autocorr_time_unreliable"],
        parameters: { H0: { median: 67.9 } },
        chain_diagnostics: { proposal_ess: null, ess_bulk: null, ess_source: "emcee_autocorr_unreliable", rhat: null },
      },
    },
  ],
};

describe("ResearchProgramPanel inputs that were not run", () => {
  it("lists every requested input that was not run, with its reason", () => {
    render(<ResearchProgramPanel result={MATRIX_RESULT} />);

    const notice = screen.getByRole("note", { name: "Requested inputs that were not run" });
    expect(within(notice).getByText("not_a_dataset")).toBeInTheDocument();
    expect(within(notice).getByText(/unknown dataset key/)).toBeInTheDocument();
    expect(within(notice).getByText("w0wz")).toBeInTheDocument();
    expect(within(notice).getByText("kids1000")).toBeInTheDocument();
  });

  it("shows the notice even when the run failed and no view matches", () => {
    render(
      <ResearchProgramPanel
        result={{
          success: false,
          analysis_status: "FAILED",
          error_class: "no_valid_model",
          inputs_not_run: [{ kind: "model", key: "w0wz", reason: "unknown model" }],
        }}
      />,
    );

    expect(screen.getByRole("note", { name: "Requested inputs that were not run" })).toHaveTextContent("w0wz");
  });

  it("shows the tier, the gate reasons and an unverified ESS for a cell", () => {
    render(<ResearchProgramPanel result={MATRIX_RESULT} />);

    expect(screen.getByText(/tier exploratory/)).toHaveTextContent("emcee_autocorr_time_unreliable");
    expect(screen.getByText(/ESS unverified \(chain too short\)/)).toBeInTheDocument();
  });

  it("renders no notice when every requested input ran", () => {
    render(<ResearchProgramPanel result={{ ...MATRIX_RESULT, inputs_not_run: [], plan_candidates_not_run: [] }} />);

    expect(screen.queryByRole("note", { name: "Requested inputs that were not run" })).not.toBeInTheDocument();
  });
});
