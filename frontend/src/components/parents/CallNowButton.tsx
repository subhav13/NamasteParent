"use client";

import { Loader2, Phone } from "lucide-react";
import { useState } from "react";
import { api } from "@/lib/api";
import { callNowErrorMessage } from "@/lib/apiClient";
import { isPaused } from "@/lib/schedule";
import type { Parent } from "@/lib/types";
import { styles } from "../ui/styles";

interface Props {
  parent: Parent;
  onPlaced: () => void;
}

export function CallNowButton({ parent, onPlaced }: Props) {
  const [calling, setCalling] = useState(false);
  const [result, setResult] = useState({ text: "", failed: false });
  const remaining = parent.ad_hoc_calls_remaining;
  const noneLeft = remaining != null && remaining <= 0;
  const paused = isPaused(parent.paused_until);
  const hint = paused
    ? "Calls are paused. Resume them to call."
    : noneLeft
      ? "No extra calls left this month."
      : remaining != null
        ? `${remaining} extra ${remaining === 1 ? "call" : "calls"} left this month`
        : "";

  async function call() {
    setCalling(true);
    setResult({ text: "", failed: false });
    try {
      await api.callNow(parent.id);
      setResult({ text: `The companion is calling ${parent.name} now.`, failed: false });
      onPlaced();
    } catch (cause) {
      setResult({ text: callNowErrorMessage(cause), failed: true });
    } finally {
      setCalling(false);
    }
  }

  return (
    <div className="min-w-0">
      <button type="button" className={`${styles.primary} w-full`} onClick={call} disabled={calling || noneLeft || paused}>
        {calling ? <Loader2 size={16} className="animate-spin" aria-hidden="true" /> : <Phone size={16} aria-hidden="true" />}
        {calling ? "Calling…" : "Check in now"}
        <span className="sr-only"> with {parent.name}: the companion calls them</span>
      </button>
      {hint && <p className="mt-1 text-xs font-medium text-slate-500">{hint}</p>}
      <p aria-live="polite" className={`text-xs font-semibold ${result.failed ? "text-red-700" : "text-emerald-800"} ${result.text ? "mt-1" : "sr-only"}`}>
        {result.text}
      </p>
    </div>
  );
}
