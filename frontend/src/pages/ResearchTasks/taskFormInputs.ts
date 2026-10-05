import type { TaskInputs, TaskWorkflow } from "../../api/researchTasks";

export function initialTaskInputs(workflow: TaskWorkflow): TaskInputs {
  if (workflow === "newton_sfr_replay") return { study: "sdss_newton_sfr_20261004" };
  if (workflow === "desi_dr2_bao_lcdm") return { dataset: "desi_dr2_bao", model: "lcdm", random_seed: 20260503, n_samples: 4000 };
  if (workflow === "union3_registered") return { source_document_id: "", candidate_id: "", workflow_key: "" };
  return { baseline_cosmology: "planck18", target_cosmology: "riess22_shoes" };
}
