/**
 * Audit regression: the task composer offered every workflow whatever the
 * server had enabled, so a Union3 task could be drafted on a server that will
 * never run it. The composer now reads the public runtime flags.
 */
import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

const mock = vi.hoisted(() => ({ config: vi.fn(), create: vi.fn() }));

vi.mock("../i18n", () => ({ useI18n: () => ({ lang: "en", t: (key: string) => key }) }));
vi.mock("../api/client", () => ({
  getRuntimeConfig: mock.config,
  listResearchWorkspaces: vi.fn(async () => ({ items: [] })),
  listSourceDocuments: vi.fn(async () => ({ items: [] })),
  listRegisteredWorkflows: vi.fn(async () => ({ items: [] })),
}));
vi.mock("../api/researchTasks", () => ({
  createTask: mock.create,
  taskError: (_error: unknown, fallback: string) => fallback,
}));

import TaskComposer from "../pages/ResearchTasks/TaskComposer";

function option(value: string): HTMLOptionElement {
  const select = screen.getByLabelText("tasks.workflow") as HTMLSelectElement;
  return Array.from(select.options).find((item) => item.value === value) as HTMLOptionElement;
}

describe("TaskComposer server feature flags (audit regression)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("does not offer the Union3 workflow when the server has it disabled", async () => {
    mock.config.mockResolvedValue({ research_tasks_enabled: true, research_tasks_union3_enabled: false });
    render(<TaskComposer onCreated={() => {}} />);

    await waitFor(() => expect(option("union3_registered").disabled).toBe(true));
    expect(option("union3_registered")).toHaveTextContent("tasks.workflow_not_enabled");
    // The workflows without a server flag stay available.
    expect(option("desi_dr2_bao_lcdm").disabled).toBe(false);
    expect(option("h0_anchor_comparison").disabled).toBe(false);
    expect(option("newton_sfr_replay").disabled).toBe(false);
  });

  it("refuses to create a task for a workflow the server reports as disabled", async () => {
    mock.config.mockResolvedValue({ research_tasks_enabled: true });
    render(<MemoryRouter><TaskComposer initialGoal="Inspect a Union3 claim" onCreated={() => {}} /></MemoryRouter>);
    // Selected before the configuration arrived (or restored by the browser).
    fireEvent.change(screen.getByLabelText("tasks.workflow"), { target: { value: "union3_registered" } });
    fireEvent.change(screen.getByLabelText("tasks.name"), { target: { value: "Union3 draft" } });

    expect(await screen.findByText("tasks.workflow_unavailable")).toBeInTheDocument();
    const submit = screen.getByRole("button", { name: "tasks.create" });
    expect(submit).toBeDisabled();
    fireEvent.submit(submit.closest("form") as HTMLFormElement);
    expect(mock.create).not.toHaveBeenCalled();
  });

  it("offers the Union3 workflow when the server enables it", async () => {
    mock.config.mockResolvedValue({ research_tasks_enabled: true, research_tasks_union3_enabled: true });
    render(<TaskComposer onCreated={() => {}} />);

    await waitFor(() => expect(mock.config).toHaveBeenCalled());
    await waitFor(() => expect(option("union3_registered").disabled).toBe(false));
    expect(option("union3_registered")).not.toHaveTextContent("tasks.workflow_not_enabled");
    expect(screen.queryByText("tasks.workflow_unavailable")).not.toBeInTheDocument();
  });

  it("does not offer a flagged workflow when the server configuration cannot be read", async () => {
    mock.config.mockRejectedValue(new Error("network"));
    render(<TaskComposer onCreated={() => {}} />);

    await waitFor(() => expect(option("union3_registered").disabled).toBe(true));
    expect(option("union3_registered")).toHaveTextContent("tasks.workflow_unconfirmed");
    expect(option("desi_dr2_bao_lcdm").disabled).toBe(false);
  });
});
