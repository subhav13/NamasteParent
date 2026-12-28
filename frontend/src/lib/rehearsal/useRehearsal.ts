"use client";

import { useEffect, useState } from "react";
import type { Rehearsal } from "./list";

/**
 * The list as the site has it, asked for only once `wanted`. Read while the page runs, and not built
 * into it: a check can then put a list of its own in its place. `null` until it has been read.
 */
export function useRehearsal(wanted: boolean): { list: Rehearsal | null; failed: boolean } {
  const [list, setList] = useState<Rehearsal | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    if (!wanted) return;
    fetch("/demo/rehearsal.json")
      .then((answer) => (answer.ok ? answer.json() : Promise.reject(answer.status)))
      .then(setList)
      .catch(() => setFailed(true));
  }, [wanted]);

  return { list, failed };
}
