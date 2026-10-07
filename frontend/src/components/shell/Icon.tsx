import type { ReactNode } from "react";

// Stroke icons on a 24px grid, drawn for this app (no icon dependency).
const PATHS = {
  home: <><path d="M3.5 10.5 12 3.8l8.5 6.7" /><path d="M5.5 9v11h13V9" /><path d="M10 20v-6h4v6" /></>,
  tasks: <><rect x="4" y="3.5" width="16" height="17" rx="3" /><path d="m8 9 1.6 1.6L12.5 7.7" /><path d="M14.5 9.5H17" /><path d="m8 15 1.6 1.6 2.9-2.9" /><path d="M14.5 15.5H17" /></>,
  chat: <><path d="M20 12.2c0 4-3.6 7.3-8 7.3-1.2 0-2.3-.2-3.3-.6L4 20l1.2-3.8C4.4 15 4 13.6 4 12.2 4 8.2 7.6 5 12 5s8 3.2 8 7.2Z" /><path d="M8.5 12.2h.01M12 12.2h.01M15.5 12.2h.01" strokeWidth="2.4" /></>,
  audit: <><path d="M12 3.2 19 6v5.4c0 4.4-3 8-7 9.4-4-1.4-7-5-7-9.4V6l7-2.8Z" /><path d="m8.8 12 2.2 2.2 4.3-4.4" /></>,
  research: <><path d="M9.5 3.5h5" /><path d="M10.5 3.5v5.2L5.2 18a1.7 1.7 0 0 0 1.5 2.5h10.6a1.7 1.7 0 0 0 1.5-2.5l-5.3-9.3V3.5" /><path d="M7.6 14h8.8" /></>,
  foundry: <><path d="m12 3.5 8.5 4.3L12 12 3.5 7.8 12 3.5Z" /><path d="m3.5 12.2 8.5 4.3 8.5-4.3" /><path d="m3.5 16.4 8.5 4.1 8.5-4.1" /></>,
  bot: <><rect x="4.5" y="8" width="15" height="11" rx="3.5" /><path d="M12 8V4.5" /><circle cx="12" cy="3.8" r=".9" /><path d="M9.2 13h.01M14.8 13h.01" strokeWidth="2.6" /><path d="M2.5 12.5v2.5M21.5 12.5v2.5" /></>,
  papers: <><path d="M14 3.5H7.2A1.7 1.7 0 0 0 5.5 5.2v13.6a1.7 1.7 0 0 0 1.7 1.7h9.6a1.7 1.7 0 0 0 1.7-1.7V8L14 3.5Z" /><path d="M14 3.5V8h4.5" /><path d="M9 12.5h6M9 16h4" /></>,
  observations: <><path d="m4.2 14.5 9.6-6.8 2.3 3.3-9.6 6.8z" /><path d="m13.8 7.7 2.6-1.8 2.3 3.3-2.6 1.8" /><path d="M8.6 17.4 7 20.5M10.2 16.2l2.6 4.3" /><circle cx="19.6" cy="4.4" r=".9" /></>,
  team: <><circle cx="9" cy="8.5" r="3.2" /><path d="M3.5 19.5c.6-3.2 2.8-5 5.5-5s4.9 1.8 5.5 5" /><path d="M15.5 5.6a3 3 0 0 1 0 5.8" /><path d="M17.6 14.8c1.6.7 2.6 2.3 2.9 4.7" /></>,
  account: <><circle cx="12" cy="12" r="8.5" /><circle cx="12" cy="10" r="3" /><path d="M6.6 18.4c1.2-2 3.1-3.1 5.4-3.1s4.2 1.1 5.4 3.1" /></>,
  help: <><circle cx="12" cy="12" r="8.5" /><path d="M9.7 9.4a2.4 2.4 0 0 1 4.6.9c0 1.6-2.3 2-2.3 3.4" /><path d="M12 16.8h.01" strokeWidth="2.4" /></>,
  search: <><circle cx="11" cy="11" r="6.5" /><path d="m20 20-4.3-4.3" /></>,
  sun: <><circle cx="12" cy="12" r="4" /><path d="M12 2.8v2M12 19.2v2M2.8 12h2M19.2 12h2M5.5 5.5l1.4 1.4M17.1 17.1l1.4 1.4M5.5 18.5l1.4-1.4M17.1 6.9l1.4-1.4" /></>,
  moon: <path d="M19.5 14.6A7.8 7.8 0 0 1 9.4 4.5a7.8 7.8 0 1 0 10.1 10.1Z" />,
  menu: <path d="M4 7h16M4 12h16M4 17h10" />,
  close: <path d="M6 6l12 12M18 6 6 18" />,
  collapse: <><rect x="3.5" y="4.5" width="17" height="15" rx="3" /><path d="M9.5 4.5v15" /><path d="m15.5 10-2 2 2 2" /></>,
  expand: <><rect x="3.5" y="4.5" width="17" height="15" rx="3" /><path d="M9.5 4.5v15" /><path d="m13.5 10 2 2-2 2" /></>,
  globe: <><circle cx="12" cy="12" r="8.5" /><path d="M3.5 12h17" /><path d="M12 3.5c2.3 2.4 3.4 5.2 3.4 8.5s-1.1 6.1-3.4 8.5c-2.3-2.4-3.4-5.2-3.4-8.5S9.7 5.9 12 3.5Z" /></>,
  logout: <><path d="M14.5 4.5h3.3a1.7 1.7 0 0 1 1.7 1.7v11.6a1.7 1.7 0 0 1-1.7 1.7h-3.3" /><path d="M10 16.5 5.5 12 10 7.5" /><path d="M5.5 12h10" /></>,
  plus: <path d="M12 5v14M5 12h14" />,
  arrowRight: <><path d="M5 12h14" /><path d="m13 6 6 6-6 6" /></>,
  external: <><path d="M14 4.5h5.5V10" /><path d="M19.5 4.5 11 13" /><path d="M17.5 14v4.3a1.2 1.2 0 0 1-1.2 1.2H5.7a1.2 1.2 0 0 1-1.2-1.2V7.7a1.2 1.2 0 0 1 1.2-1.2H10" /></>,
  sparkle: <><path d="M12 3.5c.7 4.2 2.3 5.8 6.5 6.5-4.2.7-5.8 2.3-6.5 6.5-.7-4.2-2.3-5.8-6.5-6.5 4.2-.7 5.8-2.3 6.5-6.5Z" /><path d="M18.5 15.5c.3 1.6.9 2.2 2.5 2.5-1.6.3-2.2.9-2.5 2.5-.3-1.6-.9-2.2-2.5-2.5 1.6-.3 2.2-.9 2.5-2.5Z" /></>,
  database: <><ellipse cx="12" cy="6" rx="7" ry="2.7" /><path d="M5 6v6c0 1.5 3.1 2.7 7 2.7s7-1.2 7-2.7V6" /><path d="M5 12v6c0 1.5 3.1 2.7 7 2.7s7-1.2 7-2.7v-6" /></>,
  quote: <><path d="M9.5 7.5H6.2a1.2 1.2 0 0 0-1.2 1.2v3.1a1.2 1.2 0 0 0 1.2 1.2h2.3V15c0 1.2-.8 2-2.2 2.3" /><path d="M18.5 7.5h-3.3a1.2 1.2 0 0 0-1.2 1.2v3.1a1.2 1.2 0 0 0 1.2 1.2h2.3V15c0 1.2-.8 2-2.2 2.3" /></>,
  cpu: <><rect x="6.5" y="6.5" width="11" height="11" rx="2" /><rect x="9.8" y="9.8" width="4.4" height="4.4" rx=".6" /><path d="M9.5 3.5v3M14.5 3.5v3M9.5 17.5v3M14.5 17.5v3M3.5 9.5h3M3.5 14.5h3M17.5 9.5h3M17.5 14.5h3" /></>,
  chart: <><path d="M4 4.5v15h16" /><path d="m7.5 14.5 3.5-4 3 2.5 4.5-6" /></>,
  link: <><path d="M10 14a4 4 0 0 0 5.7 0l2.8-2.8a4 4 0 0 0-5.7-5.7l-1 1" /><path d="M14 10a4 4 0 0 0-5.7 0l-2.8 2.8a4 4 0 0 0 5.7 5.7l1-1" /></>,
  paperclip: <path d="m19 11.5-7.4 7.4a4.6 4.6 0 0 1-6.5-6.5l7.8-7.8a3.1 3.1 0 0 1 4.4 4.4l-7.7 7.7a1.5 1.5 0 0 1-2.2-2.2l7-7" />,
  arrowUp: <><path d="M12 19V5" /><path d="m6 11 6-6 6 6" /></>,
  stop: <rect x="7" y="7" width="10" height="10" rx="2" fill="currentColor" stroke="none" />,
  command: <path d="M9 6.5A2.5 2.5 0 1 0 6.5 9H9V6.5Zm0 0v11m0-11h6m-6 11A2.5 2.5 0 1 1 6.5 15H9v2.5Zm0 0h6m0-11A2.5 2.5 0 1 1 17.5 9H15V6.5Zm0 0v11m0 0a2.5 2.5 0 1 0 2.5-2.5H15v2.5Z" />,
} satisfies Record<string, ReactNode>;

export type IconName = keyof typeof PATHS;

export function Icon({ name, size = 18, className }: { name: IconName; size?: number; className?: string }) {
  return (
    <svg
      className={className ? `ui-icon ${className}` : "ui-icon"}
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.7}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
    >
      {PATHS[name]}
    </svg>
  );
}
