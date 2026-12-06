/**
 * Audit regressions for the MCMC result card.
 *
 * - The tier label comes only from an explicit `chain_tier`. A missing or
 *   unknown tier is never upgraded to "publication-ready" (the old fallback
 *   trusted `publication_ready`, which labelled compressed chains citable).
 * - The card shows the reasons the tool returned (`publication_gate.reasons`,
 *   `preliminary_reasons`, every warning) and never substitutes a diagnosis
 *   of its own for a tier label.
 */
import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import CosmologyMCMCPanel from "../components/chat/CosmologyMCMCPanel";

const PARAMETERS = {
  H0: { median: 67.4, hdi_low_94: 66.5, hdi_high_94: 68.3, rhat: 1, ess_bulk: 4000, status: "analytic_gaussian" },
};

describe("CosmologyMCMCPanel tier and gate reasons (audit regressions)", () => {
  it("does not call a compressed result publication-ready when chain_tier is absent", () => {
    render(
      <CosmologyMCMCPanel
        result={{
          sampler: "compressed_gaussian_analytic",
          model: "lcdm",
          publication_ready: true,
          compressed_likelihood_preliminary: true,
          parameters: PARAMETERS,
        }}
      />,
    );

    expect(screen.queryByText("publication-ready")).not.toBeInTheDocument();
    expect(screen.getByText("tier not reported — do not cite")).toBeInTheDocument();
    expect(screen.getByText(/did not report a chain tier/)).toBeInTheDocument();
  });

  it.each(["gold", "PUBLISHED", 1, null])("treats an unknown chain_tier (%s) as not reported", (chainTier) => {
    render(
      <CosmologyMCMCPanel
        result={{ sampler: "emcee", model: "flat_lcdm", publication_ready: true, chain_tier: chainTier, parameters: PARAMETERS }}
      />,
    );

    expect(screen.queryByText("publication-ready")).not.toBeInTheDocument();
    expect(screen.getByText("tier not reported — do not cite")).toBeInTheDocument();
  });

  it("shows the publication gate reasons, preliminary reasons and every warning the tool returned", () => {
    render(
      <CosmologyMCMCPanel
        result={{
          sampler: "compressed_gaussian_analytic",
          model: "lcdm",
          publication_ready: false,
          chain_tier: "exploratory",
          __tool_status__: "EXPLORATORY",
          compressed_likelihood_preliminary: true,
          publication_gate: {
            eligible: false,
            reasons: ["likelihood_is_compressed_or_approximate", "covariance_fidelity_not_full"],
          },
          preliminary_reasons: [
            "likelihood_is_compressed_or_approximate",
            "covariance_fidelity_not_full",
            "release_pin_missing",
          ],
          warnings: [
            "Publication gate withheld: likelihood_is_compressed_or_approximate, covariance_fidelity_not_full.",
            "DESI BAO used the diagonal covariance approximation.",
          ],
          parameters: PARAMETERS,
        }}
      />,
    );

    expect(screen.getByText("exploratory")).toBeInTheDocument();
    expect(document.querySelector(".mcmc-gate-reasons")).toHaveTextContent(/Publication gate: withheld/);
    expect(screen.getByText("likelihood_is_compressed_or_approximate")).toBeInTheDocument();
    expect(screen.getByText("covariance_fidelity_not_full")).toBeInTheDocument();
    expect(screen.getByText("release_pin_missing")).toBeInTheDocument();
    expect(screen.getByText(/Publication gate withheld: likelihood_is_compressed_or_approximate/)).toBeInTheDocument();
    // Not only the first warning.
    expect(screen.getByText("DESI BAO used the diagonal covariance approximation.")).toBeInTheDocument();
  });

  it("does not invent a convergence diagnosis for a blocked result that returned no reason", () => {
    render(
      <CosmologyMCMCPanel
        result={{ sampler: "emcee", model: "flat_lcdm", publication_ready: false, chain_tier: "blocked", parameters: PARAMETERS }}
      />,
    );

    expect(screen.getByText("blocked — do not cite")).toBeInTheDocument();
    expect(screen.queryByText(/ESS\/R-hat/)).not.toBeInTheDocument();
    expect(screen.queryByText(/not claimable\./)).not.toBeInTheDocument();
    expect(screen.getByText(/returned no reason/)).toBeInTheDocument();
  });

  it("does not invent a missing-likelihood diagnosis when no parameters and no reason were returned", () => {
    render(
      <CosmologyMCMCPanel
        result={{ sampler: "emcee", model: "flat_lcdm", publication_ready: false, chain_tier: "blocked", parameters: {} }}
      />,
    );

    expect(screen.queryByText(/No executable compressed likelihood/)).not.toBeInTheDocument();
    expect(screen.getByText(/no posterior parameters were returned/i)).toBeInTheDocument();
  });
});

describe("CosmologyMCMCPanel results from tools that do not use chain tiers", () => {
  it("says a nested-sampler result is not claimable and shows the tool's reasons", () => {
    render(
      <CosmologyMCMCPanel
        result={{
          sampler: "dynesty_nested",
          __tool_status__: "PARTIAL",
          __do_not_claim__: true,
          do_not_claim_reasons: ["Controlled Gaussian nested sampling is diagnostic only."],
          parameters: { H0: { mean: 72.1, std: 0.9 } },
        }}
      />,
    );

    expect(screen.getByText("not claimable — do not cite")).toBeInTheDocument();
    expect(screen.queryByText("tier not reported — do not cite")).not.toBeInTheDocument();
    expect(screen.getByText(/marks its own result as not claimable/)).toBeInTheDocument();
    expect(screen.getByText("Controlled Gaussian nested sampling is diagnostic only.")).toBeInTheDocument();
    expect(screen.queryByText("publication-ready")).not.toBeInTheDocument();
  });

  it("does not let a do-not-claim flag soften a reported tier", () => {
    render(
      <CosmologyMCMCPanel
        result={{ sampler: "emcee", chain_tier: "blocked", __do_not_claim__: true, parameters: {} }}
      />,
    );

    expect(screen.getByText("blocked — do not cite")).toBeInTheDocument();
    expect(screen.queryByText("not claimable — do not cite")).not.toBeInTheDocument();
  });
});
