import { AlertCircle, CheckCircle2, Clock, ShieldAlert } from "lucide-react";
import { statusCard, type StatusCard } from "@/lib/health";
import type { CallLog } from "@/lib/types";

const LOOKS: Record<StatusCard["level"], { box: string; title: string; Icon: typeof Clock }> = {
  "follow-up": { box: "border-red-200 bg-red-50 text-red-800", title: "Please follow up", Icon: ShieldAlert },
  watch: { box: "border-amber-200 bg-amber-50 text-amber-900", title: "Worth a call", Icon: AlertCircle },
  clear: { box: "border-emerald-200 bg-emerald-50 text-emerald-900", title: "Latest check-in", Icon: CheckCircle2 },
  unknown: { box: "border-slate-200 bg-slate-50 text-slate-700", title: "Partial update", Icon: Clock },
  stale: { box: "border-slate-200 bg-slate-50 text-slate-700", title: "No recent check-in", Icon: Clock },
};

export function HealthStatusHero({ logs, timeZone }: { logs: CallLog[]; timeZone: string }) {
  const card = statusCard(logs, timeZone);
  if (!card) return null;
  const { box, title, Icon } = LOOKS[card.level];

  return (
    <div className={`flex items-start gap-3 rounded-2xl border p-4 ${box}`}>
      <Icon size={24} className="shrink-0" aria-hidden="true" />
      <div className="min-w-0">
        <h3 className="font-extrabold">{title}</h3>
        <p className="break-words text-sm font-medium">{card.message}</p>
        <p className="mt-1 text-xs font-medium">Check-in: {card.when}</p>
      </div>
    </div>
  );
}
