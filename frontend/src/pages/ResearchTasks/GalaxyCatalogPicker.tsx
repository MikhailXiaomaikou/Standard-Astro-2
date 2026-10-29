import { useEffect, useRef, useState } from "react";
import type { ChangeEvent } from "react";
import { uploadGeneralFile } from "../../api/client";
import type { GalaxyAbsmagSfrInputs } from "../../api/researchTasks";
import { useI18n } from "../../i18n";

const BOOTSTRAP_CHOICES = [200, 500, 1000, 2000, 5000] as const;
const MAX_ROW_CHOICES = [2000, 5000, 20000, 50000] as const;

function numberOrEmpty(value: number): number | "" {
  return Number.isFinite(value) ? value : "";
}

export default function GalaxyCatalogPicker({ value, onChange, disabled }: {
  value: GalaxyAbsmagSfrInputs; onChange: (value: GalaxyAbsmagSfrInputs) => void; disabled?: boolean;
}) {
  const { t } = useI18n();
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState("");
  const [uploadedName, setUploadedName] = useState("");
  const alive = useRef(false);
  const uploadPending = useRef(false);
  const latestValue = useRef(value);
  useEffect(() => { latestValue.current = value; }, [value]);
  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);

  async function handleFile(event: ChangeEvent<HTMLInputElement>) {
    const input = event.target;
    const file = input.files?.[0];
    if (!file || uploadPending.current) return;
    uploadPending.current = true;
    setUploading(true); setUploadError(""); setUploadedName("");
    onChange({ ...latestValue.current, user_file: "" });
    try {
      const uploaded = await uploadGeneralFile(file);
      if (alive.current) { onChange({ ...latestValue.current, user_file: uploaded.path }); setUploadedName(uploaded.filename); }
    } catch {
      if (alive.current) setUploadError(t("tasks.galaxy.upload_failed"));
    } finally {
      uploadPending.current = false;
      if (alive.current) setUploading(false);
      input.value = "";
    }
  }

  return <div className="task-galaxy-inputs">
    <p className="task-scope">{t("tasks.galaxy.data_body")}</p>
    <label><span>{t("tasks.galaxy.catalog_profile")}</span>
      <select value={value.catalog_profile} disabled={disabled} onChange={(event) => onChange({ ...value, catalog_profile: event.target.value as GalaxyAbsmagSfrInputs["catalog_profile"] })}>
        <option value="sdss_mpajhu_csv">{t("tasks.galaxy.profile_sdss")}</option>
        <option value="generic_absmag_csv">{t("tasks.galaxy.profile_generic")}</option>
      </select></label>
    <label><span>{t("tasks.galaxy.upload")}</span><input type="file" accept=".csv,text/csv" disabled={disabled || uploading} onChange={(event) => { void handleFile(event); }} /></label>
    {uploading && <p className="tasks-muted" role="status">{t("tasks.galaxy.uploading")}</p>}
    {uploadError && <p className="tasks-error" role="alert">{uploadError}</p>}
    {uploadedName && !uploading && <p className="tasks-muted" role="status">{t("tasks.galaxy.uploaded")}: {uploadedName}</p>}
    <label><span>{t("tasks.galaxy.user_file")}</span><input value={value.user_file} required pattern="uploads/.+\.[cC][sS][vV]" disabled={disabled || uploading} placeholder={t("tasks.galaxy.user_file_placeholder")} onChange={(event) => onChange({ ...value, user_file: event.target.value.trim() })} /></label>
    <div className="task-input-pair">
      <label><span>{t("tasks.galaxy.redshift_min")}</span><input type="number" min={0} max={0.3} step="0.001" required disabled={disabled} value={numberOrEmpty(value.redshift_min)} onChange={(event) => onChange({ ...value, redshift_min: event.target.valueAsNumber })} /></label>
      <label><span>{t("tasks.galaxy.redshift_max")}</span><input type="number" min={0.001} max={0.3} step="0.001" required disabled={disabled} value={numberOrEmpty(value.redshift_max)} onChange={(event) => onChange({ ...value, redshift_max: event.target.valueAsNumber })} /></label>
    </div>
    <div className="task-input-pair">
      <label><span>{t("tasks.galaxy.ssfr_split")}</span><input type="number" min={-13} max={-9} step="0.1" required disabled={disabled} value={numberOrEmpty(value.ssfr_split_log10)} onChange={(event) => onChange({ ...value, ssfr_split_log10: event.target.valueAsNumber })} /></label>
      <label><span>{t("tasks.seed")}</span><input type="number" min={0} max={4294967295} step={1} required disabled={disabled} value={numberOrEmpty(value.random_seed)} onChange={(event) => onChange({ ...value, random_seed: event.target.valueAsNumber })} /></label>
    </div>
    <div className="task-input-pair">
      <label><span>{t("tasks.galaxy.n_bootstrap")}</span><select value={value.n_bootstrap} disabled={disabled} onChange={(event) => onChange({ ...value, n_bootstrap: Number(event.target.value) as GalaxyAbsmagSfrInputs["n_bootstrap"] })}>{BOOTSTRAP_CHOICES.map((choice) => <option key={choice} value={choice}>{choice}</option>)}</select></label>
      <label><span>{t("tasks.galaxy.max_rows")}</span><select value={value.max_rows} disabled={disabled} onChange={(event) => onChange({ ...value, max_rows: Number(event.target.value) as GalaxyAbsmagSfrInputs["max_rows"] })}>{MAX_ROW_CHOICES.map((choice) => <option key={choice} value={choice}>{choice}</option>)}</select></label>
    </div>
    <label><span>{t("tasks.galaxy.source_note")}</span><textarea maxLength={500} rows={2} disabled={disabled} value={value.source_note} placeholder={t("tasks.galaxy.source_note_placeholder")} onChange={(event) => onChange({ ...value, source_note: event.target.value })} /></label>
  </div>;
}
