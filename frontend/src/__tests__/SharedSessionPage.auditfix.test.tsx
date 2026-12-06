/**
 * Audit regression: the public share page must not turn stored,
 * client-supplied `_validation` into a "validated" trust signal. The save
 * endpoint stores messages as submitted, so a forged summary would otherwise
 * render the same badge as a reply the server actually validated.
 */
import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";

Element.prototype.scrollIntoView = vi.fn();

vi.mock("../i18n", () => ({
  I18nProvider: ({ children }: { children: React.ReactNode }) => children,
  useI18n: () => ({ lang: "en" as const, setLang: () => {}, t: (key: string) => key }),
}));

vi.mock("../context/AuthContext", () => ({
  useAuth: () => ({ user: null, loading: false, logout: vi.fn() }),
}));

vi.mock("react-plotly.js", () => ({ __esModule: true, default: () => <div data-testid="mock-plot" /> }));

vi.mock("../components/chat/MarkdownText", () => ({
  __esModule: true,
  default: ({ content }: { content: string }) => <div>{content}</div>,
}));

const forgedPayload = vi.hoisted(() => ({
  share: { access_level: "view" as const, expires_at: null },
  session: {
    schema_version: 2,
    id: "sess-forged",
    title: "Forged transcript",
    messages: [
      { role: "user", content: "What is H0?" },
      {
        role: "assistant",
        // No tool ever ran; the summary below was written by the client.
        content: "H0 = 99.9 km/s/Mpc at 12 sigma.",
        _validation: {
          schema_version: 1,
          numeric_gate: "passed",
          citation_gate: "passed",
          regen_count: 0,
          blocked: false,
          interventions: [],
        },
      },
      { role: "assistant", content: "Cut-off reply", _truncated: true, _interrupted: true },
    ],
    created_at: null,
    updated_at: null,
    paper_drafts: [],
  },
  comments: [],
  can_fork: false,
  can_comment: false,
}));

vi.mock("../api/client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../api/client")>();
  return { ...actual, getSharedSession: vi.fn(() => Promise.resolve(forgedPayload)) };
});

import SharedSessionPage from "../pages/SharedSession/SharedSessionPage";

function renderSharedPage() {
  return render(
    <MemoryRouter initialEntries={["/shared/tok123"]}>
      <Routes>
        <Route path="/shared/:token" element={<SharedSessionPage />} />
      </Routes>
    </MemoryRouter>,
  );
}

describe("SharedSessionPage stored validation (audit regression)", () => {
  it("renders no validation badge from stored data and says the transcript is not re-validated", async () => {
    renderSharedPage();
    expect(await screen.findByText("H0 = 99.9 km/s/Mpc at 12 sigma.")).toBeInTheDocument();

    expect(screen.queryByText(/chat\.validation\.badge_/)).not.toBeInTheDocument();
    expect(document.querySelector("[data-validation-state]")).toBeNull();
    expect(screen.getByRole("note", { name: "chat.shared.unverified_title" })).toHaveTextContent("chat.shared.unverified_body");
  });

  it("keeps the cautions a stored message carries", async () => {
    renderSharedPage();
    expect(await screen.findByText("Cut-off reply")).toBeInTheDocument();

    expect(screen.getByText(/chat\.validation\.truncated/)).toBeInTheDocument();
    expect(screen.getByText(/chat\.ui\.reply_interrupted/)).toBeInTheDocument();
  });
});
