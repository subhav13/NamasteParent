import { callKind, callOutcome, parseTranscript, type CallOutcome } from "@/lib/callStatus";
import { formatWhen } from "@/lib/schedule";
import type { CallLog, NoteTranslation, Parent } from "@/lib/types";
import { styles } from "../ui/styles";
import { CallNote } from "./CallNote";
import { CheckInFacts } from "./CheckInFacts";
import { RecordingPlayer } from "./RecordingPlayer";
import { Transcript } from "./Transcript";

const TONES: Record<CallOutcome, string> = {
  Completed: "bg-emerald-100 text-emerald-900",
  "No answer": "bg-red-100 text-red-800",
  "Very short call": "bg-orange-100 text-orange-900",
  Rescheduled: "bg-blue-100 text-blue-900",
  "In progress": "bg-amber-100 text-amber-900",
  "Call could not be completed": "bg-slate-200 text-slate-800",
};

interface Props {
  parent: Pick<Parent, "id" | "name" | "language">;
  log: CallLog;
  timeZone: string;
  readingLanguage: string;
  onRecordingDeleted: () => void;
  onTranslated: (logId: string, translation: NoteTranslation) => void;
}

export function CallItem({ parent, log, timeZone, readingLanguage, onRecordingDeleted, onTranslated }: Props) {
  const outcome = callOutcome(log.status, log.dynamic_reschedule, log.failure_reason);
  const turns = parseTranscript(log.transcript);
  const callbackAt = log.dynamic_reschedule?.scheduled_for;

  return (
    <article id={`call-${log.id}`} tabIndex={-1} className={`${styles.card} scroll-mt-4 space-y-3`}>
      <div className="flex flex-wrap items-center gap-2">
        <span className={`rounded-full px-3 py-1 text-xs font-extrabold ${TONES[outcome]}`}>{outcome}</span>
        <h4 className="text-sm font-bold text-slate-800">{formatWhen(new Date(log.created_at), timeZone)}</h4>
        <p className="w-full text-xs font-medium text-slate-500">
          {callKind(log)} · Attempt {log.attempt_count ?? 1}
          {outcome === "Rescheduled" && callbackAt && ` · Call back ${formatWhen(new Date(callbackAt), timeZone)}`}
        </p>
      </div>
      {/* Keyed so that a new reading language starts afresh. */}
      <CallNote key={readingLanguage} parent={parent} log={log} readingLanguage={readingLanguage} onTranslated={onTranslated} />
      <CheckInFacts log={log} />
      {turns.length > 0 && (
        <div data-transcript>
          <Transcript turns={turns} />
        </div>
      )}
      {log.recording_url && (
        <RecordingPlayer parentId={parent.id} logId={log.id} onDeleted={onRecordingDeleted} />
      )}
    </article>
  );
}
