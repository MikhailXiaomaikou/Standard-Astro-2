import { useEffect, useRef, useState, type FormEvent } from "react";
import { getSdssSource, type GalaxyInput, type GalaxySummary, type GalaxySource, type SdssSource } from "../../api/galaxy";
import GalaxyIcon from "./GalaxyIcon";
import { Icon } from "../../components/shell/Icon";
import { sourceLabel } from "./labels";

function SkyServer({ zh }: { zh: boolean }) {
  const [source, setSource] = useState<SdssSource | null>(null);
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [copy, setCopy] = useState<"idle" | "copied" | "manual">("idle");
  const query = useRef<HTMLPreElement>(null);
  useEffect(() => {
    let active = true;
    getSdssSource().then((info) => { if (active) setSource(info); })
      .catch(() => { if (active) setFailed(true); });
    return () => { active = false; };
  }, [attempt]);

  useEffect(() => {
    if (copy !== "copied") return;
    const reset = window.setTimeout(() => setCopy("idle"), 2500);
    return () => window.clearTimeout(reset);
  }, [copy]);

  async function copyQuery() {
    if (!source) return;
    try {
      await navigator.clipboard.writeText(source.sql);
      setCopy("copied");
    } catch {
      if (!query.current) return;
      window.getSelection()?.selectAllChildren(query.current);
      setCopy("manual");
    }
  }

  return (
    <>
      <p>{zh ? "从 SDSS DR18 查询最多 1,000 个形成恒星的星系（0.02 ≤ z < 0.06）。网络受限时，可复制 SQL 到 SkyServer 运行，再导入 CSV。"
        : "Query up to 1,000 star-forming galaxies from SDSS DR18 (0.02 ≤ z < 0.06). If the network blocks access, run the SQL in SkyServer and import the CSV."}</p>
      <details>
        <summary>{zh ? "查看 SQL 与手动下载方法" : "SQL and manual download"}</summary>
        {source ? <>
          <div className="galaxy-query-actions">
            <button type="button" className="btn-secondary btn-small" onClick={copyQuery} aria-live="polite">
              <GalaxyIcon name={copy === "copied" ? "check" : "copy"} size={15} />
              {copy === "copied" ? (zh ? "已复制" : "Copied") : (zh ? "复制 SQL" : "Copy SQL")}
            </button>
            <a href={source.url} target="_blank" rel="noreferrer">SkyServer <Icon name="external" size={14} /></a>
          </div>
          {copy === "manual" && <p role="status">{zh ? "浏览器未允许自动复制，请手动复制下方 SQL。" : "Clipboard unavailable. Copy the SQL below manually."}</p>}
          <p>{zh ? "在 SkyServer 粘贴并运行，选择 CSV 格式，保留表头和完整 objID。" : "Paste and run in SkyServer. Choose CSV and keep the header and all objID digits."}</p>
          <pre ref={query} className="galaxy-code">{source.sql}</pre>
        </> : failed ? <div className="galaxy-alert" role="alert">
          {zh ? "未能读取 SQL。" : "Could not load the SQL."}
          <button type="button" className="btn-secondary btn-small" onClick={() => { setFailed(false); setAttempt(n => n + 1); }}>
            {zh ? "重试" : "Retry"}
          </button>
        </div> : <p role="status">{zh ? "正在读取 SQL…" : "Loading SQL…"}</p>}
      </details>
    </>
  );
}

type Props = {
  initial: GalaxySummary | null;
  current: GalaxySummary | null;
  zh: boolean;
  disabled: boolean;
  running: boolean;
  onRun: (input: GalaxyInput) => void;
};

