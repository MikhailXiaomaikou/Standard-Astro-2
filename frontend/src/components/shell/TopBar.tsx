import {
  useCallback,
  useEffect,
  useId,
  useRef,
  useState,
  type KeyboardEvent as ReactKeyboardEvent,
  type MouseEvent as ReactMouseEvent,
  type ReactNode,
  type RefObject,
} from "react";
import { NavLink, useLocation } from "react-router-dom";
import { useAuth } from "../../context/AuthContext";
import { ALL_LANGS, LANG_NAMES, useI18n, type Lang } from "../../i18n";
import { NAV_ROUTES } from "../../routes";
import HelpDrawer from "../HelpDrawer";
import { Icon } from "./Icon";
import { OPEN_COMMAND_PALETTE_EVENT, SHELL_RAIL_ID } from "./events";
import type { Theme } from "./useTheme";

const LANG_SHORT: Record<Lang, string> = { en: "EN", zh: "中文", fr: "FR", es: "ES" };

function usePageTitleKey(): string | null {
  const { pathname } = useLocation();
  const match = [...NAV_ROUTES]
    .sort((a, b) => b.path.length - a.path.length)
    .find((route) => (route.path === "/" ? pathname === "/" : pathname === route.path || pathname.startsWith(`${route.path}/`)));
  return match ? match.labelKey : null;
}

/**
 * Anchored menu button (WAI-ARIA menu button pattern): focus moves into the
 * menu on open, arrow/Home/End move between items, Escape closes and returns
 * focus to the trigger, Tab or an outside click closes.
 */
function Popover({
  label,
  trigger,
  className,
  header,
  children,
}: {
  label: string;
  trigger: ReactNode;
  className?: string;
  /** Non-interactive content shown above the menu items. */
  header?: ReactNode;
  /** Menu items. Activating one closes the menu; an item marked
      data-refocus="false" (e.g. one that navigates) leaves focus alone. */
  children: ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const menuRef = useRef<HTMLDivElement>(null);
  const menuId = useId();

  const close = useCallback((refocus = true) => {
    setOpen(false);
    if (refocus) triggerRef.current?.focus();
  }, []);

  useEffect(() => {
    if (!open) return;
    const items = Array.from(menuRef.current?.querySelectorAll<HTMLElement>('[role^="menuitem"]') ?? []);
    (items.find((item) => item.getAttribute("aria-checked") === "true") ?? items[0])?.focus();
    const onPointer = (event: MouseEvent) => {
      if (!root.current?.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", onPointer);
    return () => document.removeEventListener("mousedown", onPointer);
  }, [open]);

  const onMenuKeyDown = (event: ReactKeyboardEvent<HTMLDivElement>) => {
    const items = Array.from(menuRef.current?.querySelectorAll<HTMLElement>('[role^="menuitem"]') ?? []);
    const index = items.indexOf(document.activeElement as HTMLElement);
    const focusAt = (next: number) => {
      event.preventDefault();
      items[(next + items.length) % items.length]?.focus();
    };
    if (event.key === "ArrowDown") focusAt(index + 1);
    else if (event.key === "ArrowUp") focusAt(index - 1);
    else if (event.key === "Home") focusAt(0);
    else if (event.key === "End") focusAt(items.length - 1);
    else if (event.key === "Escape") {
      event.preventDefault();
      close();
    } else if (event.key === "Tab") setOpen(false);
  };

  return (
    <div className={`shell-popover-root${className ? ` ${className}` : ""}`} ref={root}>
      <button
        ref={triggerRef}
        type="button"
        className="shell-icon-btn shell-popover-trigger"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={open ? menuId : undefined}
        aria-label={label}
        title={label}
        onClick={() => setOpen((value) => !value)}
        onKeyDown={(event) => {
          if (!open && (event.key === "ArrowDown" || event.key === "ArrowUp")) {
            event.preventDefault();
            setOpen(true);
          }
        }}
      >
        {trigger}
      </button>
      {open && (
        <div className="shell-popover">
          {header}
          <div
            ref={menuRef}
            id={menuId}
            role="menu"
            aria-label={label}
            onKeyDown={onMenuKeyDown}
            onClick={(event) => {
              const item = (event.target as HTMLElement).closest('[role^="menuitem"]');
              if (item) close(item.getAttribute("data-refocus") !== "false");
            }}
          >
            {children}
          </div>
        </div>
      )}
    </div>
  );
}

export default function TopBar({
  theme,
  onToggleTheme,
  onOpenMenu,
  menuOpen,
  menuButtonRef,
}: {
  theme: Theme;
  onToggleTheme: (origin?: { x: number; y: number }) => void;
  onOpenMenu: () => void;
  menuOpen: boolean;
  menuButtonRef: RefObject<HTMLButtonElement | null>;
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
      <button
        ref={menuButtonRef}
        type="button"
        className="shell-icon-btn shell-menu-btn"
        onClick={onOpenMenu}
        aria-label={t("shell.open_menu")}
        aria-expanded={menuOpen}
        aria-controls={SHELL_RAIL_ID}
      >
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
          {ALL_LANGS.map((code) => (
            <button
              key={code}
              type="button"
              role="menuitemradio"
              tabIndex={-1}
              aria-checked={code === lang}
              className={`shell-menu-item${code === lang ? " is-active" : ""}`}
              onClick={() => setLang(code)}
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
            header={
              <div className="shell-menu-identity">
                <span className="shell-menu-meta">{t("shell.signed_in_as")}</span>
                <strong title={user.username || user.email}>{displayName}</strong>
                {user.email && <span className="shell-menu-meta">{user.email}</span>}
              </div>
            }
          >
            <>
                <NavLink to="/account" className="shell-menu-item" role="menuitem" tabIndex={-1} data-refocus="false">
                  <Icon name="account" size={16} />
                  <span>{t("nav.account")}</span>
                </NavLink>
                <button
                  type="button"
                  role="menuitem"
                  tabIndex={-1}
                  data-refocus="false"
                  className="shell-menu-item"
                  onClick={() => logout()}
                >
                  <Icon name="logout" size={16} />
                  <span>{t("nav.sign_out")}</span>
                </button>
            </>
          </Popover>
        ) : (
          <NavLink to="/auth" className="shell-signin">{t("nav.sign_in")}</NavLink>
        )}
      </div>
    </header>
  );
}
