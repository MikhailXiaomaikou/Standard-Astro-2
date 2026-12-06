/**
 * Audit regression: the citation routes require an account. An anonymous
 * visitor who opens "Cite" on a search result must be told to sign in, not
 * shown "Request failed with status code 401" or a loading line that never
 * resolves.
 */
import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";

const mock = vi.hoisted(() => ({ searchADS: vi.fn(), getBibTeX: vi.fn(), signedIn: { value: false } }));

vi.mock("../i18n", () => ({ useI18n: () => ({ lang: "en", t: (key: string) => key }) }));
vi.mock("react-plotly.js", () => ({ __esModule: true, default: () => <div data-testid="mock-plot" /> }));
vi.mock("../api/client", () => ({
  searchADS: mock.searchADS,
  getBibTeX: mock.getBibTeX,
  logOperation: vi.fn(),
  isAuthenticated: () => mock.signedIn.value,
}));

import { ActionResult } from "../pages/Chat/ActionResultViews";

const SEARCH_RESULT = {
  type: "search_results",
  data: [{ name: "M31", source: "simbad", ra: 10.6847, dec: 41.2687, object_type: "Galaxy" }],
};

function unauthorized() {
  return Object.assign(new Error("Request failed with status code 401"), {
    response: { status: 401, data: { detail: "Not authenticated" } },
  });
}

function openCitations() {
  render(<ActionResult result={SEARCH_RESULT} />);
  fireEvent.click(screen.getAllByRole("checkbox")[1]);
  fireEvent.click(screen.getByRole("button", { name: "Cite" }));
}

describe("citation lookup without an account (audit regression)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mock.signedIn.value = false;
  });

  it("asks an anonymous visitor to sign in without calling the citation API", async () => {
    mock.searchADS.mockRejectedValue(unauthorized());
    openCitations();

    expect(await screen.findByText("chat.citations.sign_in_required")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "nav.sign_in" })).toHaveAttribute("href", "/auth");
    expect(mock.searchADS).not.toHaveBeenCalled();
    expect(screen.queryByText(/Loading references/)).not.toBeInTheDocument();
    expect(screen.queryByText(/status code 401/)).not.toBeInTheDocument();
  });

  it("shows the sign-in state when the server answers 401 for an expired session", async () => {
    mock.signedIn.value = true;
    mock.searchADS.mockRejectedValue(unauthorized());
    openCitations();

    expect(await screen.findByText("chat.citations.sign_in_required")).toBeInTheDocument();
    expect(mock.searchADS).toHaveBeenCalledWith("M31");
    expect(screen.queryByText(/status code 401/)).not.toBeInTheDocument();
    expect(screen.queryByText(/Loading references/)).not.toBeInTheDocument();
  });

  it("shows the sign-in state when copying BibTeX is refused with 401", async () => {
    mock.signedIn.value = true;
    mock.searchADS.mockResolvedValue([{ bibcode: "2020A&A...641A...6P", title: "Planck 2018 results. VI.", authors: ["Planck Collaboration"], year: "2020", doi: null }]);
    mock.getBibTeX.mockRejectedValue(unauthorized());
    const alertSpy = vi.spyOn(window, "alert").mockImplementation(() => {});
    openCitations();

    fireEvent.click(await screen.findByRole("button", { name: "Copy BibTeX" }));

    expect(await screen.findByText("chat.citations.sign_in_required")).toBeInTheDocument();
    expect(alertSpy).not.toHaveBeenCalled();
    alertSpy.mockRestore();
  });

  it("still lists references for a signed-in user and reports other failures as errors", async () => {
    mock.signedIn.value = true;
    mock.searchADS.mockResolvedValue([{ bibcode: "2020A&A...641A...6P", title: "Planck 2018 results. VI.", authors: ["Planck Collaboration"], year: "2020", doi: null }]);
    openCitations();

    expect(await screen.findByText("Planck 2018 results. VI.")).toBeInTheDocument();
    expect(screen.queryByText("chat.citations.sign_in_required")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    mock.searchADS.mockRejectedValue(new Error("ADS is unavailable"));
    fireEvent.click(screen.getByRole("button", { name: "Cite" }));

    await waitFor(() => expect(screen.getByText("ADS is unavailable")).toBeInTheDocument());
    expect(screen.queryByText("chat.citations.sign_in_required")).not.toBeInTheDocument();
  });
});
