import { useEffect, useRef, useState } from "react";
import type { GalaxyFit } from "../../api/galaxy";

function axis(min: number, max: number, target: number) {
  const pad = Math.max((max - min) * 0.055, 0.0001);
  const lo = min - pad;
  const hi = max + pad;
  const rough = (hi - lo) / target;
  const power = 10 ** Math.floor(Math.log10(rough));
  const step = ([1, 2, 5].find(k => k * power >= rough) ?? 10) * power;
  const ticks = [];
  for (let i = Math.ceil(lo / step); i <= Math.floor(hi / step); i++) {
    const value = i * step;
    ticks.push({ value, label: value.toFixed(Math.max(0, -Math.floor(Math.log10(step)))).replace("-", "−") });
  }
  return { ticks, fraction: (v: number) => (v - lo) / (hi - lo) };
}

export function fitted(fit: GalaxyFit, mr: number) {
  return fit.intercept + fit.slope * (mr + 20);
}

export function coordinates(width: number, bottom: number, minMr: number, maxMr: number, low: number, high: number) {
  const compact = width < 600;
  const top = 39;
  const right = width - (compact ? 15 : 22);
  const yAxis = axis(low, high, 8);
  const left = Math.max(58, 33 + Math.max(...yAxis.ticks.map(t => t.label.length)) * 7);
  const xAxis = axis(minMr, maxMr, Math.max(3, Math.floor((right - left) / 66)));
  // More negative magnitudes belong on the bright, right-hand side.
  const x = (m: number) => right - xAxis.fraction(m) * (right - left);
  const y = (s: number) => bottom - yAxis.fraction(s) * (bottom - top);
  const height = bottom + (compact ? 77 : 53);
  return { left, right, top, bottom, width, height, x, y, xAxis, yAxis, compact };
}

export function useFigure(expanded: boolean) {
  const root = useRef<HTMLElement>(null);
  const svg = useRef<SVGSVGElement>(null);
  const [width, setWidth] = useState(640);
  const [viewportHeight, setViewportHeight] = useState(window.innerHeight);
  useEffect(() => {
    const resize = () => setViewportHeight(window.innerHeight);
    window.addEventListener("resize", resize);
    const observer = new ResizeObserver(([entry]) => {
      if (entry.contentRect.width) setWidth(Math.max(310, Math.round(entry.contentRect.width)));
    });
    observer.observe(root.current!);
    return () => {
      observer.disconnect();
      window.removeEventListener("resize", resize);
    };
  }, []);
  // Leave room for axis labels on short laptop screens. Keep a useful
  // vertical scale even on narrow phones, especially in the expanded plot.
  const bottom = expanded
    ? Math.min(550, Math.max(270, viewportHeight * 0.55))
    : Math.max(216, Math.min(350, viewportHeight * 0.31, Math.max(220, width * 0.43)));
  return { root, svg, width, bottom: Math.round(bottom) };
}

// The SVG's presentation attributes give a standalone, light-theme figure.
// Keep the context in the file but never include a transient cursor or tooltip.
export function downloadFigure(chart: SVGSVGElement, filename: string, notes: string[]) {
  const copy = chart.cloneNode(true) as SVGSVGElement;
  copy.querySelectorAll("[data-selection]").forEach(node => node.remove());
  const width = Number(copy.getAttribute("width"));
  const oldHeight = Number(copy.getAttribute("height"));
  const height = oldHeight + 18 * notes.length;
  copy.setAttribute("height", String(height));
  copy.setAttribute("viewBox", `0 0 ${width} ${height}`);
  copy.querySelector(".galaxy-chart__paper")?.setAttribute("height", String(height));
  notes.forEach((note, index) => {
    const text = document.createElementNS("http://www.w3.org/2000/svg", "text");
    text.setAttribute("x", String(width / 2));
    text.setAttribute("y", String(oldHeight + 10 + 18 * index));
    text.setAttribute("text-anchor", "middle");
    text.setAttribute("font-size", "11");
    text.textContent = note;
    copy.appendChild(text);
  });
  const link = document.createElement("a");
  const svg = new XMLSerializer().serializeToString(copy);
  link.href = URL.createObjectURL(new Blob([svg], { type: "image/svg+xml;charset=utf-8" }));
  link.download = filename;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}
