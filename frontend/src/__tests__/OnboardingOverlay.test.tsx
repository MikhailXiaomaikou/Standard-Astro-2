import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import OnboardingOverlay from "../components/OnboardingOverlay";
vi.mock("../i18n", () => ({ useI18n: () => ({ t: (key: string) => key }) }));
afterEach(() => { vi.useRealTimers(); vi.restoreAllMocks(); localStorage.clear(); });
it("opens the first-run tour without repeatedly measuring or updating its target", async () => {
  vi.useFakeTimers(); localStorage.clear();
  const measure = vi.spyOn(Element.prototype, "getBoundingClientRect");
  render(<><a href="/chat">Chat</a><a href="/papers">Papers</a><a href="/account">Account</a><OnboardingOverlay /></>);
  await act(async () => { await vi.advanceTimersByTimeAsync(600); });
  expect(screen.getByRole("dialog")).toBeInTheDocument();
  expect(measure.mock.calls.length).toBeLessThan(5);
  fireEvent.click(screen.getByRole("button", { name: "onboard.skip" }));
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(localStorage.getItem("astro_onboarded")).toBe("1");
});
