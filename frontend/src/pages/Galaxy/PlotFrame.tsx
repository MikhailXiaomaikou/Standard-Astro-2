import type { ReactNode, Ref } from "react";
import type { coordinates } from "./plot";

type Props = {
  ref: Ref<SVGSVGElement>;
  frame: ReturnType<typeof coordinates>;
  title: string;
  subtitle: string;
  legend: ReactNode;
  yLabel?: string;
  zh: boolean;
  children: ReactNode;
};

export default function PlotFrame({ ref, frame, title, subtitle, legend, yLabel, zh, children }: Props) {
  const { width, height, compact, left, right, top, bottom, x, y, xAxis, yAxis } = frame;
  return (
    <svg ref={ref} viewBox={`0 0 ${width} ${height}`} width={width} height={height}
      role="img" aria-label={title} fontFamily="system-ui, sans-serif" fontSize="12" fill="#536079">
      <title>{title}</title>
      <rect width={width} height={height} fill="#fff" className="galaxy-chart__paper" />
      <g className="galaxy-chart__key" fill="#33415c" fontWeight="500" fontSize={compact ? 12 : 12.5}>{legend}</g>
      <text x={compact ? width / 2 : width - 2} y={compact ? height - 10 : 18}
        textAnchor={compact ? "middle" : "end"} fontSize="11.5">{subtitle}</text>
      <g stroke="#dce3f0" strokeDasharray="3 5" strokeLinecap="round" className="galaxy-chart__grid">
        {xAxis.ticks.map(t => <line key={t.value} x1={x(t.value)} y1={top} x2={x(t.value)} y2={bottom} />)}
        {yAxis.ticks.map(t => <line key={t.value} x1={left} y1={y(t.value)} x2={right} y2={y(t.value)} />)}
      </g>
      {xAxis.ticks.map(t => <text key={t.value} x={Math.min(x(t.value), width - t.label.length * 4)}
        y={bottom + 19} textAnchor="middle">{t.label}</text>)}
      {yAxis.ticks.map(t => <text key={t.value} x={left - 8} y={y(t.value) + 4} textAnchor="end">{t.label}</text>)}
      <path d={`M${left} ${top}V${bottom}H${right}`} stroke="#bbc8de" fill="none" className="galaxy-chart__axis" />
      <g className="galaxy-chart__key" fill="#33415c" textAnchor="middle" fontSize={compact ? 12 : 13} fontWeight="500">
        <text x={(left + right) / 2} y={bottom + 43}>{zh ? "r 波段绝对星等 Mᵣ（mag）  → 更亮" : "Absolute Mᵣ (mag)  → brighter"}</text>
        <text transform={`translate(14 ${(top + bottom) / 2}) rotate(-90)`}>{yLabel ?? "log₁₀ [SFR / (M⊙ yr⁻¹)]"}</text>
      </g>
      {children}
    </svg>
  );
}
