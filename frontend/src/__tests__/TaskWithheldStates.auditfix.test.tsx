/**
 * Audit regression for task states the server added:
 *  - `pending_reason` values `task_context_invalid` and
 *    `control_integrity_failed` need a label in every locale (the task view
 *    otherwise prints the raw identifier);
 *  - a job governed by an unreleased task now comes back with `result: null`
 *    plus `result_release` / `result_withheld_reason`. The linked-record
 *    view must say "withheld pending release", not show an error or look as
 *    if the job produced nothing.
 */
import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

const mock = vi.hoisted(() => ({ get: vi.fn() }));

vi.mock("../api/client", () => ({ default: { get: mock.get }, getClaimAudit: vi.fn() }));

import { I18nProvider } from "../i18n";
import { taskChannelTranslations } from "../i18n/taskChannel";
import TaskLinkedRecords from "../pages/ResearchTasks/TaskLinkedRecords";
import type { ResearchTask } from "../api/researchTasks";

const LOCALES = ["en", "zh", "fr", "es"] as const;

const WITHHELD_REASON = "This job belongs to a research task whose result is not released; "
  + "read it through the task result once the task releases it";

function jobPayload(extra: Record<string, unknown>) {
  return {
    job_id: "job-1", tool_name: "fit_cosmology_mcmc", inputs_hash: "abc123", status: "completed", progress: 100,
    background_backend: "task_inline", session_id: null, created_at: "2026-11-01T00:00:00Z",
    started_at: "2026-11-01T00:00:01Z", completed_at: "2026-11-01T00:05:00Z", args: null, args_replayable: false, ...extra,
  };
}

function renderRecords() {
  const task = {
    id: "task-1", workspace_id: null, text_release: "pending",
    linked_records: [{ kind: "job", id: "job-1", status: "completed" }],
  } as unknown as ResearchTask;
  return render(<I18nProvider><MemoryRouter><TaskLinkedRecords task={task} /></MemoryRouter></I18nProvider>);
}

describe("task pending-reason labels (audit regression)", () => {
  it.each(["task_context_invalid", "control_integrity_failed"])("labels %s in every locale", (reason) => {
    const entry = taskChannelTranslations[`tasks.channel.pending.${reason}`];

    expect(entry).toBeDefined();
    for (const locale of LOCALES) expect(entry[locale].trim().length).toBeGreaterThan(10);
    // Translated, not the English text copied into every column.
    expect(new Set(LOCALES.map((locale) => entry[locale])).size).toBe(LOCALES.length);
  });

  it("labels the withheld job result in every locale", () => {
    const entry = taskChannelTranslations["tasks.channel.job_result_withheld"];

    expect(entry).toBeDefined();
    expect(new Set(LOCALES.map((locale) => entry[locale])).size).toBe(LOCALES.length);
    expect(entry.en).toMatch(/withheld pending release/i);
  });
});

describe("linked job whose result is withheld (audit regression)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.setItem("astro_lang", "en");
  });

  it("says the result is withheld pending release instead of showing an error or nothing", async () => {
    mock.get.mockResolvedValue({ data: jobPayload({ result: null, result_release: "pending", result_withheld_reason: WITHHELD_REASON }) });
    renderRecords();

    fireEvent.click(screen.getByRole("button"));

    const note = await screen.findByRole("status");
    expect(note).toHaveTextContent(/withheld pending release/i);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    // Lifecycle metadata stays inspectable; no result body is shown.
    expect(screen.getByText(/"job_id": "job-1"/)).toBeInTheDocument();
    expect(screen.queryByText(/"result"/)).not.toBeInTheDocument();
  });

  it.each([
    ["released by the task", { result: { _artifact_ref: "a" }, result_release: "released" }],
    ["not governed by a task", { result: { ok: true } }],
  ])("shows no withheld note for a job %s", async (_name, extra) => {
    mock.get.mockResolvedValue({ data: jobPayload(extra) });
    renderRecords();

    fireEvent.click(screen.getByRole("button"));

    expect(await screen.findByText(/"job_id": "job-1"/)).toBeInTheDocument();
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it("renders a 409 from the result endpoint as withheld, not as a failure", async () => {
    mock.get.mockRejectedValue(Object.assign(new Error("Request failed with status code 409"), {
      response: { status: 409, data: { detail: WITHHELD_REASON } },
    }));
    renderRecords();

    fireEvent.click(screen.getByRole("button"));

    expect(await screen.findByRole("status")).toHaveTextContent(/withheld pending release/i);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});
