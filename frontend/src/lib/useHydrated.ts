"use client";

import { useSyncExternalStore } from "react";

const never = () => () => {};

/**
 * False in the exported page, and until its scripts have arrived and taken it over. A button or a
 * form that only a script can answer is disabled until then: pressed earlier, it does nothing, and a
 * form sends itself and comes back empty. `lib/early.test.ts` holds every page to this.
 */
export function useHydrated(): boolean {
  return useSyncExternalStore(never, () => true, () => false);
}
