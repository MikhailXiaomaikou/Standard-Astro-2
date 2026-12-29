import type { GalaxyFit, GalaxyGroup } from "../../api/galaxy";
import { format, redshiftRange } from "./labels";
import { coordinates, downloadFigure, fitted, useFigure } from "./plot";
import PlotFrame from "./PlotFrame";
import GalaxyIcon from "./GalaxyIcon";

type Series = GalaxyGroup & { label: string; analysis: GalaxyFit };
type Props = {
  groups: [Series, Series];
  zh: boolean;
  expanded: boolean;
  magnitude?: number;
  onMove: (value: number) => void;
  sources: string[];
};

function SymbolMark({ second, x, y }: { second: boolean; x: number; y: number }) {
  return second
    ? <rect x="-4.5" y="-4.5" width="9" height="9" rx="1" transform={`translate(${x} ${y}) rotate(45)`} />
    : <circle cx={x} cy={y} r="5" />;
}

export default function ComparisonChart({ groups, zh, expanded, magnitude: selected, onMove, sources }: Props) {
  const { root, svg, width, bottom } = useFigure(expanded);
  const fits = groups.map(g => g.analysis);
  const values = fits.flatMap(f => [fitted(f, f.mr_min), fitted(f, f.mr_max), ...f.bins.map(b => b.median)]);
  const minima = fits.map(f => f.mr_min);
  const maxima = fits.map(f => f.mr_max);
  const frame = coordinates(width, bottom, Math.min(...minima), Math.max(...maxima), Math.min(...values), Math.max(...values));
  const { x, y, top } = frame;
  const bright = Math.max(...minima);
  const faint = Math.min(...maxima);
  const shared = faint > bright;
  // The ruler is limited to the intersection. Never extrapolate either fit.
  const cursor = selected !== undefined && bright <= selected && selected <= faint ? selected
    : bright <= -20 && -20 <= faint ? -20 : (bright + faint) / 2;
  const position = shared ? (faint - cursor) / (faint - bright) : 0;
  const at = (fraction: number) => onMove(Math.min(faint, Math.max(bright, faint - (faint - bright) * fraction)));
  const predicted = shared ? fits.map(f => format(10 ** fitted(f, cursor), 3)) : [];
  const magnitude = format(cursor, 5).replace("-", "−");
  const title = zh ? "两组星系的拟合线与分箱中位数" : "Fits and bin medians for two galaxy groups";
  const subtitle = zh ? "探索性分析 · 标记为分箱中位数" : "Exploratory · symbols show bin medians";
  const notes = groups.flatMap((g, i) => [
    `${g.label} · ${sources[i]} · N = ${g.n}`, `${redshiftRange(g)} · ${format(g.analysis.slope)} dex/mag`,
  ]);
  const legend = groups.map((group, i) => (
    <g key={i} transform={`translate(${i ? 145 : 0} 14)`}>
      <g stroke={i ? "#bb560c" : "#414bdd"} className={i ? "galaxy-series-b" : "galaxy-series-a"}>
        <path d="M1 0H38" strokeWidth="2.5" strokeDasharray={i ? "6 3" : undefined} />
        <g strokeWidth="2" fill="white"><SymbolMark second={i === 1} x={19} y={0} /></g>
      </g>
      <text x="46" y="4">{group.label}</text>
    </g>
  ));
  return (
    <figure className="galaxy-chart galaxy-comparison" ref={root} aria-label={title}>
      <div className="galaxy-chart__plot" data-ruler={shared} onPointerDown={e => {
        if (!shared || !e.isPrimary) return;
        const box = e.currentTarget.getBoundingClientRect();
        const px = (e.clientX - box.left) * width / box.width;
        const py = (e.clientY - box.top) * frame.height / box.height;
        if (py >= top && py <= bottom && px >= x(faint) && px <= x(bright)) at((px - x(faint)) / (x(bright) - x(faint)));
      }}>
        <PlotFrame ref={svg} frame={frame} title={title} subtitle={subtitle} legend={legend} zh={zh}>
          {fits.map((f, i) => (
            <g key={i} className={i ? "galaxy-series-b" : "galaxy-series-a"} stroke={i ? "#bb560c" : "#414bdd"} fill="none">
              <path d={`M${x(f.mr_max)} ${y(fitted(f, f.mr_max))} L${x(f.mr_min)} ${y(fitted(f, f.mr_min))}`}
                strokeWidth="2.7" strokeLinecap="round" strokeDasharray={i ? "8 6" : undefined} />
              {f.bins.map(b => (
                <g key={b.mr} strokeWidth="2" fill="white">
                  <title>{`${groups[i].label} · Mᵣ ${format(b.mr)} · log₁₀ SFR ${format(b.median)} · n = ${b.n}`}</title>
                  <SymbolMark second={i === 1} x={x(b.mr)} y={y(b.median)} />
                </g>
              ))}
            </g>
          ))}
          {shared && <g data-selection="" pointerEvents="none">
            <path d={`M${x(cursor)} ${top}V${bottom}`} stroke="#8190aa" strokeWidth="1.5" strokeDasharray="4 4" />
            {fits.map((f, i) => <circle key={i} className={i ? "galaxy-cursor-b" : "galaxy-cursor-a"}
              cx={x(cursor)} cy={y(fitted(f, cursor))} r="5.5" fill={i ? "#bb560c" : "#414bdd"} stroke="white" strokeWidth="2" />)}
          </g>}
        </PlotFrame>
      </div>
      {shared ? (
        <div className="galaxy-ruler">
          <label>
            <span>{zh ? "同一星等" : "At the same magnitude"} <strong>Mᵣ = {magnitude}</strong></span>
            <input type="range" min={0} max={1000} value={Math.round(position * 1000)}
              aria-label={zh ? "在共同星等范围内比较拟合 SFR" : "Compare fitted SFR within the shared magnitude range"}
              aria-valuetext={`Mᵣ = ${magnitude}, ${groups.map((g, i) => g.label + " " + predicted[i]).join(", ")} M☉/yr`}
              onChange={e => at(Number(e.target.value) / 1000)} />
          </label>
          <div>
            <span>{zh ? "拟合 SFR" : "Fitted SFR"} (M☉/yr)</span>
            {groups.map((g, i) => <span key={i}>{g.label} <strong>{predicted[i]}</strong></span>)}
          </div>
        </div>
      ) : <p className="galaxy-warning">{zh ? "两组没有共同的星等区间，不能直接在同一星等下比较。" : "No shared magnitude interval. A comparison at the same magnitude would require extrapolation."}</p>}
      <figcaption>
        <span>{zh ? "每条线只画到该组实际观测的星等边界。" : "Each fit stops at its observed magnitude limits."}</span>
        <button type="button" className="btn-secondary btn-small" onClick={() => downloadFigure(svg.current!, "Mr-SFR-comparison.svg", notes)}>
          <GalaxyIcon name="down" size={16} />{zh ? "下载 SVG" : "Download SVG"}
        </button>
      </figcaption>
    </figure>
  );
}
