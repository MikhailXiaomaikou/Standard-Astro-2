import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { GalaxyExperiment } from "../../api/galaxy";
import GalaxyPage from "./GalaxyPage";

const api = vi.hoisted(() => ({
  user: { id: "owner" } as { id: string } | null, lang: "en", enabled: true,
  projects: vi.fn(), create: vi.fn(), remove: vi.fn(), history: vi.fn(), get: vi.fn(),
  run: vi.fn(), download: vi.fn(), source: vi.fn(), split: vi.fn(),
}));
vi.mock("../../context/AuthContext", () => ({ useAuth: () => ({ user: api.user, loading: false }) }));
vi.mock("../../i18n", () => ({ useI18n: () => ({ lang: api.lang, t: (key: string) => key }) }));
vi.mock("../../api/client", () => ({ getRuntimeConfig: async () => ({ research_tasks_enabled: api.enabled }) }));
vi.mock("../../api/galaxy", async (importOriginal) => ({
  ...await importOriginal<typeof import("../../api/galaxy")>(),
  listGalaxyProjects: api.projects, createGalaxyProject: api.create, deleteGalaxyProject: api.remove,
  listGalaxyExperiments: api.history, getGalaxyExperiment: api.get, runGalaxyExperiment: api.run,
  downloadGalaxyExperiment: api.download, getSdssSource: api.source, getRedshiftSplit: api.split,
}));

const project = { id: "p", title: "My galaxies", created_at: "2026-10-20T10:00:00Z" };
const run: GalaxyExperiment = {
  id: "exp", project_id: "p", created_at: project.created_at,
  source: "sample", z_min: 0.02, z_max: 0.06, n: 3, publication_ready: false,
  analysis: {
    n: 3, slope: -0.5, intercept: 0, pearson: -1, spearman: -1, r2: 1, rmse: 0, mr_min: -21, mr_max: -19,
    points: [
      { objID: "1237648675068445173", Mr: -21, z: 0.03, sfr_tot_p50: 0.5 },
      { objID: "2", Mr: -20, z: 0.04, sfr_tot_p50: 0 },
      { objID: "3", Mr: -19, z: 0.05, sfr_tot_p50: -0.5 },
    ],
    bins: [{ mr: -20, median: 0, n: 1 }], warnings: ["Small sample"],
  },
  metadata: {
    source: "sample", sha256: "fingerprint", normalized_sha256: "canonical", input_count: 8, valid_count: 5,
    excluded: { invalid: 1, quality: 0, duplicate: 2 },
    magnitude_method: "provided", quality_filters: ["split=train"], notes: ["Training split"],
  },
};

function ChatDraft() {
  const { state } = useLocation();
  const navigate = useNavigate();
  return <>
    <p>{state.galaxyOwner} · {state.galaxyPrompt}</p>
    <button onClick={() => navigate(-1)}>Back</button>
  </>;
}

function app() {
  return <MemoryRouter initialEntries={["/galaxy"]}><Routes>
    <Route path="/galaxy" element={<GalaxyPage />} />
    <Route path="/chat" element={<ChatDraft />} />
  </Routes></MemoryRouter>;
}

const button = (name: string) => screen.getByRole("button", { name });
async function ready() {
  await waitFor(() => expect(button("Plot, fit and save")).toBeEnabled());
}

beforeEach(() => {
  vi.resetAllMocks();
  api.user = { id: "owner" };
  api.enabled = true;
  api.lang = "en";
  api.projects.mockResolvedValue([project]);
  api.create.mockResolvedValue(project);
  api.remove.mockResolvedValue(undefined);
  api.history.mockResolvedValue([]);
  api.get.mockResolvedValue(run);
  api.run.mockResolvedValue(run);
  api.download.mockResolvedValue(undefined);
  api.split.mockResolvedValue({
    split: 0.04,
    groups: [
      { ...run, z_max: 0.04, n: 1, analysis: null, reason: "Too few" },
      { ...run, z_min: 0.04, n: 2, analysis: null, reason: "Too few" },
    ],
  });
  api.source.mockResolvedValue({ sql: "SELECT TOP 1000 p.objID", url: "https://skyserver.sdss.org/" });
});

