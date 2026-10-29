/**
 * Landing page interactions: the evidence-chain explorer is keyboard
 * operable, the tier explorer states which tier can support a claim, and the
 * ask bar pre-fills (never sends) an assistant draft.
 */
import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";

vi.mock("../i18n", async () => {
  const actual = await vi.importActual<typeof import("../i18n")>("../i18n");
  return { ...actual, useI18n: () => ({ lang: "en" as const, setLang: () => {}, t: (key: string) => key }) };
});

vi.mock("../api/client", async () => {
  const actual = await vi.importActual<typeof import("../api/client")>("../api/client");
  return {
    ...actual,
    getRuntimeConfig: vi.fn(() => Promise.resolve({ research_tasks_enabled: true, focus: "cosmology" })),
    default: { ...actual.default, get: vi.fn(() => Promise.resolve({ data: { status: "ok" } })) },
  };
});

import EvidenceChain from "../pages/Landing/EvidenceChain";
import TierExplorer from "../pages/Landing/TierExplorer";
import LandingPage from "../pages/Landing/LandingPage";
import { CHAT_DRAFT_STORAGE_KEY } from "../pages/Chat/chatStorage";

describe("EvidenceChain", () => {
  it("selects links by click and arrow keys and shows what each link refuses", () => {
    render(<EvidenceChain />);
    const tabs = screen.getAllByRole("tab");
    ["claim", "result", "run", "dataset", "citation"].forEach((key, index) => {
      expect(tabs[index]).toHaveTextContent(`home.chain.${key}`);
    });
    expect(tabs[0]).toHaveAttribute("aria-selected", "true");

    fireEvent.click(tabs[3]);
    expect(tabs[3]).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("tabpanel")).toHaveTextContent("home.chain.dataset_refuses");

    fireEvent.keyDown(tabs[3], { key: "ArrowRight" });
    expect(tabs[4]).toHaveAttribute("aria-selected", "true");
    expect(tabs[4]).toHaveFocus();
    fireEvent.keyDown(tabs[4], { key: "Home" });
    expect(tabs[0]).toHaveAttribute("aria-selected", "true");
  });
});

describe("TierExplorer", () => {
  it("marks only the publication tier as able to support a claim", () => {
    render(<TierExplorer />);
    const claimLine = () => screen.getByText(/home\.tiers\.claimable/).parentElement as HTMLElement;
    for (const [tier, claimable] of [["publication", true], ["exploratory", false], ["blocked", false]] as const) {
      fireEvent.click(screen.getByRole("button", { name: `home.tiers.${tier}` }));
      expect(screen.getByRole("button", { name: `home.tiers.${tier}` })).toHaveAttribute("aria-pressed", "true");
      expect(claimLine()).toHaveTextContent(claimable ? "home.tiers.yes" : "home.tiers.no");
      expect(screen.getByText(`home.tiers.${tier}_when`)).toBeInTheDocument();
    }
  });
});

describe("Landing ask bar", () => {
  beforeEach(() => localStorage.removeItem(CHAT_DRAFT_STORAGE_KEY));

  it("stores the question as an assistant draft and opens the chat route", () => {
    render(
      <MemoryRouter initialEntries={["/"]}>
        <Routes>
          <Route path="/" element={<LandingPage />} />
          <Route path="/chat" element={<p>chat route</p>} />
        </Routes>
      </MemoryRouter>,
    );
    fireEvent.change(screen.getByLabelText("home.ask.placeholder"), { target: { value: "  Does DESI DR2 BAO prefer w ≠ −1?  " } });
    fireEvent.click(screen.getByRole("button", { name: /home\.ask\.submit/ }));
    expect(localStorage.getItem(CHAT_DRAFT_STORAGE_KEY)).toBe("Does DESI DR2 BAO prefer w ≠ −1?");
    expect(screen.getByText("chat route")).toBeInTheDocument();
  });
});
