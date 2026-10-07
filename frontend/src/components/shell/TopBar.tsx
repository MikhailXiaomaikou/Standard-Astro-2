import { useEffect, useRef, useState, type MouseEvent as ReactMouseEvent, type ReactNode } from "react";
import { NavLink, useLocation } from "react-router-dom";
import { useAuth } from "../../context/AuthContext";
import { ALL_LANGS, LANG_NAMES, useI18n, type Lang } from "../../i18n";
import { NAV_ROUTES } from "../../routes";
import HelpDrawer from "../HelpDrawer";
import { Icon } from "./Icon";
import { OPEN_COMMAND_PALETTE_EVENT } from "./events";
import type { Theme } from "./useTheme";

const LANG_SHORT: Record<Lang, string> = { en: "EN", zh: "中文", fr: "FR", es: "ES" };

function usePageTitleKey(): string | null {
  const { pathname } = useLocation();
  const match = [...NAV_ROUTES]
    .sort((a, b) => b.path.length - a.path.length)
    .find((route) => (route.path === "/" ? pathname === "/" : pathname === route.path || pathname.startsWith(`${route.path}/`)));
  return match ? match.labelKey : null;
}

/** Small anchored popover that closes on outside click and Escape. */
function Popover({
  label,
  trigger,
  className,
  children,
}: {
  label: string;
  trigger: ReactNode;
  className?: string;
  children: (close: () => void) => ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const onPointer = (event: MouseEvent) => {
      if (!root.current?.contains(event.target as Node)) setOpen(false);
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", onPointer);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onPointer);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);
  return (
    <div className={`shell-popover-root${className ? ` ${className}` : ""}`} ref={root}>
      <button
        type="button"
        className="shell-icon-btn shell-popover-trigger"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label={label}
        title={label}
        onClick={() => setOpen((value) => !value)}
      >
        {trigger}
      </button>
      {open && (
        <div className="shell-popover" role="menu">
          {children(() => setOpen(false))}
        </div>
      )}
    </div>
  );
}

export default function TopBar({
  theme,
  onToggleTheme,
  onOpenMenu,
}: {
  theme: Theme;
  onToggleTheme: (origin?: { x: number; y: number }) => void;
  onOpenMenu: () => void;
}) {
  const { t, lang, setLang } = useI18n();
  const { user, logout } = useAuth();
  const titleKey = usePageTitleKey();
  const isMac = typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent);
  const themeLabel = theme === "dark" ? t("shell.theme_light") : t("shell.theme_dark");
  const displayName = user ? user.display_name || user.username || user.email.split("@")[0] : "";

  const toggleTheme = (event: ReactMouseEvent<HTMLButtonElement>) => {
    const rect = event.currentTarget.getBoundingClientRect();
    onToggleTheme({ x: rect.left + rect.width / 2, y: rect.top + rect.height / 2 });
  };

  return (
    <header className="shell-topbar">
      <button type="button" className="shell-icon-btn shell-menu-btn" onClick={onOpenMenu} aria-label={t("shell.open_menu")}>
        <Icon name="menu" />
      </button>

      <div className="shell-crumbs" aria-live="polite">
        <span className="shell-crumb-root">Standard Astro</span>
        {titleKey && (
          <>
            <span className="shell-crumb-sep" aria-hidden="true">/</span>
            <span className="shell-crumb-current">{t(titleKey)}</span>
          </>
        )}
      </div>

      <button
        type="button"
        className="shell-search"
        onClick={() => window.dispatchEvent(new Event(OPEN_COMMAND_PALETTE_EVENT))}
        aria-label={t("shell.search")}
      >
        <Icon name="search" size={16} />
        <span className="shell-search-text">{t("shell.search")}</span>
        <kbd className="shell-kbd">{isMac ? "⌘" : "Ctrl"} K</kbd>
      </button>

      <div className="shell-actions">
        <Popover label={t("shell.language")} trigger={<><Icon name="globe" /><span className="shell-lang-code">{LANG_SHORT[lang]}</span></>} className="shell-lang">
          {(close) => ALL_LANGS.map((code) => (
            <button
              key={code}
              type="button"
              role="menuitemradio"
              aria-checked={code === lang}
              className={`shell-menu-item${code === lang ? " is-active" : ""}`}
              onClick={() => {
                setLang(code);
                close();
              }}
            >
              <span>{LANG_NAMES[code]}</span>
              <span className="shell-menu-meta">{LANG_SHORT[code]}</span>
            </button>
          ))}
        </Popover>

        <button type="button" className="shell-icon-btn shell-theme-btn" onClick={toggleTheme} aria-label={themeLabel} title={themeLabel}>
          <Icon name={theme === "dark" ? "sun" : "moon"} />
        </button>

        <HelpDrawer />

        {user ? (
          <Popover
            label={t("shell.user_menu")}
            className="shell-user"
            trigger={
              user.avatar_url ? (
                <img src={user.avatar_url} alt="" className="shell-avatar" referrerPolicy="no-referrer" />
              ) : (
                <span className="shell-avatar shell-avatar-initial">{displayName.charAt(0).toUpperCase() || "?"}</span>
              )
            }
          >
            {(close) => (
              <>
                <div className="shell-menu-identity">
                  <span className="shell-menu-meta">{t("shell.signed_in_as")}</span>
                  <strong title={user.username || user.email}>{displayName}</strong>
                  {user.email && <span className="shell-menu-meta">{user.email}</span>}
                </div>
                <NavLink to="/account" className="shell-menu-item" role="menuitem" onClick={close}>
                  <Icon name="account" size={16} />
                  <span>{t("nav.account")}</span>
                </NavLink>
                <button
                  type="button"
                  role="menuitem"
                  className="shell-menu-item"
                  onClick={() => {
                    close();
                    logout();
                  }}
                >
                  <Icon name="logout" size={16} />
                  <span>{t("nav.sign_out")}</span>
                </button>
              </>
            )}
          </Popover>
        ) : (
          <NavLink to="/auth" className="shell-signin">{t("nav.sign_in")}</NavLink>
        )}
      </div>
    </header>
  );
}
