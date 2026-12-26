"use client";

import { useEffect } from "react";
import { oneSoundAtATime } from "@/lib/oneSound";

/** Put once, around the whole app. No player has to know about any other. */
export function OneSound() {
  useEffect(() => oneSoundAtATime(document), []);
  return null;
}
