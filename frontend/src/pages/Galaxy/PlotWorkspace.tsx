import { useEffect, useRef, useState } from "react";
import {
  getGalaxyExperiment, getRedshiftSplit, type GalaxyExperiment, type GalaxyGroup, type GalaxySummary, type RedshiftSplit,
} from "../../api/galaxy";
import { Icon } from "../../components/shell/Icon";
import GalaxyChart from "./GalaxyChart";
import GalaxyIcon from "./GalaxyIcon";
import ComparisonChart from "./ComparisonChart";
import { errorMessage, fitWarning, format, oneMagnitudeFactor, redshiftRange, runLabel, sourceLabel } from "./labels";
import "./PlotWorkspace.css";

export type PlotView = "relation" | "residual" | "compare";
type Props = {
  experiment: GalaxyExperiment;
  history: GalaxySummary[];
  zh: boolean;
  view: PlotView;
  onViewChange: (view: PlotView) => void;
};
type Comparison = GalaxyExperiment | RedshiftSplit;
type LoadState = { key: string; data: Comparison } | { key: string; error: unknown };

function ComparisonResult({ data, experiment, zh, expanded, magnitude, onMove }: {
  data: Comparison; experiment: GalaxyExperiment; zh: boolean; expanded: boolean;
  magnitude?: number; onMove: (value: number) => void;
}) {
  const split = "groups" in data;
  const [a, b]: [GalaxyGroup, GalaxyGroup] = split ? data.groups : [experiment, data];
  const first = split ? (zh ? "低红移" : "Lower z") : (zh ? "当前" : "Current");
  const second = split ? (zh ? "高红移" : "Higher z") : (zh ? "对照" : "Other");
  const sameTable = split || data.metadata.normalized_sha256 === experiment.metadata.normalized_sha256;
  const overlap = a.z_min < b.z_max && b.z_min < a.z_max;
  const ratio = (g: GalaxyGroup) => g.analysis && oneMagnitudeFactor(g.analysis);
  const rows = [
    [zh ? "红移范围" : "Redshift", (g: GalaxyGroup) => `[${g.z_min}, ${g.z_max})`],
    [zh ? "星系数" : "Galaxies", (g: GalaxyGroup) => g.n.toLocaleString(zh ? "zh-CN" : "en-GB")],
    [zh ? "斜率" : "Slope", (g: GalaxyGroup) => g.analysis && format(g.analysis.slope)],
    [zh ? "亮一等的 SFR 比值" : "SFR ratio per mag brighter", ratio],
    ["R²", (g: GalaxyGroup) => g.analysis && format(g.analysis.r2)],
    ["RMSE (dex)", (g: GalaxyGroup) => g.analysis && format(g.analysis.rmse)],
  ] as const;
  return (
    <div className="galaxy-compared">
      {split && <p className="galaxy-split-note">{zh
        ? <>按区间中点 <strong>z = {data.split}</strong> 分组，分界值归入高红移组。</>
        : <>Split at the saved range midpoint <strong>z = {data.split}</strong>. The boundary belongs to the higher group.</>}</p>}
      {a.analysis && b.analysis ? (
        <ComparisonChart zh={zh} expanded={expanded} magnitude={magnitude} onMove={onMove}
          sources={[sourceLabel(experiment.source, zh), sourceLabel(split ? experiment.source : data.source, zh)]} groups={[
          { ...a, label: first, analysis: a.analysis }, { ...b, label: second, analysis: b.analysis },
        ]} />
      ) : <div className="galaxy-warning" role="status">
        {[a, b].map((g, i) => !g.analysis && <p key={i}>{zh
          ? `${i ? second : first}组无法拟合。${g.reason ?? ""}`
          : `Cannot fit the ${i ? "higher" : "lower"} redshift group (${g.n} galaxies). A fit requires at least three galaxies and variation in magnitude and log SFR.`}</p>)}
        <p>{zh ? "请扩大红移范围后重新运行，原实验不受影响。" : "Try a wider redshift range. Your saved result is unchanged."}</p>
      </div>}
      <div className="galaxy-table">
        <table>
          <caption>{zh ? "两组拟合结果" : "Group fits"}</caption>
          <thead><tr><th scope="col">{zh ? "指标" : "Measure"}</th><th scope="col">{first}</th><th scope="col">{second}</th></tr></thead>
          <tbody>{rows.map(([label, value]) => <tr key={label}>
            <th scope="row">{label}</th><td>{value(a) ?? "—"}</td><td>{value(b) ?? "—"}</td>
          </tr>)}</tbody>
        </table>
      </div>
      {[a, b].map((g, i) => g.analysis?.warnings.map(warning => <p key={i + warning} className="galaxy-warning">{i ? second : first} · {fitWarning(warning, zh)}</p>))}
      <p className="galaxy-caution">{!sameTable
        ? (zh ? "两次使用的标准化表不同，差异可能来自样本选择或测量方式。" : "The normalized catalogues differ. Selection or measurement may influence the comparison.")
        : overlap
          ? (zh ? "两次使用同一张表，红移区间重叠，可能重复使用了星系。" : "Same catalogue with overlapping redshift ranges. Some galaxies may appear in both runs.")
          : (zh ? "两组取自同一张表，红移区间不重叠。仅凭斜率差异还不能判断关系随红移演化。" : "Same catalogue with disjoint redshift ranges. A slope difference alone cannot establish evolution.")}</p>
    </div>
  );
}

