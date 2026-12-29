/** Line icons used in the galaxy workbench and its statistical readouts. */
const shapes = {
  copy: <><rect x="8" y="8" width="12" height="13" rx="2" /><path d="M15 5V4a1 1 0 0 0-1-1H5a2 2 0 0 0-2 2v10a1 1 0 0 0 1 1h1" /></>,
  expand: <path d="M4 9V4h5m6 0h5v5m0 6v5h-5M9 20H4v-5" />,
  residual: <path d="M2 12h20M6 12V6m6 6v6m6-6V4M4 6h4m2 12h4m2-14h4" />,
  compare: <path d="M3 4v16h18M6 14 20 4M6 17l3-1m2.5-.8 3-1m2.5-.8 3-1" />,
  restore: <path d="M3.5 11a8.5 8.5 0 1 1 2.4 7M3.5 5v6h6" />,
  play: <path d="M6 4.8a1 1 0 0 1 1.5-.86L20 11.15a1 1 0 0 1 0 1.7L7.5 20.06A1 1 0 0 1 6 19.2Z" fill="currentColor" stroke="none" />,
  tick: <path d="m5 12 4.5 4.5L19 7" strokeWidth="2.6" />,
  folder: <path d="M3 18V6a2 2 0 0 1 2-2h5l2 3h7a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2ZM3 10h18" />,
  trash: <path d="M3 6h18M9 6V3h6v3M5.5 6l.9 13a2 2 0 0 0 2 2h7.2a2 2 0 0 0 2-2l.9-13m-8.5 4v7m4-7v7" />,
  sliders: <><path d="M3 7h3m5 0h10M3 17h10m5 0h3" /><circle cx="8.5" cy="7" r="2.5" /><circle cx="15.5" cy="17" r="2.5" /></>,
  history: <path d="M3 4v5h5m-5 0a9 9 0 1 1 0 6m9-8v5l3 2" />,
  chevron: <path d="m6 9 6 6 6-6" />,
  down: <path d="M12 3v12m-5-5 5 5 5-5M4 15v4a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-4" />,
  check: <><circle cx="12" cy="12" r="9" /><path d="m8 12 3 3 5-6" /></>,
  galaxies: <><ellipse cx="12" cy="12" rx="10.7" ry="5" transform="rotate(-32 12 12)" /><circle cx="12" cy="12" r="2.3" /><path d="M6 2v4M4 4h4m9 13v4m-2-2h4" /></>,
  slope: <path d="M3 3v18h18M7 7l12 10M7 13h.1M14 6h.1M12 16h.1M19 11h.1" />,
  rho: <><path d="m6.5 15.5 9-9m-2 10-6-6" /><circle cx="5" cy="17" r="2.5" /><circle cx="17" cy="5" r="2.5" /><circle cx="6" cy="9" r="2" /><circle cx="15" cy="18" r="2" /></>,
  fit: <><circle cx="12" cy="12" r="9" /><circle cx="12" cy="12" r="5" /><circle cx="12" cy="12" r="1.2" /></>,
  plot: <path d="M3 3v18h18M7 16 20 5m-13 5h.1M13 5h.1M14 16h.1m6-5h.1" />,
};

export default function GalaxyIcon({ name, size = 18 }: { name: keyof typeof shapes; size?: number }) {
  return <svg className="galaxy-icon" aria-hidden="true" width={size} height={size} viewBox="0 0 24 24"
    fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
    {shapes[name]}
  </svg>;
}
