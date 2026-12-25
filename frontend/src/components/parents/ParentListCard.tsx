import { CalendarClock } from "lucide-react";
import { callOutcome, cardCall } from "@/lib/callStatus";
import { moodEmoji } from "@/lib/health";
import { languageName } from "@/lib/languages";
import { DEFAULT_TIME_ZONE, formatWhen, isPaused, upcomingCall } from "@/lib/schedule";
import { htmlLang, noteView } from "@/lib/translation";
import type { CallLog, Parent } from "@/lib/types";
import { styles } from "../ui/styles";
import { CallNowButton } from "./CallNowButton";

interface Props {
  parent: Parent;
  openCall?: CallLog;
  selected: boolean;
  onSelect: () => void;
  onSchedule: () => void;
  onCallPlaced: () => void;
}

export function ParentListCard({ parent, openCall, selected, onSelect, onSchedule, onCallPlaced }: Props) {
  const zone = parent.timezone || DEFAULT_TIME_ZONE;
  const next = formatWhen(upcomingCall(parent), zone);
  const latest = cardCall(parent.call_logs?.[0], openCall);
  const mood = latest?.extracted_data?.mood;
  const note = latest && noteView(latest, latest.translation);

  return (
    <article className={`${styles.card} ${selected ? "border-brand-navy ring-1 ring-brand-navy" : ""}`}>
      <h3>
        <button type="button" onClick={onSelect} aria-current={selected || undefined} className="flex min-h-11 w-full items-center gap-3 rounded-xl text-left">
          <span aria-hidden="true" className="flex size-11 shrink-0 items-center justify-center rounded-2xl bg-brand-cream font-extrabold text-brand-amber ring-1 ring-amber-200">
            {parent.name.slice(0, 1).toUpperCase()}
          </span>
          <span className="min-w-0 break-words text-lg font-extrabold text-brand-navy">{parent.name}</span>
          <span className="sr-only">, view details</span>
        </button>
      </h3>

      <p className="mt-3 flex items-start gap-2 text-sm font-semibold text-slate-700">
        <CalendarClock size={16} className="mt-0.5 shrink-0 text-brand-amber" aria-hidden="true" />
        <span>
          {isPaused(parent.paused_until) ? "Paused · resumes " : "Next call "}
          {next} <span className="text-xs font-medium text-slate-500">({zone})</span>
        </span>
      </p>
      <p className="mt-1 text-xs font-medium text-slate-500">Calls in {languageName(parent.language)}</p>

      <div className="mt-3 rounded-2xl bg-slate-50 p-3 text-sm">
        {latest ? (
          <>
            <p className="font-bold text-slate-700">
              {callOutcome(latest.status, latest.extracted_data?.dynamic_reschedule, latest.failure_reason)} · {formatWhen(new Date(latest.created_at), zone)}
              {mood && ` · ${moodEmoji(mood)} ${mood}`}
            </p>
            {note?.summary && (
              <p lang={note.translatedInto ? htmlLang(note.translatedInto) : undefined} className="mt-1 line-clamp-3 break-words text-slate-600">
                {note.summary}
              </p>
            )}
          </>
        ) : (
          <p className="text-slate-500">No check-ins yet.</p>
        )}
      </div>

      <div className="mt-4 grid grid-cols-2 items-start gap-2">
        <CallNowButton parent={parent} onPlaced={onCallPlaced} />
        <button type="button" className={styles.secondary} onClick={onSchedule}>
          Schedule<span className="sr-only"> calls for {parent.name}</span>
        </button>
      </div>
    </article>
  );
}
