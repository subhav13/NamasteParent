"use client";

import { useState } from "react";
import { attempts, type Attempt } from "./translation";

export function useAttempt<T>() {
  const [state, setState] = useState<Attempt<T>>({ status: "idle" });
  const [{ run, reset }] = useState(() => attempts<T>(setState));
  return { state, run, reset };
}
