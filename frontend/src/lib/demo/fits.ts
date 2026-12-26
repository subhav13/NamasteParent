/**
 * Whether what the visitor confirmed still fits the recorded call. The story, the demo's server and
 * its dashboard all ask here, so that no screen can blame a tablet the visitor left out (#73).
 */

import { nextCall } from "../nextCall";
import { confirmation, reviewForm } from "../prescriptions";
import { DEFAULT_TIME_ZONE } from "../schedule";
import type { CareDocument, DocumentConfirmation, Reminder } from "../types";
import trace from "./trace.json";

/** What a confirmation turns into, as the server does it (app/services/reminders.py). */
export function remindersFrom({ medicines, follow_up }: DocumentConfirmation, starts_on: string): Reminder[] {
  const rows: Reminder[] = medicines.map(({ name, strength, slots, days }) => ({
    kind: "medicine",
    title: name,
    strength,
    slots,
    starts_on,
    ends_on: days ? addDays(starts_on, days - 1) : null,
  }));
  if (follow_up)
    rows.push({ kind: "follow_up", title: follow_up.note, strength: "", slots: [], starts_on, ends_on: follow_up.date });
  return rows;
}

export function addDays(day: string, days: number): string {
  return new Date(Date.parse(day) + days * 24 * 60 * 60 * 1000).toISOString().slice(0, 10);
}

/** The medicines a call at `calledAt` asks about, with their times. */
export function askedAt(reminders: Reminder[], calledAt: Date): string[] {
  return nextCall({ takes_medications: true, reminders }, calledAt, DEFAULT_TIME_ZONE).medicines;
}

/** Whether a call at the recording's time would ask about exactly what the recording asks about. */
export function fitsRecording(reminders: Reminder[], calledAt: Date): boolean {
  const plain = (entries: string[]) => entries.map((entry) => entry.toLowerCase()).toSorted().join();
  return plain(askedAt(reminders, calledAt)) === plain(trace.asked_about);
}

/** The sample as it was read, which is what the recorded call was made with. */
export function asRecorded(document: CareDocument, today: string): DocumentConfirmation {
  return confirmation(reviewForm({ ...document, status: "review" }, today));
}
