"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "./api";
import { hasActiveCall, POLL_INTERVAL_MS, shouldPoll } from "./callStatus";
import { awaitingTranslation, TRANSLATION_WAIT_MS } from "./translation";
import type { CallLog, NoteTranslation } from "./types";

/**
 * Loads call history and polls, while the tab is visible, as long as a call is running or the
 * newest note is still being translated. It is the one copy of these calls on the screen.
 */
export function useCallLogs(parentId: string, readingLanguage: string, refreshKey: number, onSettled: () => void) {
  const [logs, setLogs] = useState<CallLog[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loadedAt, setLoadedAt] = useState(0);
  const [version, setVersion] = useState(0);
  const onSettledRef = useRef(onSettled);
  const wasActive = useRef(false);
  // The server lists translations in the reading language only, so ones asked for here are kept.
  const byHand = useRef(new Map<string, NoteTranslation>());

  useEffect(() => {
    onSettledRef.current = onSettled;
  }, [onSettled]);

  useEffect(() => {
    let cancelled = false;
    let loading = false;
    let latest: CallLog[] = [];
    let timer: number | undefined;
    let waiting: { id?: string; since: number } = { since: 0 };
    const translating = () => waiting.id !== undefined && Date.now() - waiting.since < TRANSLATION_WAIT_MS;

    async function load() {
      if (loading) return;
      loading = true;
      window.clearTimeout(timer);
      try {
        const listed = await api.getCallLogs(parentId);
        if (cancelled) return;
        const next = listed.map((log) => {
          const translation = byHand.current.get(`${readingLanguage} ${log.id}`);
          return translation ? { ...log, translation } : log;
        });
        const id = awaitingTranslation(next, readingLanguage);
        if (id !== waiting.id) waiting = { id, since: Date.now() };
        latest = next;
        setLogs(next);
        setLoadedAt(Date.now());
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
        if (!cancelled && (shouldPoll(latest, document.hidden) || (translating() && !document.hidden))) {
          timer = window.setTimeout(load, POLL_INTERVAL_MS);
        }
      }
    }

    function onVisibilityChange() {
      if (document.hidden) window.clearTimeout(timer);
      else if (hasActiveCall(latest) || translating()) void load();
    }

    void load();
    document.addEventListener("visibilitychange", onVisibilityChange);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVisibilityChange);
    };
  }, [parentId, readingLanguage, refreshKey, version]);

  const reload = useCallback(() => setVersion((value) => value + 1), []);
  const addTranslation = useCallback(
    (logId: string, translation: NoteTranslation) => {
      byHand.current.set(`${readingLanguage} ${logId}`, translation);
      setLogs((current) => current && current.map((log) => (log.id === logId ? { ...log, translation } : log)));
    },
    [readingLanguage],
  );
  return { logs, loadedAt, error, reload, addTranslation };
}
