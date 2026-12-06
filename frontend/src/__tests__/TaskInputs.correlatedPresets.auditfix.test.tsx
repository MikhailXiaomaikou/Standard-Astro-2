/**
 * Audit regression: the H0-anchor task form offers preset pairs the server
 * refuses (presets fitted from the same publication are correlated, so an
 * independent-Gaussian tension between them is not defined). The form has no
 * server-provided relation between presets, so it must not guess one: it
 * states the rule and shows the server's own refusal instead of
 * "Request failed with status code 422".
 */
import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";

const mock = vi.hoisted(() => ({ create: vi.fn() }));

vi.mock("../i18n", () => ({ useI18n: () => ({ lang: "en", t: (key: string) => key }) }));
vi.mock("../api/client", () => ({
  getRuntimeConfig: vi.fn(async () => ({ research_tasks_enabled: true })),
}));
vi.mock("../api/researchTasks", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../api/researchTasks")>();
  return { ...actual, createTask: mock.create };
});

import { taskError } from "../api/researchTasks";
import TaskComposer from "../pages/ResearchTasks/TaskComposer";

const SERVER_REASON = "planck18 and planck18_bao are fitted from the same publication (2020A&A...641A...6P) and share data, "
  + "so an independent-Gaussian H0 tension between them is not defined. Choose anchors from independent measurements";

// Shape of FastAPI's 422 for this request: one entry per union branch tried.
function correlatedPresetRefusal() {
  const input = { baseline_cosmology: "planck18", target_cosmology: "planck18_bao" };
  return Object.assign(new Error("Request failed with status code 422"), {
    response: {
      status: 422,
      data: {
        detail: [
          { type: "value_error", loc: ["body", "inputs", "function-after[distinct_presets(), AnchorInputs]"], msg: `Value error, ${SERVER_REASON}`, input, ctx: { error: {} } },
          { type: "extra_forbidden", loc: ["body", "inputs", "BaoInputs", "baseline_cosmology"], msg: "Extra inputs are not permitted", input: "planck18" },
          { type: "missing", loc: ["body", "inputs", "Union3Inputs", "source_document_id"], msg: "Field required", input },
          { type: "missing", loc: ["body", "inputs", "NewtonSfrInputs", "study"], msg: "Field required", input },
        ],
      },
    },
  });
}

describe("H0-anchor preset pairs (audit regression)", () => {
  beforeEach(() => { vi.clearAllMocks(); });

  it("reads the server's reason out of a request-validation refusal", () => {
    expect(taskError(correlatedPresetRefusal(), "fallback")).toBe(SERVER_REASON);
  });

  it("keeps the existing behaviour for other error shapes", () => {
    expect(taskError({ response: { data: { detail: "Task intake is stopped" } } }, "fallback")).toBe("Task intake is stopped");
    expect(taskError({ response: { data: { detail: { message: "Stale version" } } } }, "fallback")).toBe("Stale version");
    expect(taskError({ response: { data: { detail: [{ type: "missing", loc: ["body", "title"], msg: "Field required" }] } } }, "fallback")).toBe("fallback");
    expect(taskError(new Error("Network Error"), "fallback")).toBe("Network Error");
  });

  it("shows the server's refusal of a correlated pair in the composer", async () => {
    mock.create.mockRejectedValue(correlatedPresetRefusal());
    render(<TaskComposer initialGoal="Compare two anchors" onCreated={() => {}} />);
    fireEvent.change(screen.getByLabelText("tasks.name"), { target: { value: "Anchor check" } });
    fireEvent.change(screen.getByLabelText("tasks.workflow"), { target: { value: "h0_anchor_comparison" } });
    fireEvent.change(screen.getByLabelText("tasks.comparison"), { target: { value: "planck18_bao" } });

    fireEvent.click(screen.getByRole("button", { name: "tasks.create" }));

    await waitFor(() => expect(mock.create).toHaveBeenCalledTimes(1));
    expect(mock.create.mock.calls[0][0].inputs).toEqual({ baseline_cosmology: "planck18", target_cosmology: "planck18_bao" });
    expect(await screen.findByRole("alert")).toHaveTextContent(SERVER_REASON);
  });

  it("states the independence rule next to the anchor choices", () => {
    render(<TaskComposer onCreated={() => {}} />);
    expect(screen.queryByText("tasks.anchor_independent_hint")).not.toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("tasks.workflow"), { target: { value: "h0_anchor_comparison" } });

    const hint = screen.getByText("tasks.anchor_independent_hint");
    expect(screen.getByLabelText("tasks.baseline")).toHaveAttribute("aria-describedby", hint.id);
    expect(screen.getByLabelText("tasks.comparison")).toHaveAttribute("aria-describedby", hint.id);
  });
});
