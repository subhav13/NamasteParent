"use client";

import { useSyncExternalStore } from "react";
import { demo } from "./mode";

const never = () => () => {};

/** False in the exported page, then true in a tab that shows the demo. */
export function useDemo(): boolean {
  return useSyncExternalStore(never, demo.isOn, () => false);
}
