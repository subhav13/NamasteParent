"use client";

import { Send } from "lucide-react";
import { useState } from "react";
import { latestCheckIn } from "@/lib/health";
import type { Brief, DayView } from "@/lib/brief";
import { careNote } from "@/lib/careNote";
import { careDay } from "@/lib/doses";
import { DEFAULT_TIME_ZONE } from "@/lib/schedule";
import { noteView } from "@/lib/translation";
import type { CallLog, Parent, Reminder } from "@/lib/types";
import { Dialog } from "../ui/Dialog";
import { StatusNote } from "../ui/Feedback";
import { styles } from "../ui/styles";

interface Props {
  parent: Parent;
  brief: Brief;
  week: DayView[];
  reminders: Reminder[];
  logs: CallLog[];
  rang: number;
  today: string;
}

/** A note for the rest of the family. All of it is on screen before it goes anywhere. */
export function CareNote({ parent, brief, week, reminders, logs, rang, today }: Props) {
  const [text, setText] = useState<string | null>(null);
  const [status, setStatus] = useState("");

  function open() {
    const latest = latestCheckIn(logs)?.log;
    // In the reader's language where a translation is saved, English otherwise.
    const view = latest && noteView(latest, latest.translation);
    const visit = reminders
      .filter((r) => r.kind === "follow_up" && r.ends_on && r.ends_on >= today)
      .toSorted((a, b) => a.ends_on!.localeCompare(b.ends_on!))[0];
    setStatus("");
    setText(
      careNote({
        name: parent.name,
        today,
        brief,
        week,
        rang,
        visit: visit && { date: visit.ends_on!, note: visit.title },
        latest: latest && view && {
          day: careDay(new Date(latest.created_at), parent.timezone || DEFAULT_TIME_ZONE),
          summary: view.summary,
          concerns: view.concerns,
        },
      }),
    );
  }

  async function copy() {
    try {
      await navigator.clipboard.writeText(text!);
      setStatus("Copied.");
    } catch {
      setStatus("Your browser did not allow copying. Select the text and copy it.");
    }
  }

  return (
    <>
      <button type="button" className={`${styles.secondary} w-full`} onClick={open}>
        <Send size={16} aria-hidden="true" /> A note for the family
      </button>
      {text !== null && (
        <Dialog title={`A note about ${parent.name}`} onClose={() => setText(null)}>
          <div className="space-y-3">
            <p className="whitespace-pre-wrap break-words rounded-2xl bg-slate-50 p-3 text-sm text-slate-800">{text}</p>
            <div className="flex flex-wrap gap-2">
              {typeof navigator.share === "function" && (
                // Cancelling the share sheet is not a failure.
                <button type="button" className={styles.primary} onClick={() => void navigator.share({ text }).catch(() => {})}>
                  Share
                </button>
              )}
              <button type="button" className={styles.secondary} onClick={() => void copy()}>
                Copy
              </button>
            </div>
            <StatusNote message={status} />
          </div>
        </Dialog>
      )}
    </>
  );
}
