/**
 * Route-crash resilience.
 *
 * A 200 response without the fields a page reads during render used to
 * unmount Chat, Team, Observations, Shared session, Claim audit, Papers, Bot,
 * Research, Tasks and the account research tab with a TypeError, and the
 * route boundary then kept showing its fallback even after the user
 * navigated elsewhere. These tests pin both halves: malformed
 * payloads are rejected at the API boundary (so callers take their existing
 * error path), and the route boundary resets on navigation.
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { Link, MemoryRouter, Route, Routes } from "react-router-dom";
import api, {
  UnexpectedResponseError,
  getAIBackendStatus,
  getAlertStats,
  getAutomationBotProviders,
  getAutomationResearchReport,
  getAutomationResearchStatus,
  getAnomalyFeed,
  getAnomalyStats,
  getFriends,
  getRuntimeConfig,
  getSharedDatasets,
  getSharedPipelines,
  getTeamMembers,
  getPublicPaperDraft,
  getResearchProfile,
  getSharedSession,
  listCapabilityRequests,
  listChatSessions,
  listClaimAudits,
  listPaperDrafts,
  listResearchHistory,
  listResearchJobs,
  listResearchWorkspaces,
  listSourceDocuments,
} from "../api/client";
import { getTaskEvents, listTasks } from "../api/researchTasks";
import RouteErrorBoundary from "../components/RouteErrorBoundary";

function respondWith(data: unknown) {
  return vi.spyOn(api, "get").mockResolvedValue({ data } as never);
}

describe("API boundary rejects payloads that would crash a page", () => {
  afterEach(() => vi.restoreAllMocks());

  it.each([
    ["ai backend status", () => getAIBackendStatus()],
    ["friends", () => getFriends()],
    ["shared session", () => getSharedSession("token")],
    ["claim audits", () => listClaimAudits()],
    ["alert stats", () => getAlertStats()],
    ["chat sessions", () => listChatSessions()],
    ["paper drafts", () => listPaperDrafts()],
    ["public paper", () => getPublicPaperDraft("token")],
    ["research profile", () => getResearchProfile()],
    ["research history", () => listResearchHistory()],
    ["research jobs", () => listResearchJobs()],
    ["workspaces", () => listResearchWorkspaces()],
    ["workspace sources", () => listSourceDocuments("w")],
    ["capability requests", () => listCapabilityRequests()],
    ["bot providers", () => getAutomationBotProviders()],
    ["bot research status", () => getAutomationResearchStatus()],
    ["bot research report", () => getAutomationResearchReport()],
    ["research tasks", () => listTasks()],
    ["task events", () => getTaskEvents("t")],
    ["team members", () => getTeamMembers()],
    ["shared pipelines", () => getSharedPipelines()],
    ["shared datasets", () => getSharedDatasets()],
    ["anomaly feed", () => getAnomalyFeed()],
    ["anomaly stats", () => getAnomalyStats()],
  ])("%s: an empty object becomes UnexpectedResponseError", async (_name, call) => {
    respondWith({});
    await expect(call()).rejects.toBeInstanceOf(UnexpectedResponseError);
  });

  it("rejects a runtime config body that is not an object (e.g. a proxy's HTML page)", async () => {
    respondWith("<!doctype html><title>Bad gateway</title>");
    await expect(getRuntimeConfig()).rejects.toBeInstanceOf(UnexpectedResponseError);
    respondWith({ research_tasks_enabled: true });
    await expect(getRuntimeConfig()).resolves.toEqual({ research_tasks_enabled: true });
  });

  it("passes well-formed payloads through unchanged", async () => {
    respondWith({ configured_backends: ["anthropic"], needs_setup: false });
    await expect(getAIBackendStatus()).resolves.toMatchObject({ configured_backends: ["anthropic"], needs_setup: false });

    respondWith([]);
    await expect(getFriends()).resolves.toEqual([]);

    respondWith({ items: [], total: 0 });
    await expect(listClaimAudits()).resolves.toEqual({ items: [], total: 0 });

    respondWith({ total: 0, by_classification: {}, by_source: {}, latest_ingestion: null });
    await expect(getAlertStats()).resolves.toMatchObject({ total: 0 });

    respondWith({ share: { access_level: "view", expires_at: null }, session: { id: "s", title: "T", messages: [] } });
    await expect(getSharedSession("token")).resolves.toMatchObject({ session: { messages: [] } });

    respondWith({ items: [], total: 0 });
    await expect(listTasks()).resolves.toEqual({ items: [], total: 0 });

    // Capability requests accept both the bare-array and envelope forms.
    respondWith([]);
    await expect(listCapabilityRequests()).resolves.toEqual({ items: [], total: 0 });
    respondWith({ items: [] });
    await expect(listCapabilityRequests()).resolves.toEqual({ items: [], total: 0 });
  });
});

function Boom(): never {
  throw new Error("render exploded");
}

describe("RouteErrorBoundary", () => {
  it("shows a recoverable fallback and resets when the route changes", () => {
    const consoleError = vi.spyOn(console, "error").mockImplementation(() => {});
    render(
      <MemoryRouter initialEntries={["/broken"]}>
        <Link to="/fine">elsewhere</Link>
        <RouteErrorBoundary>
          <Routes>
            <Route path="/broken" element={<Boom />} />
            <Route path="/fine" element={<p>fine view</p>} />
          </Routes>
        </RouteErrorBoundary>
      </MemoryRouter>,
    );

    expect(screen.getByRole("alert")).toHaveTextContent("render exploded");
    fireEvent.click(screen.getByText("elsewhere"));
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.getByText("fine view")).toBeInTheDocument();
    consoleError.mockRestore();
  });
});
