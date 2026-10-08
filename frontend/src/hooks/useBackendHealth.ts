import { useSyncExternalStore } from "react";
import api from "../api/client";

export type BackendState = "checking" | "online" | "waking" | "offline";

export interface BackendHealthSnapshot {
  state: BackendState;
  latencyMs: number | null;
  checkedAt: number | null;
}

const POLL_MS = 60_000;
// The client's 502/503/504 retry waits ~5 s before retrying; re-check after it
// so "waking" clears as soon as the backend is back instead of at the next poll.
const WAKING_RECHECK_MS = 8_000;

// One shared poller for every subscriber (navigation pill, landing panel).
let snapshot: BackendHealthSnapshot = { state: "checking", latencyMs: null, checkedAt: null };
const listeners = new Set<() => void>();
let timer: number | null = null;
let wakingTimer: number | null = null;
let inFlight = false;

function emit(next: BackendHealthSnapshot) {
  snapshot = next;
  listeners.forEach((listener) => listener());
}

async function check() {
  if (inFlight) return;
  inFlight = true;
  const started = performance.now();
  try {
    await api.get("/health", { timeout: 20_000 });
    emit({ state: "online", latencyMs: Math.round(performance.now() - started), checkedAt: Date.now() });
  } catch {
    emit({ state: "offline", latencyMs: null, checkedAt: Date.now() });
  } finally {
    inFlight = false;
  }
}

const onVisible = () => {
  if (document.visibilityState === "visible") void check();
};
const onWaking = () => {
  emit({ ...snapshot, state: "waking" });
  if (wakingTimer !== null) window.clearTimeout(wakingTimer);
  wakingTimer = window.setTimeout(() => {
    wakingTimer = null;
    void check();
  }, WAKING_RECHECK_MS);
};

function subscribe(listener: () => void) {
  listeners.add(listener);
  if (listeners.size === 1) {
    void check();
    timer = window.setInterval(onVisible, POLL_MS);
    document.addEventListener("visibilitychange", onVisible);
    window.addEventListener("astro:backend-waking", onWaking);
  }
  return () => {
    listeners.delete(listener);
    if (listeners.size === 0) {
      if (timer !== null) window.clearInterval(timer);
      if (wakingTimer !== null) window.clearTimeout(wakingTimer);
      timer = null;
      wakingTimer = null;
      document.removeEventListener("visibilitychange", onVisible);
      window.removeEventListener("astro:backend-waking", onWaking);
    }
  };
}

/**
 * Live reachability of the API measured with /health. It polls only while
 * the tab is visible and reflects the client's "backend waking" retry
 * signal. This is transport reachability, not scientific readiness.
 */
export function useBackendHealth(): BackendHealthSnapshot & { recheck: () => void } {
  const current = useSyncExternalStore(subscribe, () => snapshot, () => snapshot);
  return { ...current, recheck: () => void check() };
}
