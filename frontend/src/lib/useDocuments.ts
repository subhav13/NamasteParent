"use client";

import { useCallback, useEffect, useState } from "react";
import { api } from "./api";
import type { CareDocument } from "./types";

const ASK_AGAIN_MS = 3000;

/** A parent's documents. One that is being read is asked about until it is done. */
export function useDocuments(parentId: string) {
  const [documents, setDocuments] = useState<CareDocument[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(
    () =>
      api.listDocuments(parentId).then(
        (rows) => {
          setDocuments(rows);
          setError(null);
        },
        (cause: Error) => setError(cause.message),
      ),
    [parentId],
  );

  useEffect(() => {
    void load();
  }, [load]);

  /** Shows a new or changed document without asking for the whole list again. */
  const show = useCallback((changed: CareDocument) => {
    setDocuments((rows) => {
      const others = rows ?? [];
      return others.some(({ id }) => id === changed.id)
        ? others.map((row) => (row.id === changed.id ? changed : row))
        : [changed, ...others];
    });
  }, []);

  const readingId = documents?.find(({ status }) => status === "reading")?.id;
  useEffect(() => {
    if (!readingId) return;
    let stopped = false;
    let timer = window.setTimeout(ask, ASK_AGAIN_MS);
    async function ask() {
      try {
        const latest = await api.getDocument(parentId, readingId!);
        if (stopped) return;
        show(latest);
      } catch {
        // A lost answer changes nothing: the next one will do.
      }
      if (!stopped) timer = window.setTimeout(ask, ASK_AGAIN_MS);
    }
    return () => {
      stopped = true;
      window.clearTimeout(timer);
    };
  }, [parentId, readingId, show]);

  return { documents, error, load, show };
}
