import { useId } from "react";

/** Orbit mark: a body on a tilted orbit with one companion. */
export default function BrandMark({ size = 30 }: { size?: number }) {
  const gradient = useId();
  return (
    <svg className="brand-mark" width={size} height={size} viewBox="0 0 32 32" aria-hidden="true" focusable="false">
      <defs>
        <linearGradient id={gradient} x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#8d80ff" />
          <stop offset="0.55" stopColor="#3fd8c4" />
          <stop offset="1" stopColor="#ffbf4d" />
        </linearGradient>
      </defs>
      <rect className="brand-mark-tile" width="32" height="32" rx="9" />
      <g transform="rotate(-24 16 16)">
        <ellipse cx="16" cy="16" rx="11.2" ry="4.6" fill="none" stroke={`url(#${gradient})`} strokeWidth="1.6" />
      </g>
      <circle cx="16" cy="16" r="3.9" fill={`url(#${gradient})`} />
      <g className="brand-mark-orbit">
        <circle cx="25.6" cy="11.4" r="1.7" className="brand-mark-moon" />
      </g>
    </svg>
  );
}
