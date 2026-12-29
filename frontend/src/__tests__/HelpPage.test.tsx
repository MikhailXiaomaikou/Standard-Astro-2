/**
 * Regression tests for the Help page.
 *
 * M3 (2026-05-18) deleted the Data Browser, ADQL, Pipeline and Workspace
 * pages (see src/App.tsx). The in-app Help must not instruct users to open
 * tabs, pages, or editor shortcuts that no longer exist anywhere in the app.
 */
import { describe, it, expect } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import HelpPage from "../pages/Help/HelpPage";
import { t } from "../i18n";

describe("HelpPage does not document M3-deleted surfaces", () => {
  it("Quick Start / Feature Overview does not mention the deleted Data Browser or Pipeline pages", () => {
    render(<HelpPage />);
    // Quick Start is the default tab and contains the Feature Overview cards.
    expect(screen.queryByText(/Data Browser/i)).toBeNull();
    expect(screen.queryByText(/Open in Pipeline/i)).toBeNull();
    expect(screen.queryByText(/Build processing graphs visually/i)).toBeNull();
  });

  it("shows the sample and published-value comparison before optional model setup", () => {
    render(<HelpPage />);
    expect(screen.getByText(/Start with sample.*without an AI key/)).toBeVisible();
    expect(screen.getByText(/Registered H₀ anchor comparison/)).toBeVisible();
    expect(screen.getByText(/configure a model service in Account/)).toBeVisible();
  });

  it("FAQ does not reference Data Browser tabs or pipeline inputs", () => {
    render(<HelpPage />);
    fireEvent.click(screen.getByRole("button", { name: "FAQ" }));
    // Question list (always visible) must not advertise the deleted
    // Quick Search / Advanced Search pages.
    expect(screen.queryByText(/Quick Search/i)).toBeNull();
    // The accordion shows one answer at a time — open each and re-check.
    const questions = Array.from(document.querySelectorAll("button")).filter(
      (b) => b.textContent?.includes("▾"),
    );
    expect(questions.length).toBeGreaterThan(0);
    for (const q of questions) {
      fireEvent.click(q);
      expect(screen.queryByText(/Data Browser/i)).toBeNull();
      expect(screen.queryByText(/pipeline inputs/i)).toBeNull();
    }
  });

  it("Keyboard shortcuts do not list Pipeline-editor bindings", () => {
    render(<HelpPage />);
    fireEvent.click(screen.getByRole("button", { name: "Keyboard Shortcuts" }));
    expect(screen.queryByText(/Pipeline editor/i)).toBeNull();
  });
});

// SANDBOX_BACKEND defaults to "disabled" and production refuses any other
// value, so run_python (and its get_adql_results / available_functions
// helpers) is invisible to the model on hosted instances. Help must describe
// the registered tools the assistant can actually call.
const SANDBOX_ONLY = /get_adql_result|available_functions|run_python|sandbox/i;

describe("HelpPage does not advertise the gated Python sandbox", () => {
  it("Quick Start and Feature Overview describe registered tools, not sandbox helpers", () => {
    const { container } = render(<HelpPage />);
    expect(container.textContent).not.toMatch(SANDBOX_ONLY);
    expect(screen.getByText(/write and run ADQL\/TAP queries against Gaia, SIMBAD, VizieR or CADC/)).toBeInTheDocument();
  });

  it("no FAQ answer promises sandboxed Python or plot exports", () => {
    const { container } = render(<HelpPage />);
    fireEvent.click(screen.getByRole("button", { name: "FAQ" }));
    const questions = Array.from(document.querySelectorAll("button")).filter(
      (b) => b.textContent?.includes("▾"),
    );
    for (const q of questions) {
      fireEvent.click(q);
      expect(container.textContent).not.toMatch(SANDBOX_ONLY);
      expect(container.textContent).not.toMatch(/plots as SVG\/PNG|publication-quality plots/i);
    }
  });
});

describe("chat copy does not offer hidden pipeline tools", () => {
  it.each(["onboard.chat_desc", "chat.ui.subtitle"])("%s", (key) => {
    // generate_pipeline is outside the cosmology tool allowlist and the
    // pipeline page was removed in M3.
    expect(t(key)).not.toMatch(/pipeline/i);
    expect(t(key)).toMatch(/ADQL/);
  });
});
