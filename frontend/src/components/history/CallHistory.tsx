"use client";

import { RefreshCw } from "lucide-react";
import type { CallLog, NoteTranslation, Parent } from "@/lib/types";
import { ErrorNote, Loading } from "../ui/Feedback";
import { styles } from "../ui/styles";
import { CallItem } from "./CallItem";

interface Props {
  parent: Pick<Parent, "id" | "name" | "language">;
  timeZone: string;
  readingLanguage: string;
  logs: CallLog[] | null;
  error: string | null;
  reload: () => void;
  onTranslated: (logId: string, translation: NoteTranslation) => void;
}

export function CallHistory({ parent, timeZone, readingLanguage, logs, error, reload, onTranslated }: Props) {
  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between gap-2">
        <h3 className="font-extrabold text-brand-navy">Calls</h3>
        <button type="button" className={styles.quiet} onClick={reload}>
          <RefreshCw size={16} aria-hidden="true" /> Refresh
        </button>
      </div>
      {error && <ErrorNote message={error} onRetry={reload} />}
      {!logs && !error && <Loading label="Loading calls…" />}
      {logs?.length === 0 && (
        <p className={`${styles.card} text-center text-sm text-slate-600`}>
          No calls yet. The first one will show up here.
        </p>
      )}
      {logs && logs.length > 0 && (
        <ul className="space-y-3">
          {logs.map((log) => (
            <li key={log.id}>
              <CallItem
                parent={parent}
                log={log}
                timeZone={timeZone}
                readingLanguage={readingLanguage}
                onRecordingDeleted={reload}
                onTranslated={onTranslated}
              />
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
