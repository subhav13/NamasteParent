"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "./api";
import { hasActiveCall, POLL_INTERVAL_MS, shouldPoll } from "./callStatus";
import type { CallLog } from "./types";

/** Loads call history and polls while a call is running and the tab is visible. */
export function useCallLogs(parentId: string, refreshKey: number, onSettled: () => void) {
  const [logs, setLogs] = useState<CallLog[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [version, setVersion] = useState(0);
  const onSettledRef = useRef(onSettled);
  const wasActive = useRef(false);

  useEffect(() => {
    onSettledRef.current = onSettled;
  }, [onSettled]);

  useEffect(() => {
    let cancelled = false;
    let loading = false;
    let latest: CallLog[] = [];
    let timer: number | undefined;

    async function load() {
      if (loading) return;
      loading = true;
      window.clearTimeout(timer);
      try {
        const next = await api.getCallLogs(parentId);
        if (cancelled) return;
        latest = next;
        setLogs(next);
        setError(null);
        const active = hasActiveCall(next);
        if (wasActive.current && !active) onSettledRef.current();
        wasActive.current = active;
      } catch (cause) {
        if (!cancelled) {
          setError(cause instanceof Error ? cause.message : "Could not load the call history.");
        }
      } finally {
        loading = false;
        if (!cancelled && shouldPoll(latest, document.hidden)) {
          timer = window.setTimeout(load, POLL_INTERVAL_MS);
        }
      }
    }

    function onVisibilityChange() {
      if (document.hidden) window.clearTimeout(timer);
      else if (hasActiveCall(latest)) void load();
    }

    void load();
    document.addEventListener("visibilitychange", onVisibilityChange);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVisibilityChange);
    };
  }, [parentId, refreshKey, version]);

  const reload = useCallback(() => setVersion((value) => value + 1), []);
  return { logs, error, reload };
}
