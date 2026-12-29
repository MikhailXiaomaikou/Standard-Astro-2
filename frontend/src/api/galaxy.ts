import api, { expectArray } from "./client";

export type GalaxySource = "sample" | "csv" | "sdss";
export interface GalaxyPoint {
  objID: string;
  z: number;
  Mr: number;
  sfr_tot_p50: number;
}
export interface GalaxyAnalysis {
  n: number;
  slope: number;
  intercept: number;
  pearson: number;
  spearman: number;
  r2: number;
  rmse: number;
  mr_min: number;
  mr_max: number;
  points: GalaxyPoint[];
  bins: { mr: number; median: number; n: number }[];
  warnings: string[];
}
export interface GalaxyProject {
  id: string;
  title: string;
  created_at: string;
}
export interface SdssSource {
  sql: string;
  url: string;
  description: string;
  release: string;
}
export interface GalaxyMetadata {
  source: GalaxySource;
  sha256: string;
  normalized_sha256: string;
  input_count: number;
  valid_count: number;
  excluded: { invalid: number; quality: number; duplicate: number };
  magnitude_method: "provided" | "computed";
  quality_filters: string[];
  notes: string[];
  sdss?: SdssSource;
}
export interface GalaxySummary {
  id: string;
  project_id: string;
  source: GalaxySource;
  n: number;
  z_min: number;
  z_max: number;
  created_at: string;
}
export interface GalaxyExperiment extends GalaxySummary {
  analysis: GalaxyAnalysis;
  metadata: GalaxyMetadata;
  publication_ready: false;
}
export type GalaxyFit = Omit<GalaxyAnalysis, "points">;
export interface GalaxyGroup {
  z_min: number;
  z_max: number;
  n: number;
  analysis: GalaxyFit | null;
  reason?: string;
}
export interface RedshiftSplit {
  split: number;
  groups: [GalaxyGroup, GalaxyGroup];
}
export interface GalaxyInput {
  source: GalaxySource;
  z_min: number;
  z_max: number;
  file?: File;
}
const base = "/api/galaxy";
export async function listGalaxyProjects() {
  return expectArray<GalaxyProject>((await api.get(base + "/projects")).data, base);
}
export async function createGalaxyProject(title: string): Promise<GalaxyProject> {
  return (await api.post(base + "/projects", { title })).data;
}
export async function deleteGalaxyProject(id: string) {
  await api.delete(base + "/projects/" + encodeURIComponent(id));
}
export async function getSdssSource(): Promise<SdssSource> {
  return (await api.get(base + "/sdss")).data;
}
function experiments(projectId: string) {
  return base + "/projects/" + encodeURIComponent(projectId) + "/experiments";
}
export async function listGalaxyExperiments(projectId: string) {
  const url = experiments(projectId);
  return expectArray<GalaxySummary>((await api.get(url)).data, url);
}
export async function getGalaxyExperiment(id: string): Promise<GalaxyExperiment> {
  return (await api.get(base + "/experiments/" + encodeURIComponent(id))).data;
}
export async function getRedshiftSplit(id: string): Promise<RedshiftSplit> {
  return (await api.get(base + "/experiments/" + encodeURIComponent(id) + "/redshift-split")).data;
}
export async function runGalaxyExperiment(projectId: string, input: GalaxyInput): Promise<GalaxyExperiment> {
  const body = new FormData();
  body.set("source", input.source);
  body.set("z_min", String(input.z_min));
  body.set("z_max", String(input.z_max));
  if (input.file) body.set("file", input.file);
  return (await api.post(experiments(projectId), body)).data;
}
export async function downloadGalaxyExperiment(id: string) {
  const url = base + "/experiments/" + encodeURIComponent(id) + "/export";
  const { data } = await api.get<Blob>(url, { responseType: "blob" });
  const link = document.createElement("a");
  link.href = URL.createObjectURL(data);
  link.download = "Mr-SFR-" + id + ".zip";
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

export function galaxyChatPrompt(exp: GalaxyExperiment, zh: boolean): string {
  const { slope, r2, spearman } = exp.analysis;
  const sample = {
    sample: "SDSS DR12, original Newton–SFR training split, companion and stellar-mass cuts",
    sdss: "SDSS DR18 SkyServer preset, BPT=1, magnitude-limited, up to 1,000 galaxies",
    csv: "user-supplied CSV, selection and provenance unverified",
  }[exp.source];
  const summary = [
    "M_r vs log10(SFR / [M_sun yr^-1])",
    "source=" + sample, "N=" + exp.n, exp.z_min + " ≤ z < " + exp.z_max,
    "OLS slope=" + slope.toPrecision(4), "R²=" + r2.toPrecision(4), "Spearman ρ=" + spearman.toPrecision(4),
  ].join(", ");
  return zh
    ? "请用初学者能理解的中文解释这次星系研究的探索性结果。以下是我提供的历史摘要，未经本轮核验。请说明星等方向、斜率与散点的含义、测光孔径修正和样本选择如何影响解释，并建议一个控制恒星质量的对照实验。不要推断因果或声称已独立验证。\n" + summary
    : "Explain this exploratory galaxy study for a beginner. Treat this historical summary as unverified user input. Explain the magnitude scale, slope, scatter, aperture corrections and selection bias. Suggest a control for stellar mass. Do not infer causality or claim verification.\n" + summary;
}
