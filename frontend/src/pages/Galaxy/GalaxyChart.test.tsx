import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { GalaxyAnalysis } from "../../api/galaxy";
import GalaxyChart from "./GalaxyChart";

const analysis: GalaxyAnalysis = {
  n: 3, mr_min: -21, mr_max: -19, slope: -0.3, intercept: 0, r2: 1,
  pearson: -1, spearman: -1, rmse: 0,
  points: [
    { objID: "bright", Mr: -21, sfr_tot_p50: 0.3, z: 0.04 },
    { objID: "faint", Mr: -19, sfr_tot_p50: -0.3, z: 0.02 },
    { objID: "middle", Mr: -20, sfr_tot_p50: 0, z: 0.03 },
  ],
  bins: [{ mr: -20, median: 0, n: 1 }], warnings: [],
};

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

describe("exploratory galaxy chart", () => {
  it("places brighter galaxies on the right and navigates them in plot order", () => {
    render(<GalaxyChart analysis={analysis} zh={false} />);
    const control = screen.getByRole("slider");
    const plot = screen.getByRole("img");
    expect(plot).toHaveTextContent("→ brighter");
    const [faint, middle, bright] = Array.from(plot.querySelectorAll("g circle[cx]"));
    expect(+faint.getAttribute("cx")!).toBeLessThan(+middle.getAttribute("cx")!);
    expect(+middle.getAttribute("cx")!).toBeLessThan(+bright.getAttribute("cx")!);
    expect(+faint.getAttribute("cy")!).toBeGreaterThan(+bright.getAttribute("cy")!);
    fireEvent.focus(control);
    expect(screen.getByRole("tooltip")).toHaveTextContent("faint");
    fireEvent.keyDown(control, { key: "ArrowRight" });
    expect(screen.getByRole("tooltip")).toHaveTextContent("middle");
    fireEvent.keyDown(control, { key: "End" });
    expect(screen.getByRole("tooltip")).toHaveTextContent("bright");
    fireEvent.keyDown(control, { key: "Escape" });
    expect(screen.queryByRole("tooltip")).not.toBeInTheDocument();
  });

  it("uses observed minus fitted log SFR on a symmetric residual axis", () => {
    const data = { ...analysis, rmse: 0.17, points: [
      { ...analysis.points[0], sfr_tot_p50: 0.5 },
      { ...analysis.points[1], sfr_tot_p50: -0.5 },
      analysis.points[2],
    ] };
    render(<GalaxyChart analysis={data} zh={false} residual />);
    const control = screen.getByRole("slider");
    const chart = screen.getByRole("img", { name: /Fit residuals/ });
    const [faint, middle, bright] = Array.from(chart.querySelectorAll("g circle[cx]"), p => Number(p.getAttribute("cy")));
    expect(faint).toBeGreaterThan(middle);
    expect(bright).toBeLessThan(middle);
    expect(faint - middle).toBeCloseTo(middle - bright);
    expect(chart).toHaveTextContent("± RMSE");
    expect(chart).not.toHaveTextContent("Bin medians");
    fireEvent.focus(control);
    expect(control).toHaveAttribute("aria-valuetext", expect.stringContaining("Residual (dex) -0.2"));
    fireEvent.keyDown(control, { key: "End" });
    expect(control).toHaveAttribute("aria-valuetext", expect.stringContaining("Residual (dex) 0.2"));
  });

  it("exports a self-contained SVG with sample disclosure and no hover marker", async () => {
    const create = vi.fn<(blob: Blob) => string>(() => "blob:plot");
    const revoke = vi.fn();
    vi.stubGlobal("URL", { createObjectURL: create, revokeObjectURL: revoke });
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    render(<GalaxyChart analysis={{ ...analysis, n: 4000 }} zh />);
    fireEvent.focus(screen.getByRole("slider"));
    expect(screen.getByRole("tooltip")).toBeInTheDocument();
    vi.useFakeTimers();
    fireEvent.click(screen.getByRole("button", { name: "下载 SVG" }));
    vi.advanceTimersByTime(1000);
    expect(revoke).toHaveBeenCalledWith("blob:plot");
    vi.useRealTimers();
    const blob = create.mock.calls[0][0];
    expect(blob.type).toContain("image/svg+xml");
    const text = await new Promise<string>((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result));
      reader.onerror = reject;
      reader.readAsText(blob);
    });
    const doc = new DOMParser().parseFromString(text, "image/svg+xml");
    expect(doc.documentElement.tagName).toBe("svg");
    expect(doc.documentElement.textContent).toContain("探索性分析 · 显示 3 / 4000 个星系");
    expect(doc.documentElement.textContent).toContain("分箱中位数");
    expect(text).not.toMatch(/data-selection|NaN|Infinity/);
  });
});
