"use client";

import { useEffect, useState } from "react";
import type { DubList } from "./dubs";

/**
 * The list of dubs as the site has it, asked for only once `wanted`. Read while the page runs, and
 * not built into it: a check can then put a list of its own in its place.
 */
export function useDubs(wanted: boolean): DubList | null {
  const [list, setList] = useState<DubList | null>(null);

  useEffect(() => {
    if (!wanted) return;
    fetch("/demo/dubs.json")
      .then((answer) => (answer.ok ? answer.json() : null))
      .then(setList)
      .catch(() => {}); // the page is whole without them
  }, [wanted]);

  return list;
}
