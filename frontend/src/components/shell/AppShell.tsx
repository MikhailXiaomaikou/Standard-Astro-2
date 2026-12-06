import { useEffect, useRef, useState, useSyncExternalStore, type ReactNode } from "react";
import { NavLink, useLocation } from "react-router-dom";
import { useI18n } from "../../i18n";
import api from "../../api/client";
import SideNav from "./SideNav";
import TopBar from "./TopBar";
import { TOGGLE_THEME_EVENT } from "./events";
import { useTheme } from "./useTheme";

const COLLAPSED_KEY = "astro_nav_collapsed";
const MOBILE_QUERY = "(max-width: 899px)";

function useMediaQuery(query: string): boolean {
  return useSyncExternalStore(
    (notify) => {
      const media = window.matchMedia?.(query);
      media?.addEventListener?.("change", notify);
      return () => media?.removeEventListener?.("change", notify);
    },
    () => window.matchMedia?.(query).matches ?? false,
    () => false,
  );
}

function readCollapsed(): boolean {
  try {
    return localStorage.getItem(COLLAPSED_KEY) === "1";
  } catch {
    return false;
  }
}

/**
 * First-visit wake-up notice plus mid-session reconnect notice. The client's
 * axios interceptor dispatches `astro:backend-waking` while it retries a
 * 502/503/504 transparently.
 */
function BackendBanner() {
  const { t } = useI18n();
  const [messageKey, setMessageKey] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    const timers: number[] = [];
    const later = (fn: () => void, ms: number) => timers.push(window.setTimeout(fn, ms));

    if (!sessionStorage.getItem("astro_backend_checked")) {
      later(() => {
        if (!cancelled) setMessageKey("shell.backend_connecting");
      }, 8000);
      api.get("/health", { timeout: 30000 })
        .then(() => {
          if (cancelled) return;
          timers.forEach((id) => window.clearTimeout(id));
          setMessageKey(null);
          sessionStorage.setItem("astro_backend_checked", "1");
        })
        .catch(() => {
          if (cancelled) return;
          setMessageKey("shell.backend_connecting");
          later(() => {
            setMessageKey(null);
            sessionStorage.setItem("astro_backend_checked", "1");
          }, 5000);
        });
    }

    const onWaking = () => {
      setMessageKey("shell.backend_reconnecting");
      // Covers the interceptor's 5 s wait plus a typical cold start.
      later(() => setMessageKey(null), 12000);
    };
    window.addEventListener("astro:backend-waking", onWaking);
    return () => {
      cancelled = true;
      timers.forEach((id) => window.clearTimeout(id));
      window.removeEventListener("astro:backend-waking", onWaking);
    };
  }, []);

  if (!messageKey) return null;
  return (
    <div className="backend-banner" role="status">
      <span className="backend-banner-pulse" aria-hidden="true" />
      {t(messageKey)}
    </div>
  );
}

/** Suspense fallback for lazily loaded routes. */
export function RouteLoading() {
  const { t } = useI18n();
  return (
    <div className="route-loading" role="status" aria-label={t("shell.loading")}>
      <span />
    </div>
  );
}

function ShellFooter() {
  const { t } = useI18n();
  return (
    <footer className="shell-footer">
      <div className="shell-footer-brand">
        <strong>Standard Astro 2.1</strong>
        <span>{t("shell.footer.tagline")}</span>
      </div>
      <nav className="shell-footer-links" aria-label={t("shell.aria.footer_nav")}>
        <NavLink to="/help">{t("footer.link.docs")}</NavLink>
        <NavLink to="/privacy">{t("shell.footer.privacy")}</NavLink>
        <NavLink to="/team">{t("nav.team")}</NavLink>
        <a href="https://github.com/MikhailXiaomaikou/Standard-Astro-2" target="_blank" rel="noreferrer">
          {t("shell.footer.source")}
        </a>
      </nav>
      <span className="shell-footer-copy">© 2026 Standard Astro</span>
    </footer>
  );
}

export default function AppShell({ children }: { children: ReactNode }) {
  const { t } = useI18n();
  const { theme, toggle } = useTheme();
  const location = useLocation();
  const isMobile = useMediaQuery(MOBILE_QUERY);
  const [collapsed, setCollapsed] = useState(readCollapsed);
  const [drawerRequested, setDrawerRequested] = useState(false);
  const [drawerPath, setDrawerPath] = useState(location.pathname);
  const menuButtonRef = useRef<HTMLButtonElement>(null);
  const railRef = useRef<HTMLElement>(null);
  const fullBleed = location.pathname === "/chat";
  // The drawer only exists on narrow viewports; widening the window (e.g. a
  // tablet rotating to landscape) dismisses it instead of leaving a scrim.
  const drawerOpen = isMobile && drawerRequested;

  // Close the mobile drawer whenever the route changes.
  if (drawerPath !== location.pathname) {
    setDrawerPath(location.pathname);
    setDrawerRequested(false);
  }
  if (!isMobile && drawerRequested) setDrawerRequested(false);

  // Move focus into the opened drawer and back to the menu button on close.
  const wasOpen = useRef(false);
  useEffect(() => {
    if (drawerOpen) {
      railRef.current?.querySelector<HTMLElement>(".shell-rail-close")?.focus();
    } else if (wasOpen.current) {
      const active = document.activeElement;
      if (!active || active === document.body || railRef.current?.contains(active)) {
        menuButtonRef.current?.focus();
      }
    }
    wasOpen.current = drawerOpen;
  }, [drawerOpen]);

  useEffect(() => {
    if (!drawerOpen) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setDrawerRequested(false);
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [drawerOpen]);

  useEffect(() => {
    const onToggle = () => toggle();
    window.addEventListener(TOGGLE_THEME_EVENT, onToggle);
    return () => window.removeEventListener(TOGGLE_THEME_EVENT, onToggle);
  }, [toggle]);

  const toggleCollapsed = () => {
    setCollapsed((value) => {
      const next = !value;
      try {
        localStorage.setItem(COLLAPSED_KEY, next ? "1" : "0");
      } catch {
        /* storage unavailable */
      }
      return next;
    });
  };

  const railCollapsed = collapsed && !isMobile;
  const classes = [
    "shell",
    railCollapsed ? "is-collapsed" : "",
    drawerOpen ? "is-drawer-open" : "",
    fullBleed ? "is-full-bleed" : "",
  ].filter(Boolean).join(" ");

  return (
    <div className={classes}>
      <a href="#main-content" className="skip-to-content">{t("shell.skip")}</a>
      <div className="shell-sky" aria-hidden="true" />
      <SideNav
        railRef={railRef}
        collapsed={railCollapsed}
        hidden={isMobile && !drawerOpen}
        onToggleCollapsed={toggleCollapsed}
        onNavigate={() => setDrawerRequested(false)}
      />
      {drawerOpen && (
        <button type="button" className="shell-scrim" tabIndex={-1} aria-label={t("shell.close_menu")} onClick={() => setDrawerRequested(false)} />
      )}
      <div className="shell-main">
        <BackendBanner />
        <TopBar
          theme={theme}
          onToggleTheme={toggle}
          onOpenMenu={() => setDrawerRequested(true)}
          menuOpen={drawerOpen}
          menuButtonRef={menuButtonRef}
        />
        <main id="main-content" className="main-content">
          {children}
        </main>
        {!fullBleed && <ShellFooter />}
      </div>
    </div>
  );
}
