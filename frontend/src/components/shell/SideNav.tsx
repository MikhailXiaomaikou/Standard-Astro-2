import type { RefObject } from "react";
import { NavLink, useNavigate } from "react-router-dom";
import { useI18n } from "../../i18n";
import { NAV_ROUTES, isNavRouteEnabled, type NavGroup } from "../../routes";
import { useRuntimeConfig } from "../../hooks/useRuntimeConfig";
import { useBackendHealth } from "../../hooks/useBackendHealth";
import BrandMark from "./BrandMark";
import { Icon } from "./Icon";
import { SHELL_RAIL_ID } from "./events";

const GROUPS: NavGroup[] = ["workbench", "library", "workspace"];

function BackendStatusPill({ collapsed }: { collapsed: boolean }) {
  const { t } = useI18n();
  const { state, latencyMs, recheck } = useBackendHealth();
  const label = t(`shell.status.${state}`);
  const detail = state === "online" && latencyMs !== null ? `${latencyMs} ms` : null;
  return (
    <button
      type="button"
      className={`shell-status shell-status-${state}`}
      onClick={recheck}
      title={`${label}${detail ? ` · ${detail}` : ""} — ${t("shell.status.hint")}`}
      aria-label={`${label}${detail ? `, ${detail}` : ""}. ${t("shell.status.hint")}`}
    >
      <span className="shell-status-dot" aria-hidden="true" />
      {!collapsed && (
        <span className="shell-status-text">
          {label}
          {detail && <span className="shell-status-latency">{detail}</span>}
        </span>
      )}
    </button>
  );
}

export default function SideNav({
  railRef,
  collapsed,
  hidden,
  onToggleCollapsed,
  onNavigate,
}: {
  railRef?: RefObject<HTMLElement | null>;
  collapsed: boolean;
  /** Off-canvas (closed mobile drawer): removed from focus order and the accessibility tree. */
  hidden: boolean;
  onToggleCollapsed: () => void;
  /** Called after any navigation; closes the mobile drawer. */
  onNavigate: () => void;
}) {
  const { t } = useI18n();
  const navigate = useNavigate();
  const { config } = useRuntimeConfig();
  const routes = NAV_ROUTES.filter((route) => isNavRouteEnabled(route, config));
  const tasksEnabled = config?.research_tasks_enabled === true;

  return (
    <aside ref={railRef} id={SHELL_RAIL_ID} className="shell-rail" aria-label={t("shell.aria.sidebar")} inert={hidden}>
      <div className="shell-rail-head">
        <NavLink to="/" className="shell-brand" onClick={onNavigate} aria-label={t("shell.aria.home")}>
          <BrandMark />
          {!collapsed && (
            <span className="shell-brand-text">
              <span className="shell-brand-name">Standard Astro</span>
              <span className="shell-brand-version">2.1.1</span>
            </span>
          )}
        </NavLink>
        <button type="button" className="shell-icon-btn shell-rail-close" onClick={onNavigate} aria-label={t("shell.close_menu")}>
          <Icon name="close" />
        </button>
      </div>

      {tasksEnabled && (
        <button
          type="button"
          className="shell-cta"
          onClick={() => {
            onNavigate();
            navigate("/tasks");
          }}
          title={collapsed ? t("cmd.new_task") : undefined}
        >
          <Icon name="plus" size={16} />
          {!collapsed && <span>{t("cmd.new_task")}</span>}
        </button>
      )}

      <nav className="shell-nav" aria-label={t("shell.aria.primary_nav")}>
        {GROUPS.map((group) => {
          const items = routes.filter((route) => route.group === group);
          if (items.length === 0) return null;
          return (
            <div className="shell-nav-group" key={group}>
              {!collapsed && <div className="shell-nav-heading">{t(`shell.group.${group}`)}</div>}
              {items.map((route) => (
                <NavLink
                  key={route.id}
                  to={route.path}
                  end={route.path === "/"}
                  className="shell-nav-link"
                  onClick={onNavigate}
                  title={collapsed ? t(route.labelKey) : undefined}
                >
                  <Icon name={route.icon} />
                  {!collapsed && <span className="shell-nav-label">{t(route.labelKey)}</span>}
                </NavLink>
              ))}
            </div>
          );
        })}
      </nav>

      <div className="shell-rail-foot">
        <BackendStatusPill collapsed={collapsed} />
        <button
          type="button"
          className="shell-icon-btn shell-collapse"
          onClick={onToggleCollapsed}
          aria-label={collapsed ? t("shell.expand") : t("shell.collapse")}
          title={collapsed ? t("shell.expand") : t("shell.collapse")}
        >
          <Icon name={collapsed ? "expand" : "collapse"} />
        </button>
      </div>
    </aside>
  );
}
