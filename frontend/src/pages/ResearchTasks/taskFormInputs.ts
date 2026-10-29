import type { TaskInputs, TaskWorkflow } from "../../api/researchTasks";

export function initialTaskInputs(workflow: TaskWorkflow): TaskInputs {
  if (workflow === "newton_sfr_replay") return { study: "sdss_newton_sfr_20261004" };
  if (workflow === "desi_dr2_bao_lcdm") return { dataset: "desi_dr2_bao", model: "lcdm", random_seed: 20260503, n_samples: 4000 };
  if (workflow === "union3_registered") return { source_document_id: "", candidate_id: "", workflow_key: "" };
  if (workflow === "galaxy_absmag_sfr") return { user_file: "", catalog_profile: "sdss_mpajhu_csv", redshift_min: 0.02, redshift_max: 0.05, ssfr_split_log10: -11, n_bootstrap: 1000, random_seed: 20260503, max_rows: 20000, source_note: "" };
  return { baseline_cosmology: "planck18", target_cosmology: "riess22_shoes" };
}

export const GALAXY_USER_FILE_PATTERN = /^uploads\/.+\.csv$/i;

export function taskInputsReady(inputs: TaskInputs, workspaceId: string): boolean {
  if ("study" in inputs) return inputs.study === "sdss_newton_sfr_20261004";
  if ("source_document_id" in inputs) return !!(workspaceId && inputs.source_document_id && inputs.candidate_id && inputs.workflow_key);
  if ("user_file" in inputs) {
    return GALAXY_USER_FILE_PATTERN.test(inputs.user_file) && Number.isFinite(inputs.redshift_min) && Number.isFinite(inputs.redshift_max)
      && inputs.redshift_max > inputs.redshift_min && Number.isFinite(inputs.ssfr_split_log10) && Number.isFinite(inputs.random_seed);
  }
  return true;
}