export default function PlotWorkspace({ experiment, history, zh, view, onViewChange }: Props) {
  const [otherId, setOtherId] = useState("");
  const [magnitude, setMagnitude] = useState<number>();
  const [loaded, setLoaded] = useState<LoadState>();
  const dialog = useRef<HTMLDialogElement>(null);
  const [open, setOpen] = useState(false);
  const key = otherId || "split";
  const comparison = loaded?.key === key ? loaded : undefined;

  useEffect(() => {
    if (open) dialog.current?.showModal();
  }, [open]);

  useEffect(() => {
    if (view !== "compare" || comparison) return;
    let active = true;
    const request = otherId ? getGalaxyExperiment(otherId) : getRedshiftSplit(experiment.id);
    request.then(data => { if (active) setLoaded({ key, data }); })
      .catch(error => { if (active) setLoaded({ key, error }); });
    return () => { active = false; };
  }, [view, comparison, otherId, experiment.id, key]);

  const views = [
    ["relation", "plot", zh ? "关系图" : "Relation"],
    ["residual", "residual", zh ? "残差图" : "Residuals"],
    ["compare", "compare", zh ? "分组对比" : "Compare"],
  ] as const;
  const expandLabel = zh ? "放大图表" : "Expand plot";
  const source = sourceLabel(experiment.source, zh);
  const range = redshiftRange(experiment);
  const title = zh ? "r 波段绝对星等与恒星形成率" : "r-band magnitude and star formation";
  const controls = (expanded: boolean) => (
    <div className="galaxy-plot-tools">
      <div className="galaxy-views" role="group" aria-label={zh ? "图表视图" : "Plot view"}>
        {views.map(([id, icon, label]) => (
          <button key={id} type="button" aria-pressed={view === id} onClick={() => onViewChange(id)}>
            <GalaxyIcon name={icon} size={16} />{label}
          </button>
        ))}
      </div>
      {expanded
        ? <button type="button" className="galaxy-zoom" aria-label={zh ? "关闭大图" : "Close expanded plot"}
          onClick={() => dialog.current?.close()}><Icon name="close" size={19} /></button>
        : <button type="button" className="galaxy-zoom" aria-label={expandLabel} title={expandLabel} aria-haspopup="dialog"
          onClick={() => setOpen(true)}>
          <GalaxyIcon name="expand" size={16} /><span>{zh ? "放大" : "Expand"}</span>
        </button>}
    </div>
  );

  const plot = (expanded: boolean) => view === "compare" ? <>
    {history.length > 1 && <label className="galaxy-compare">
      {zh ? "对照实验" : "Comparison run"}
      <select value={otherId} onChange={e => { setMagnitude(undefined); setOtherId(e.target.value); }}>
        <option value="">{zh ? "当前样本按红移分组" : "Split this sample by redshift"}</option>
        <optgroup label={zh ? "与另一次实验比较" : "Compare with another experiment"}>
          {history.filter(item => item.id !== experiment.id).map(item =>
            <option key={item.id} value={item.id}>{runLabel(item, zh)}</option>)}
        </optgroup>
      </select>
    </label>}
    {!comparison ? <p role="status" className="galaxy-progress">{zh ? "正在准备对比…" : "Preparing comparison…"}</p>
      : "error" in comparison ? <div className="galaxy-alert" role="alert">
        {errorMessage(comparison.error, zh ? "对比暂时不可用，原实验不受影响。" : "Comparison unavailable. Your saved fit is unchanged.")}
        <button type="button" className="btn-secondary" onClick={() => setLoaded(undefined)}>{zh ? "重试" : "Retry"}</button>
      </div> : <ComparisonResult key={comparison.key} data={comparison.data} experiment={experiment} zh={zh}
        expanded={expanded} magnitude={magnitude} onMove={setMagnitude} />}
  </> : <>
    <GalaxyChart key={view} analysis={experiment.analysis} zh={zh} residual={view === "residual"} expanded={expanded}
      notes={[`${source} · ${range}`]} />
    {view === "residual" && <p className="galaxy-caution">{zh
      ? `残差 = 观测的 log₁₀ SFR − 拟合值。阴影表示 ±${format(experiment.analysis.rmse)} dex 的均方根误差范围（RMSE），不能用作置信区间。`
      : `Residual = observed log₁₀ SFR minus the fit. The band shows ±${format(experiment.analysis.rmse)} dex (RMSE). It does not measure confidence in the fit.`}</p>}
  </>;

  return (
    <div className="galaxy-plot-workspace">
      {controls(false)}
      {plot(false)}
      <dialog ref={dialog} className="galaxy-dialog" aria-label={title} onClose={() => setOpen(false)}>
        {open && <>
          <h2>{title}</h2>
          <p className="galaxy-meta">{source} · {range} · N = {experiment.n}</p>
          {controls(true)}
          {plot(true)}
        </>}
      </dialog>
    </div>
  );
}
