/**
 * Observatory shell: navigation honours runtime feature flags, the command
 * palette opens from the top-bar search event, and the theme toggle
 * persists an explicit choice.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import type { RuntimeConfig } from "../api/client";

vi.mock("../i18n", async () => {
  const actual = await vi.importActual<typeof import("../i18n")>("../i18n");
  return { ...actual, useI18n: () => ({ lang: "en" as const, setLang: () => {}, t: (key: string) => key }) };
});

const getRuntimeConfig = vi.fn<() => Promise<Partial<RuntimeConfig>>>();
vi.mock("../api/client", async () => {
  const actual = await vi.importActual<typeof import("../api/client")>("../api/client");
  return {
    ...actual,
    getRuntimeConfig: () => getRuntimeConfig(),
    default: { ...actual.default, get: vi.fn(() => Promise.resolve({ data: { status: "ok" } })) },
  };
});

import SideNav from "../components/shell/SideNav";
import CommandPalette from "../components/CommandPalette";
import { OPEN_COMMAND_PALETTE_EVENT } from "../components/shell/events";
import { useTheme } from "../components/shell/useTheme";
import { resetRuntimeConfigCache } from "../hooks/useRuntimeConfig";

function renderNav() {
  return render(
    <MemoryRouter initialEntries={["/chat"]}>
      <SideNav collapsed={false} hidden={false} onToggleCollapsed={() => {}} onNavigate={() => {}} />
    </MemoryRouter>,
  );
}

describe("SideNav", () => {
  beforeEach(() => {
    resetRuntimeConfigCache();
    getRuntimeConfig.mockReset();
  });

  it("lists flag-gated destinations only when the runtime config enables them", async () => {
    getRuntimeConfig.mockResolvedValue({ research_tasks_enabled: true, research_workspace_enabled: false });
    renderNav();
    expect(await screen.findByRole("link", { name: "nav.tasks" })).toHaveAttribute("href", "/tasks");
    expect(screen.queryByRole("link", { name: "cmd.research" })).toBeNull();
    expect(screen.queryByRole("link", { name: "nav.foundry" })).toBeNull();
    // Ungated destinations and the onboarding tour targets are always present.
    expect(screen.getByRole("link", { name: "cmd.ai_assistant" })).toHaveAttribute("href", "/chat");
    expect(document.querySelector('a[href="/papers"]')).not.toBeNull();
    expect(document.querySelector('a[href="/account"]')).not.toBeNull();
  });

  it("hides gated destinations when the config cannot be read", async () => {
    getRuntimeConfig.mockRejectedValue(new Error("offline"));
    renderNav();
    await waitFor(() => expect(getRuntimeConfig).toHaveBeenCalled());
    expect(screen.queryByRole("link", { name: "nav.tasks" })).toBeNull();
    expect(screen.getByRole("link", { name: "cmd.claim_audit" })).toBeInTheDocument();
  });
});

describe("CommandPalette shell integration", () => {
  beforeEach(() => {
    resetRuntimeConfigCache();
    getRuntimeConfig.mockReset();
    getRuntimeConfig.mockResolvedValue({ research_tasks_enabled: false });
  });

  it("opens when the top-bar search dispatches the open event", async () => {
    render(<MemoryRouter><CommandPalette /></MemoryRouter>);
    expect(screen.queryByRole("dialog")).toBeNull();
    act(() => {
      window.dispatchEvent(new Event(OPEN_COMMAND_PALETTE_EVENT));
    });
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    expect(screen.getByLabelText("Search commands")).toHaveFocus();
    // A disabled feature is not offered as a destination.
    await waitFor(() => expect(getRuntimeConfig).toHaveBeenCalled());
    expect(screen.queryByText("nav.tasks")).toBeNull();
    expect(screen.getByText("cmd.toggle_theme")).toBeInTheDocument();
  });
});

function ThemeProbe() {
  const { theme, toggle } = useTheme();
  return <button type="button" onClick={() => toggle()}>{theme}</button>;
}

describe("useTheme", () => {
  afterEach(() => {
    localStorage.removeItem("astro_theme_v2");
    localStorage.removeItem("astro_theme_v3");
    document.documentElement.removeAttribute("data-theme");
  });

  it("starts from the theme applied before mount and persists an explicit toggle", () => {
    document.documentElement.setAttribute("data-theme", "dark");
    render(<ThemeProbe />);
    const button = screen.getByRole("button", { name: "dark" });
    fireEvent.click(button);
    expect(screen.getByRole("button", { name: "light" })).toBeInTheDocument();
    expect(document.documentElement.getAttribute("data-theme")).toBe("light");
    expect(localStorage.getItem("astro_theme_v3")).toBe("light");
  });

  it("treats the old shell's auto-written light value as no choice and follows the system", () => {
    localStorage.setItem("astro_theme_v2", "light");
    const original = window.matchMedia;
    window.matchMedia = ((query: string) => ({
      matches: query.includes("dark"),
      media: query,
      onchange: null,
      addListener: () => {},
      removeListener: () => {},
      addEventListener: () => {},
      removeEventListener: () => {},
      dispatchEvent: () => false,
    })) as typeof window.matchMedia;
    try {
      render(<ThemeProbe />);
      expect(screen.getByRole("button", { name: "dark" })).toBeInTheDocument();
    } finally {
      window.matchMedia = original;
    }
  });

  it("keeps a legacy explicit dark choice", () => {
    localStorage.setItem("astro_theme_v2", "dark");
    render(<ThemeProbe />);
    expect(screen.getByRole("button", { name: "dark" })).toBeInTheDocument();
  });
});
