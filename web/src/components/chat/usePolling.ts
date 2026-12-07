"use client";

import { useEffect, useRef } from "react";

/** Calls `fn` every `ms` while the tab is visible; backs off up to 4x on error and resets when visible. */
export function usePolling(fn: () => void | Promise<void>, ms: number, enabled = true) {
  const ref = useRef(fn);
  useEffect(() => {
    ref.current = fn;
  });
  useEffect(() => {
    if (!enabled) return;
    let active = true;
    let timerId: number | null = null;
    let delay = ms;

    const schedule = (nextMs: number) => {
      if (!active) return;
      if (timerId !== null) window.clearTimeout(timerId);
      timerId = window.setTimeout(run, nextMs);
    };

    const run = async () => {
      if (!active) return;
      if (document.visibilityState === "visible") {
        try {
          await ref.current();
          delay = ms;
        } catch {
          delay = Math.min(delay * 2, ms * 4);
        }
      }
      schedule(delay);
    };

    const onVisibility = () => {
      if (document.visibilityState === "visible") {
        delay = ms;
        void run();
      }
    };

    schedule(ms);
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      active = false;
      if (timerId !== null) window.clearTimeout(timerId);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [ms, enabled]);
}
