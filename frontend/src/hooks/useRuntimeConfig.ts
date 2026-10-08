import { useEffect, useState } from "react";
import { getRuntimeConfig, type RuntimeConfig } from "../api/client";

// One request per page load, shared by the navigation and the landing page.
// A failed request is forgotten so the next consumer can retry.
let pending: Promise<RuntimeConfig> | null = null;

function loadRuntimeConfig(): Promise<RuntimeConfig> {
  if (!pending) {
    pending = getRuntimeConfig().catch((error: unknown) => {
      pending = null;
      throw error;
    });
  }
  return pending;
}

export type RuntimeConfigState =
  | { status: "loading"; config: null }
  | { status: "ready"; config: RuntimeConfig }
  | { status: "unavailable"; config: null };

export function useRuntimeConfig(): RuntimeConfigState {
  const [state, setState] = useState<RuntimeConfigState>({ status: "loading", config: null });

  useEffect(() => {
    let cancelled = false;
    loadRuntimeConfig()
      .then((config) => {
        if (!cancelled) setState({ status: "ready", config });
      })
      .catch(() => {
        if (!cancelled) setState({ status: "unavailable", config: null });
      });
    return () => {
      cancelled = true;
    };
  }, []);

  return state;
}

/** Test hook: forget the cached request. */
export function resetRuntimeConfigCache() {
  pending = null;
}
