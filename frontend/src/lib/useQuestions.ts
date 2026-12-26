"use client";

import { useCallback, useEffect, useState } from "react";
import { api } from "./api";
import type { FamilyQuestion } from "./types";

/** A parent's questions, asked again when `changed` changes: a call may have answered one. */
export function useQuestions(parentId: string, changed: string) {
  const [questions, setQuestions] = useState<FamilyQuestion[] | null>(null);
  const [error, setError] = useState("");

  const reload = useCallback(
    () =>
      api.listQuestions(parentId).then(
        (found) => {
          setQuestions(found);
          setError("");
        },
        (cause: Error) => setError(cause.message),
      ),
    [parentId],
  );

  useEffect(() => {
    void reload();
  }, [reload, changed]);

  return { questions, error, reload };
}
