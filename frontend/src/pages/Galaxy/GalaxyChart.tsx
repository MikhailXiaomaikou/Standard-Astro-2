import { useMemo, useState } from "react";
import type { GalaxyAnalysis } from "../../api/galaxy";
import GalaxyIcon from "./GalaxyIcon";
import PlotFrame from "./PlotFrame";
import { coordinates, downloadFigure, fitted, useFigure } from "./plot";
import { format } from "./labels";
import "./GalaxyChart.css";

function plot(data: GalaxyAnalysis, width: number, bottom: number, residual: boolean) {
  const values = data.points.map(point => ({
    ...point, delta: point.sfr_tot_p50 - fitted(data, point.Mr),
  }));
  const extent = Math.max(data.rmse, 0.01, ...values.map(point => Math.abs(point.delta)));
  const rates = [
    ...values.map(p => p.sfr_tot_p50), ...data.bins.map(b => b.median),
    fitted(data, data.mr_min), fitted(data, data.mr_max),
  ];
  const frame = coordinates(width, bottom, data.mr_min, data.mr_max,
    residual ? -extent : Math.min(...rates), residual ? extent : Math.max(...rates));
  const { x, y } = frame;
  const points = values.map(p => ({ ...p, x: x(p.Mr), y: y(residual ? p.delta : p.sfr_tot_p50) }))
    .sort((a, b) => a.x - b.x);
  const radius = points.length > 500 ? (width < 500 ? 1.7 : 2.35) : 3;
  const marks = points.map(p => <circle key={p.objID} cx={p.x} cy={p.y} r={radius} />);
  return { frame, points, marks };
}

type Props = {
  analysis: GalaxyAnalysis;
  zh: boolean;
  residual?: boolean;
  expanded?: boolean;
  notes?: string[];
};

