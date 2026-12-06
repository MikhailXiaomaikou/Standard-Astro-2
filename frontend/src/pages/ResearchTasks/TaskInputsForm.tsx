import { useId } from "react";
import type { TaskInputs } from "../../api/researchTasks";
import { useI18n } from "../../i18n";

export default function TaskInputsForm({ value, onChange, disabled }: { value: TaskInputs; onChange: (value: TaskInputs) => void; disabled?: boolean }) {
  const { t } = useI18n();
  const anchorHintId = useId();
  if ("study" in value) return <dl className="task-linked-inputs"><div><dt>{t("tasks.newton.study")}</dt><dd>{t("tasks.newton.study_name")}</dd></div><div><dt>{t("tasks.newton.inputs")}</dt><dd>{t("tasks.newton.inputs_body")}</dd></div></dl>;
  if ("source_document_id" in value) return <dl className="task-linked-inputs">{Object.entries(value).map(([key, input]) => <div key={key}><dt>{t(`tasks.channel.${key}`)}</dt><dd>{input || "—"}</dd></div>)}</dl>;
  if ("dataset" in value) return <div className="task-input-pair"><label><span>{t("tasks.dataset")}</span><input value="DESI DR2 BAO · ΛCDM" readOnly /></label><label><span>{t("tasks.seed")}</span><input type="number" min={0} max={4294967295} required step={1} disabled={disabled} value={Number.isFinite(value.random_seed) ? value.random_seed : ""} onChange={(event) => onChange({ ...value, random_seed: event.target.valueAsNumber })} /></label></div>;
  return <div className="task-input-pair">{(["baseline_cosmology", "target_cosmology"] as const).map((key) => <label key={key}>
    <span>{t(key === "baseline_cosmology" ? "tasks.baseline" : "tasks.comparison")}</span>
    <select value={value[key]} disabled={disabled} aria-describedby={anchorHintId} onChange={(event) => onChange({ ...value, [key]: event.target.value })}>
      <option value="planck18">Planck 2018 · CMB</option><option value="planck18_bao">Planck 2018 + BAO</option>
      <option value="freedman21_trgb">Freedman 2021 · TRGB</option><option value="riess22_shoes">Riess 2022 · SH0ES</option>
    </select></label>)}
    {/* No server-provided relation between presets exists, so the rule is stated rather than guessed per pair. */}
    <p id={anchorHintId} className="task-input-note">{t("tasks.anchor_independent_hint")}</p></div>;
}