export default function ExperimentForm({ initial, current, zh, disabled, running, onRun }: Props) {
  const [source, setSource] = useState<GalaxySource>(initial?.source ?? "sample");
  const [file, setFile] = useState<File>();
  const fileInput = useRef<HTMLInputElement>(null);
  const [submittedFile, setSubmittedFile] = useState<File>();
  const [lower, setLower] = useState(String(initial?.z_min ?? 0.02));
  const [upper, setUpper] = useState(String(initial?.z_max ?? 0.06));
  const invalidRange = !lower || !upper || Number(lower) < 0 || Number(upper) > 1 || Number(lower) >= Number(upper);
  const tooLarge = file && file.size > 16 * 1024 * 1024;
  const invalid = invalidRange || (source === "csv" && (!file || tooLarge));

  const changed = current && (source !== current.source || Number(lower) !== current.z_min ||
    Number(upper) !== current.z_max || !lower || !upper || (source === "csv" && file && file !== submittedFile));

  function restore() {
    if (!current) return;
    setSource(current.source);
    setLower(String(current.z_min));
    setUpper(String(current.z_max));
    if (file !== submittedFile) {
      if (fileInput.current) fileInput.current.value = "";
      setFile(undefined);
    }
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    if (disabled || invalid) return;
    setSubmittedFile(file);
    onRun({
      source, z_min: Number(lower), z_max: Number(upper),
      ...(source === "csv" ? { file } : {}),
    });
  }

  return (
    <form onSubmit={submit}>
      <fieldset disabled={disabled}>
        <h2><GalaxyIcon name="sliders" />{zh ? "实验设置" : "Experiment settings"}</h2>
        <label>
          {zh ? "数据来源" : "Data source"}
          <span className="galaxy-source">
            <Icon name="database" size={16} />
            <select value={source} onChange={(e) => { setSource(e.target.value as GalaxySource); setFile(undefined); }}>
              {(["sample", "sdss", "csv"] as const).map((id) => <option key={id} value={id}>{sourceLabel(id, zh)}</option>)}
            </select>
            <GalaxyIcon name="chevron" size={16} />
          </span>
        </label>
        {source === "sample" && <p className="galaxy-catalogue">
          <strong>SDSS DR12 × MPA-JHU</strong>
          {zh ? "Newton–SFR 训练集中的 1,416 个星系，均有符合筛选条件的近邻。"
            : "1,416 galaxies with qualifying neighbours from the Newton–SFR training set."}
        </p>}
        {source === "sdss" && <SkyServer zh={zh} />}
        {source === "csv" && <>
          <label>{zh ? "选择星系表" : "Choose catalogue"}
            <input ref={fileInput} type="file" accept=".csv,text/csv" required onChange={(e) => setFile(e.target.files?.[0])} />
          </label>
          {current?.source === "csv" && !file && <p>{zh ? "再次运行时，请重新选择本地 CSV 文件。" : "Select the local CSV again to repeat this run."}</p>}
          {tooLarge && <span className="galaxy-error" role="alert">{zh ? "文件超过 16 MiB，请缩小样本。" : "File exceeds 16 MiB. Choose a smaller sample."}</span>}
          <p>{zh ? "可以直接上传本页 SQL 导出的原始 CSV（至多 1 MiB）。自备表格请用 UTF-8 编码，最多 16 MiB、10 万行，每行一个星系。保留完整的 objID，表头如下。"
            : "Use the original SkyServer CSV from this page’s query (up to 1 MiB) or your own UTF-8 catalogue (up to 16 MiB and 100,000 rows). Keep all objID digits. Use one galaxy per row with this header."}</p>
          <code className="galaxy-code">objID,z,Mr,sfr_tot_p50</code>
          <p>{zh ? "sfr_tot_p50 已是总恒星形成率的常用对数。Mr 应已校正消光并完成 K 修正。"
            : "sfr_tot_p50 must already be log₁₀ of total SFR. Mr should include extinction and K corrections."}</p>
          <details>
            <summary>{zh ? "只有视星等怎么办？" : "Only have apparent magnitude?"}</summary>
            <p>{zh ? "可用以下三列代替 Mr，K 修正以 z = 0 为基准。" : "Replace Mr with these three columns, with the K correction to z = 0."}</p>
            <code className="galaxy-code">petroMag_r, extinction_r, kcorr_r</code>
          </details>
        </>}
        {source !== "csv" && (
          <div className="galaxy-presets">
            <span>{zh ? "红移范围" : "Redshift range"} <i>z</i></span>
            <div role="group" aria-label={zh ? "红移范围预设" : "Redshift presets"}>
              {[
                ["0.02", "0.06", zh ? "全部" : "Full"],
                ["0.02", "0.04", zh ? "低红移" : "Low z"],
                ["0.04", "0.06", zh ? "高红移" : "High z"],
              ].map(([lo, hi, label]) => (
                <button type="button" key={label} title={lo + " ≤ z < " + hi}
                  aria-pressed={Number(lower) === Number(lo) && Number(upper) === Number(hi)}
                  onClick={() => { setLower(lo); setUpper(hi); }}>
                  <GalaxyIcon name="tick" size={14} />{label}
                </button>
              ))}
            </div>
          </div>
        )}
        <div className="galaxy-range">
          <label>{zh ? "红移下限（含）" : "Min z (inclusive)"}
            <input type="number" inputMode="decimal" required min={0} max={1} step="any" value={lower} onChange={(e) => setLower(e.target.value)} />
          </label>
          <label>{zh ? "红移上限（不含）" : "Max z (exclusive)"}
            <input type="number" inputMode="decimal" required min={0} max={1} step="any" value={upper} onChange={(e) => setUpper(e.target.value)} />
          </label>
        </div>
        {invalidRange && <span className="galaxy-error" role="alert">{zh ? "请输入 0 到 1 之间的红移范围，下限须小于上限。" : "Use 0 ≤ min z < max z ≤ 1."}</span>}
        <button className="btn-primary" type="submit" aria-busy={running} disabled={disabled || invalid}>
          <GalaxyIcon name="play" size={17} />
          {running ? (zh ? "正在运行…" : "Running…") : (zh ? "绘图、拟合并保存" : "Plot, fit and save")}
        </button>
        {changed ? <div className="galaxy-pending" role="status">
          <span>{zh ? "设置已改，图中仍是上次结果。" : "Settings changed. The plot still shows the saved run."}</span>
          <button type="button" onClick={restore}><GalaxyIcon name="restore" size={15} />{zh ? "还原设置" : "Restore settings"}</button>
        </div> : <p className="galaxy-footnote"><GalaxyIcon name="check" size={14} />{zh ? "每次运行均单独保存" : "Each run is saved separately"}</p>}
      </fieldset>
    </form>
  );
}