export default function GalaxyChart({ analysis, zh, residual = false, expanded = false, notes = [] }: Props) {
  const { root, svg, width, bottom } = useFigure(expanded);
  const [selection, setSelection] = useState<number | null>(null);
  const { frame, points, marks } = useMemo(
    () => plot(analysis, width, bottom, residual), [analysis, width, bottom, residual]);
  const { left, right, top, x, y, height } = frame;
  const selected = selection === null ? null : points[selection];
  const fitLine = residual
    ? `M${left} ${y(0)}H${right}`
    : `M${x(analysis.mr_max)} ${y(fitted(analysis, analysis.mr_max))} L${x(analysis.mr_min)} ${y(fitted(analysis, analysis.mr_min))}`;
  const centerY = (top + bottom) / 2;
  const title = residual
    ? (zh ? "拟合残差与 r 波段绝对星等" : "Fit residuals against r-band absolute magnitude")
    : (zh ? "r 波段绝对星等与恒星形成率" : "r-band absolute magnitude and star formation rate");
  const yLabel = residual ? (zh ? "残差（dex）" : "Residual (dex)") : undefined;
  const legend = <>
    <g transform="translate(6 14)">
      <circle r="4.5" fill="#5b83f3" className="galaxy-chart__point" />
      <text x="12" y="4">{zh ? "星系" : "Galaxy"}</text>
    </g>
    <g transform={`translate(${zh ? 72 : 85} 14)`}>
      <path d="M0 0h19" stroke="#4338ca" strokeWidth="2.6" strokeLinecap="round" className="galaxy-chart__fit" />
      <text x="27" y="4">{residual ? (zh ? "零残差" : "Zero") : (zh ? "线性拟合" : "Linear fit")}</text>
    </g>
    <g transform={`translate(${zh ? 177 : 194} 14)`}>
      {residual ? <rect x="-7" y="-5" width="14" height="10" rx="2" fill="#a9b5fd" />
        : <rect x="-4" y="-4" width="8" height="8" rx="1" transform="rotate(45)" fill="#f59c32" className="galaxy-chart__median" />}
      <text x="12" y="4">{residual ? "± RMSE" : (zh ? "分箱中位数" : "Bin medians")}</text>
    </g>
  </>;
  const subtitle = zh
    ? `探索性分析 · 显示 ${points.length} / ${analysis.n} 个星系`
    : `Exploratory · ${points.length} of ${analysis.n} galaxies shown`;
  const instructions = zh ? "轻触、悬停或用方向键查看单个星系" : "Tap, hover or use arrow keys to inspect a galaxy";
  const sampling = zh ? "散点为抽样，拟合与中位数使用全部入选星系。" : "Dots are sampled. The fit and bin medians use all selected galaxies.";
  const detail = selected && `Mᵣ ${selected.Mr.toFixed(3)} · log₁₀ SFR ${selected.sfr_tot_p50.toFixed(3)} · z ${selected.z.toFixed(4)}`
    + (residual ? ` · ${yLabel} ${format(selected.delta)}` : "");

  return (
    <figure ref={root} className="galaxy-chart" aria-label={`${title} · ${subtitle}`}>
      <div className="galaxy-chart__plot"
        role="slider" tabIndex={0} aria-label={zh ? "按亮度查看星系" : "Inspect galaxies by brightness"}
        aria-valuemin={1} aria-valuemax={points.length} aria-valuenow={(selection ?? 0) + 1}
        aria-valuetext={selected ? `${selected.objID}, ${detail}` : instructions}
        onFocus={() => setSelection(prev => prev ?? 0)} onBlur={() => setSelection(null)}
        onKeyDown={e => {
          const index = selection ?? 0;
          const last = points.length - 1;
          const move: Record<string, number> = {
            ArrowRight: index + 1, ArrowUp: index + 1, ArrowLeft: index - 1, ArrowDown: index - 1,
            Home: 0, End: last,
          };
          if (Object.hasOwn(move, e.key)) {
            e.preventDefault();
            setSelection(Math.max(0, Math.min(last, move[e.key])));
          } else if (e.key === "Escape") setSelection(null);
        }}
        onPointerLeave={e => { if (e.pointerType === "mouse") setSelection(null); }}
        onPointerMove={inspectPoint} onPointerDown={e => {
          e.currentTarget.focus({ preventScroll: true });
          inspectPoint(e);
        }} onPointerCancel={() => setSelection(null)}
      >
        <PlotFrame ref={svg} frame={frame} title={title} subtitle={subtitle} legend={legend} zh={zh} yLabel={yLabel}>
          {residual && <rect x={left} width={right - left} y={y(analysis.rmse)}
            height={y(-analysis.rmse) - y(analysis.rmse)} fill="#8396fc" fillOpacity=".17" />}
          <g fill="#5b83f3" className="galaxy-chart__point" fillOpacity={points.length > 500 ? 0.55 : 0.8}>
            {marks}
          </g>
          <g fill="none" strokeLinecap="round">
            <path d={fitLine} stroke="#fff" strokeWidth="5" strokeOpacity="0.92" className="galaxy-chart__halo" />
            <path d={fitLine} stroke="#4338ca" strokeWidth="2.6" className="galaxy-chart__fit" />
          </g>
          {!residual && <g className="galaxy-chart__median" fill="#f59c32" stroke="#fff" strokeWidth="1.5">
            {analysis.bins.map(b => <rect key={b.mr} x="-4.75" y="-4.75" width="9.5" height="9.5" rx="1"
              transform={`translate(${x(b.mr)} ${y(b.median)}) rotate(45)`}>
              <title>{`Mᵣ ${b.mr.toFixed(2)} · log₁₀ SFR ${b.median.toFixed(3)} · n = ${b.n}`}</title>
            </rect>)}
          </g>}
          {selected && <g data-selection="" pointerEvents="none" className="galaxy-chart__crosshair">
            <path d={`M${left} ${selected.y}H${right} M${selected.x} ${top}V${bottom}`}
              stroke="currentColor" strokeOpacity=".6" strokeDasharray="4 4" />
            <circle cx={selected.x} cy={selected.y} r="10" fill="currentColor" fillOpacity=".16" />
            <circle cx={selected.x} cy={selected.y} r="4.5" fill="currentColor" stroke="#fff" strokeWidth="2" />
          </g>}
        </PlotFrame>
        {selected && <div className="galaxy-chart__tip" role="tooltip" style={{
          left: `${selected.x / width * 100}%`,
          top: `${selected.y / height * 100}%`,
          transform: `translate(-${selected.x / width * 100}%, ${selected.y < centerY ? "12px" : "calc(-100% - 12px)"})`,
        }}>
          <div className="galaxy-chart__id"><span>objID</span> <strong>{selected.objID}</strong></div>
          <div className="galaxy-chart__readout">
            <span>Mᵣ<strong>{selected.Mr.toFixed(3)}</strong></span>
            <span>log₁₀ SFR<strong>{selected.sfr_tot_p50.toFixed(3)}</strong></span>
            <span>z<strong>{selected.z.toFixed(4)}</strong></span>
          </div>
          {residual && <div className="galaxy-chart__delta">{yLabel}<strong>{format(selected.delta)}</strong></div>}
        </div>}
      </div>
      <figcaption>
        <span>{points.length < analysis.n && sampling + " "}{instructions}</span>
        <button type="button" className="btn-secondary btn-small" onClick={() => downloadFigure(svg.current!, residual ? "Mr-SFR-residuals.svg" : "Mr-SFR.svg", notes)}>
          <GalaxyIcon name="down" size={16} />
          {zh ? "下载 SVG" : "Download SVG"}
        </button>
      </figcaption>
    </figure>
  );

  function inspectPoint(event: React.PointerEvent<HTMLDivElement>) {
    const box = event.currentTarget.getBoundingClientRect();
    const px = (event.clientX - box.left) * width / box.width;
    const py = (event.clientY - box.top) * height / box.height;
    let distance = (event.pointerType === "mouse" ? 12 : 24) ** 2;
    let nearest = null;
    points.forEach((point, i) => {
      const d = (point.x - px) ** 2 + (point.y - py) ** 2;
      if (d < distance) {
        distance = d;
        nearest = i;
      }
    });
    setSelection(nearest);
  }
}