describe("Galaxy research", () => {
  it("does not request private records before sign-in or when the feature is disabled", async () => {
    api.user = null;
    const view = render(app());
    expect(screen.getByRole("link", { name: "nav.sign_in" })).toHaveAttribute("href", "/auth");
    api.user = { id: "owner" };
    api.enabled = false;
    view.rerender(app());
    expect(await screen.findByText(/Enable research tasks/)).toBeVisible();
    expect(api.projects).not.toHaveBeenCalled();
  });

  it("creates a project, runs the included catalogue, explains it, and offers export and a private draft", async () => {
    api.projects.mockResolvedValue([]);
    render(app());
    fireEvent.change(await screen.findByLabelText("Project name"), { target: { value: " My galaxies " } });
    fireEvent.click(button("Create project"));
    await ready();
    expect(api.create).toHaveBeenCalledWith("My galaxies");
    fireEvent.click(button("Plot, fit and save"));
    expect(await screen.findByText("Saved")).toBeVisible();
    expect(api.run).toHaveBeenCalledWith("p", { source: "sample", z_min: 0.02, z_max: 0.06 });
    expect(screen.getByText(/brighter galaxies have a higher/)).toBeVisible();
    expect(screen.getByText("Small sample")).toBeVisible();
    fireEvent.click(screen.getByText("Preview data and check provenance"));
    expect(screen.getByText("1237648675068445173")).toBeVisible();
    expect(screen.getByText(/2 had duplicate IDs and 2 fell outside/)).toBeVisible();
    expect(screen.getByText(/fingerprint/)).toBeVisible();
    fireEvent.click(button("Download analysis ZIP"));
    expect(api.download).toHaveBeenCalledWith("exp");
    fireEvent.click(button("Ask AI to explain"));
    expect(await screen.findByText(/owner · Explain this exploratory galaxy study/)).toHaveTextContent("unverified user input");
    expect(screen.queryByText(/1237648675068445173/)).not.toBeInTheDocument();
  });

  it("starts one named sample explicitly and leaves custom creation available", async () => {
    api.projects.mockResolvedValue([]);
    api.history.mockResolvedValue([run]);
    render(app());
    await screen.findByLabelText("Project name");
    expect(api.create).not.toHaveBeenCalled();
    expect(button("Start with sample")).toBeEnabled();
    fireEvent.click(button("Start with sample"));
    expect(await screen.findByText("Saved")).toBeVisible();
    expect(api.create).toHaveBeenCalledWith("Star formation in nearby galaxies");
    expect(api.run).toHaveBeenCalledTimes(1);
    expect(api.get).not.toHaveBeenCalled();
    expect(api.history).not.toHaveBeenCalled();
    expect(api.run).toHaveBeenCalledWith("p", { source: "sample", z_min: 0.02, z_max: 0.06 });
  });

  it("keeps the new project when starting the sample fails", async () => {
    api.projects.mockResolvedValue([]);
    api.run.mockRejectedValueOnce(new Error("missing"));
    render(app());
    fireEvent.click(await screen.findByRole("button", { name: "Start with sample" }));
    await ready();
    expect(screen.getByRole("alert")).toHaveTextContent("Project created");
    fireEvent.click(button("Plot, fit and save"));
    expect(await screen.findByText("Saved")).toBeVisible();
    expect(api.create).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("recovers a saved first fit when its response was lost", async () => {
    api.projects.mockResolvedValue([]);
    api.run.mockRejectedValueOnce(new Error("network lost"));
    api.history.mockResolvedValueOnce([run]);
    render(app());
    fireEvent.click(await screen.findByRole("button", { name: "Start with sample" }));
    expect(await screen.findByText("Saved")).toBeVisible();
    expect(api.get).toHaveBeenCalledWith("exp");
    expect(api.run).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("distinguishes edited settings from a saved plot and restores them without a new run", async () => {
    api.history.mockResolvedValue([run]);
    render(app());
    await screen.findByText("Saved");
    expect(screen.getByRole("heading", { name: /3.16×/ })).toBeVisible();
    fireEvent.click(button("Slope"));
    expect(screen.getByText(/0.5 dex per magnitude brighter/)).toBeVisible();
    expect(screen.getByText(/r-band luminosity by about 2.512/)).toBeVisible();
    fireEvent.keyDown(button("Slope"), { key: "Escape" });
    expect(button("Slope")).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(button("High z"));
    expect(screen.getByText(/still shows the saved run/)).toBeVisible();
    expect(screen.getByText("0.02 ≤ z < 0.06", { selector: ".galaxy-meta span" })).toBeVisible();
    fireEvent.click(button("Restore settings"));
    expect(button("Full")).toHaveAttribute("aria-pressed", "true");
    expect(screen.queryByText(/still shows the saved run/)).not.toBeInTheDocument();
    expect(api.run).not.toHaveBeenCalled();
  });

  it("does not describe a magnitude step beyond the observed range", async () => {
    api.history.mockResolvedValue([run]);
    api.get.mockResolvedValue({ ...run, analysis: { ...run.analysis, mr_min: -19.5 } });
    render(app());
    await screen.findByText("Saved");
    expect(screen.queryByRole("heading", { name: /3.16×/ })).not.toBeInTheDocument();
  });

  it("shows sparse split counts, supports retry and never writes an exploratory comparison", async () => {
    api.history.mockResolvedValue([run]);
    api.split.mockRejectedValueOnce(new Error("offline"));
    render(app());
    await screen.findByText("Saved");
    expect(api.split).not.toHaveBeenCalled();
    fireEvent.click(button("Compare"));
    expect(await screen.findByRole("alert")).toHaveTextContent("Comparison unavailable");
    fireEvent.click(button("Retry"));
    expect(await screen.findByText(/Cannot fit the lower redshift group/)).toBeVisible();
    expect(screen.queryByRole("slider")).not.toBeInTheDocument();
    expect(api.split).toHaveBeenCalledTimes(2);
    fireEvent.click(button("Residuals"));
    expect(screen.getByRole("img", { name: /residuals/ })).toBeVisible();
    fireEvent.click(button("Compare"));
    expect(api.split).toHaveBeenCalledTimes(2);
    expect(api.run).not.toHaveBeenCalled();
  });

  it("reads two fitted SFRs only inside the common range and retains the ruler across views", async () => {
    api.history.mockResolvedValue([run]);
    api.split.mockResolvedValue({ split: 0.04, groups: [
      { ...run, z_max: 0.04 },
      { ...run, z_min: 0.04, analysis: {
        ...run.analysis, mr_min: -20.5, mr_max: -19.5, intercept: 1,
      } },
    ] });
    render(app());
    fireEvent.click(await screen.findByRole("button", { name: "Compare" }));
    const ruler = await screen.findByRole("slider", { name: /Compare fitted SFR/ });
    expect(ruler).toHaveAttribute("aria-valuetext", "Mᵣ = −20, Lower z 1, Higher z 10 M☉/yr");
    fireEvent.change(ruler, { target: { value: "0" } });
    expect(ruler).toHaveAttribute("aria-valuetext", "Mᵣ = −19.5, Lower z 0.562, Higher z 5.62 M☉/yr");
    fireEvent.change(ruler, { target: { value: "1000" } });
    expect(ruler).toHaveAttribute("aria-valuetext", "Mᵣ = −20.5, Lower z 1.78, Higher z 17.8 M☉/yr");
    expect(screen.queryByText(/brighter galaxies have a higher/)).not.toBeInTheDocument();
    fireEvent.click(button("Residuals"));
    expect(screen.getByText(/above zero have higher SFR/)).toBeVisible();
    fireEvent.click(button("Compare"));
    expect(screen.getByRole("slider")).toHaveValue("1000");
    expect(api.split).toHaveBeenCalledTimes(1);
    expect(api.run).not.toHaveBeenCalled();
  });

  it("draws both fits without extrapolation when magnitude ranges are disjoint", async () => {
    api.history.mockResolvedValue([run]);
    api.split.mockResolvedValue({ split: 0.04, groups: [
      { ...run, z_max: 0.04, analysis: { ...run.analysis, mr_max: -20.2, bins: [] } },
      { ...run, z_min: 0.04, analysis: { ...run.analysis, mr_min: -19.6, bins: [] } },
    ] });
    render(app());
    fireEvent.click(await screen.findByRole("button", { name: "Compare" }));
    expect(await screen.findByText(/No shared magnitude interval/)).toBeVisible();
    expect(screen.queryByRole("slider")).not.toBeInTheDocument();
    expect(screen.getByRole("img").querySelector("[data-selection]")).toBeNull();
  });

  it("returns from the AI draft to the chosen project and saved run", async () => {
    const earlier = { ...run, id: "earlier", z_max: 0.04 };
    api.projects.mockResolvedValue([{ ...project, id: "new", title: "Newer" }, project]);
    api.history.mockImplementation(async id => id === project.id ? [run, earlier] : []);
    api.get.mockImplementation(async id => id === earlier.id ? earlier : run);
    render(app());
    await ready();
    fireEvent.change(screen.getByLabelText("My projects"), { target: { value: project.id } });
    await screen.findByText("Saved");
    fireEvent.change(screen.getByLabelText("Saved experiments"), { target: { value: earlier.id } });
    await screen.findByText("Saved");
    fireEvent.click(button("Ask AI to explain"));
    fireEvent.click(button("Back"));
    await screen.findByText("Saved");
    expect(screen.getByLabelText("My projects")).toHaveValue(project.id);
    expect(screen.getByLabelText("Saved experiments")).toHaveValue(earlier.id);
    expect(screen.getByLabelText("Max z (exclusive)")).toHaveValue(0.04);
  });

  it("shows pending operations and lets the user retry a failed export", async () => {
    let finishRun!: (result: GalaxyExperiment) => void;
    let failDownload!: () => void;
    api.run.mockReturnValueOnce(new Promise<GalaxyExperiment>(resolve => { finishRun = resolve; }));
    api.download.mockReturnValueOnce(new Promise<void>((_, reject) => { failDownload = reject; }));
    render(app());
    await ready();
    fireEvent.click(button("Plot, fit and save"));
    expect(button("Running…")).toBeDisabled();
    expect(button("Running…")).toHaveAttribute("aria-busy", "true");
    await act(async () => { finishRun(run); });
    fireEvent.click(button("Download analysis ZIP"));
    expect(button("Exporting…")).toBeDisabled();
    expect(button("Exporting…")).toHaveAttribute("aria-busy", "true");
    await act(async () => { failDownload(); });
    expect(screen.getByRole("alert")).toHaveTextContent("Download failed");
    await userEvent.click(button("Download analysis ZIP"));
    expect(api.download).toHaveBeenCalledTimes(2);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("previews adjacent redshift slices without auto-running or locking the inputs", async () => {
    render(app());
    await ready();
    expect(button("Full")).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(button("Low z"));
    expect(screen.getByLabelText("Min z (inclusive)")).toHaveValue(0.02);
    expect(screen.getByLabelText("Max z (exclusive)")).toHaveValue(0.04);
    fireEvent.click(button("High z"));
    expect(screen.getByLabelText("Min z (inclusive)")).toHaveValue(0.04);
    expect(screen.getByLabelText("Max z (exclusive)")).toHaveValue(0.06);
    expect(button("High z")).toHaveAttribute("aria-pressed", "true");
    expect(api.run).not.toHaveBeenCalled();
    fireEvent.change(screen.getByLabelText("Min z (inclusive)"), { target: { value: "0.045" } });
    expect(button("High z")).toHaveAttribute("aria-pressed", "false");
    fireEvent.click(button("Plot, fit and save"));
    expect(api.run).toHaveBeenCalledWith("p", { source: "sample", z_min: 0.045, z_max: 0.06 });
    expect(await screen.findByText("Saved")).toBeVisible();
  });

  it("validates redshift and file controls and never attaches the file to a different source", async () => {
    render(app());
    await ready();
    const source = screen.getByRole("combobox", { name: "Data source" });
    fireEvent.change(source, { target: { value: "csv" } });
    const submit = button("Plot, fit and save");
    expect(submit).toBeDisabled();
    const file = new File(["objID,z,Mr,sfr_tot_p50"], "galaxies.csv", { type: "text/csv" });
    await userEvent.upload(screen.getByLabelText("Choose catalogue"), file);
    const lower = screen.getByLabelText("Min z (inclusive)");
    fireEvent.change(lower, { target: { value: "0.06" } });
    expect(submit).toBeDisabled();
    fireEvent.change(lower, { target: { value: "0.04" } });
    expect(submit).toBeEnabled();
    expect((screen.getByLabelText("Choose catalogue") as HTMLInputElement).files?.[0]).toBe(file);
    api.run.mockRejectedValueOnce({ response: { data: { detail: "No valid rows" } } });
    // jsdom's native required-file check cannot see userEvent's simulated FileList.
    fireEvent.submit(submit.closest("form")!);
    expect(api.run).toHaveBeenCalledTimes(1);
    expect(await screen.findByText("No valid rows")).toBeVisible();
    expect(api.run).toHaveBeenCalledWith("p", { source: "csv", file, z_min: 0.04, z_max: 0.06 });
    fireEvent.change(source, { target: { value: "sample" } });
    fireEvent.click(submit);
    expect(api.run).toHaveBeenLastCalledWith("p", { source: "sample", z_min: 0.04, z_max: 0.06 });
    expect(await screen.findByText("Saved")).toBeVisible();
  });

  it("retries loading the official preset and copies only its SQL on request", async () => {
    api.source.mockRejectedValueOnce(new Error("offline"));
    const writeText = vi.fn().mockRejectedValueOnce(new Error("blocked")).mockResolvedValue(undefined);
    vi.stubGlobal("navigator", { clipboard: { writeText } });
    try {
      render(app());
      await ready();
      fireEvent.change(screen.getByLabelText("Data source"), { target: { value: "sdss" } });
      fireEvent.click(screen.getByText("SQL and manual download"));
      fireEvent.click(await screen.findByRole("button", { name: "Retry" }));
      const copy = await screen.findByRole("button", { name: "Copy SQL" });
      expect(writeText).not.toHaveBeenCalled();
      fireEvent.click(copy);
      expect(await screen.findByText(/Clipboard unavailable/)).toBeVisible();
      expect(window.getSelection()?.toString()).toBe("SELECT TOP 1000 p.objID");
      fireEvent.click(copy);
      expect(await screen.findByText("Copied")).toBeVisible();
      expect(writeText).toHaveBeenLastCalledWith("SELECT TOP 1000 p.objID");
      expect(api.run).not.toHaveBeenCalled();
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it("keeps manual SQL available on official query failure and does not show a previous fit as current", async () => {
    api.lang = "zh";
    api.history.mockResolvedValue([run]);
    api.run.mockRejectedValueOnce({ response: { data: { detail: "查询超时" } } });
    render(app());
    expect(await screen.findByText("已保存")).toBeVisible();
    fireEvent.change(screen.getByRole("combobox", { name: "数据来源" }), { target: { value: "sdss" } });
    fireEvent.click(screen.getByText("查看 SQL 与手动下载方法"));
    fireEvent.click(button("绘图、拟合并保存"));
    expect(await screen.findByText("查询超时")).toBeVisible();
    expect(screen.getByText("SELECT TOP 1000 p.objID")).toBeVisible();
    expect(screen.queryByRole("img")).not.toBeInTheDocument();
    fireEvent.change(screen.getByRole("combobox", { name: /实验记录/ }), { target: { value: "exp" } });
    expect(await screen.findByRole("img")).toBeVisible();
    expect(screen.queryByText("查询超时")).not.toBeInTheDocument();
  });

  it("compares a different redshift slice without mixing rows or replacing the active fit", async () => {
    const low = { ...run, id: "low", z_max: 0.04 };
    const high = { ...run, id: "high", z_min: 0.04, analysis: { ...run.analysis, slope: -0.41 } };
    const other = { ...run, id: "different", metadata: { ...run.metadata, normalized_sha256: "another" } };
    api.history.mockResolvedValue([low, high, other]);
    api.get.mockResolvedValueOnce(low).mockResolvedValueOnce(high).mockResolvedValueOnce(other);
    render(app());
    fireEvent.click(await screen.findByRole("button", { name: "Compare" }));
    expect(screen.getByLabelText("Max z (exclusive)")).toHaveValue(0.04);
    const select = screen.getByRole("combobox", { name: "Comparison run" });
    fireEvent.change(select, { target: { value: "high" } });
    expect(await screen.findByText(/disjoint redshift ranges/)).toBeVisible();
    expect(screen.getByText("-0.41")).toBeVisible();
    fireEvent.change(select, { target: { value: "different" } });
    expect(await screen.findByText(/normalized catalogues differ/)).toBeVisible();
    expect(screen.queryByText("-0.41")).not.toBeInTheDocument();
    await userEvent.click(button("Download analysis ZIP"));
    expect(api.download).toHaveBeenCalledWith("low");
  });

  it("ignores a late result after switching accounts and requires explicit confirmation to delete a project", async () => {
    let resolve!: (record: GalaxyExperiment) => void;
    api.run.mockReturnValue(new Promise<GalaxyExperiment>((done) => { resolve = done; }));
    const view = render(app());
    await ready();
    fireEvent.click(button("Plot, fit and save"));
    api.user = { id: "another" };
    api.projects.mockResolvedValue([{ ...project, id: "other", title: "Other project" }]);
    view.rerender(app());
    await ready();
    await act(async () => { resolve(run); });
    expect(screen.queryByRole("img")).not.toBeInTheDocument();
    fireEvent.click(button("Delete project"));
    fireEvent.click(button("Cancel"));
    expect(api.remove).not.toHaveBeenCalled();
    fireEvent.click(button("Delete project"));
    fireEvent.click(button("Confirm deletion"));
    expect(await screen.findByLabelText("Project name")).toBeVisible();
    expect(api.remove).toHaveBeenCalledWith("other");
  });
});
