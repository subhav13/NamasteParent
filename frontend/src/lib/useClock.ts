"use client";

import { useCallback, useEffect, useState } from "react";
import { demoNow } from "./demo/clock";
import { demo } from "./demo/mode";

const TICK_MS = 60_000;

const clock = () => (demo.isOn() ? demoNow().getTime() : Date.now());

/**
 * The one time the card and the week are drawn for, so that a tab left open does not call
 * yesterday "Today". It is read again when the tab is looked at, each minute, and when calls
 * arrive (`loadedAt`). The second value reads it at once.
 */
export function useClock(loadedAt = 0) {
  const [readAt, setReadAt] = useState(clock);
  const read = useCallback(() => setReadAt(clock()), []);

  useEffect(() => {
    const whileSeen = () => {
      if (!document.hidden) read();
    };
    document.addEventListener("visibilitychange", whileSeen);
    const timer = window.setInterval(whileSeen, TICK_MS);
    return () => {
      document.removeEventListener("visibilitychange", whileSeen);
      window.clearInterval(timer);
    };
  }, [read]);

  const now = Math.max(readAt, loadedAt);
  return [now, read] as const;
}
