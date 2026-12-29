import type { GalaxyFit, GalaxySource, GalaxySummary } from "../../api/galaxy";

export function format(value: number, digits = 4) {
  return Number(value.toPrecision(digits)).toString();
}

export function redshiftRange(group: { z_min: number; z_max: number }) {
  return `${group.z_min} ≤ z < ${group.z_max}`;
}

export function runLabel(run: GalaxySummary, zh: boolean) {
  const locale = zh ? "zh-CN" : "en-GB";
  const stamp = new Date(run.created_at).toLocaleString(locale);
  return [sourceLabel(run.source, zh), run.n.toLocaleString(locale), redshiftRange(run), stamp].join(" · ");
}

export function oneMagnitudeFactor(fit: GalaxyFit) {
  // Only quote a full magnitude step covered by the observations.
  if (fit.mr_max - fit.mr_min < 1 || Math.abs(fit.slope) >= 6) return null;
  return format(10 ** -fit.slope, 3);
}

export function sourceLabel(source: GalaxySource, zh: boolean) {
  if (source === "csv") return zh ? "导入 CSV" : "Import CSV";
  if (source === "sdss") return zh ? "在线查询 SDSS" : "Query SDSS";
  return zh ? "内置 SDSS 样本" : "Included SDSS sample";
}

// Preserve any unrecognised message from a previously saved experiment.
const warnings: Record<string, string> = {
  "样本少于 20 个，个别星系可能明显影响拟合。": "Fewer than 20 galaxies. An individual galaxy may strongly influence this fit.",
  "绝对星等取值不足 5 种，请检查测光精度和样本范围。": "Fewer than five distinct magnitudes. Check the photometry and sample range.",
  "样本未覆盖 Mr = −20，截距为外推值。": "The sample does not cover Mᵣ = −20. The intercept is extrapolated.",
};

export function fitWarning(warning: string, zh: boolean) {
  return zh ? warning : warnings[warning] ?? warning;
}

export function errorMessage(error: unknown, fallback: string) {
  const detail = (error as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail;
  return typeof detail === "string" && detail.trim() ? detail : fallback;
}
