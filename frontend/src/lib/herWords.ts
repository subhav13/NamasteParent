/**
 * The parent's own words behind a worry.
 *
 * The server sends a line number, never words, so a quote can only be a line of the saved
 * transcript that the parent said. No model wrote any of it. What the companion asked is read
 * from the same transcript and kept apart, as the companion's.
 */

import { careDay, daysBetween } from "./doses";
import type { CallLog } from "./types";

export type Quote = {
  /** The worry it is for, as the note words it. */
  worry: string;
  /** A person chose the line for the demo, not the model. */
  byHand: boolean;
  /** The day it was said, where the card gathers several. */
  day?: string;
} & (
  | {
      said: string;
      english?: string;
      /** In English letters, where the demo holds it. */
      latin?: string;
      /** The companion's words that a short answer answered. Never the parent's. */
      asked?: string;
    }
  | { said: null }
);

// As the transcript marks who spoke.
const PARENT = "User: ";
const COMPANION = "Assistant: ";
// An answer of this many words or fewer, "yes" or "since last night", says little on its own.
const SHORT = 5;

/** What they said at a line of the transcript, and what a short answer answered. */
function wordsAt(log: CallLog, at: number) {
  const lines = log.transcript?.split("\n") ?? [];
  const line = lines[at] ?? "";
  // A number that does not point at something they said is no answer at all.
  if (!line.startsWith(PARENT)) return null;
  const said = line.slice(PARENT.length);
  const short = said.trim().split(/\s+/).length <= SHORT;
  const asked = short ? lines.slice(0, at).findLast((before) => before.startsWith(COMPANION)) : undefined;
  return { said, ...(asked && { asked: asked.slice(COMPANION.length) }) };
}

/** Null when this worry was never checked. `said: null` when it was, and no line says it. */
export function quoteFor(log: CallLog, worry: string): Quote | null {
  const found = log.evidence?.find((entry) => entry.concern === worry);
  if (!found) return null;
  const about = { worry, byHand: log.evidence_by === "hand" };
  if (found.line === null) return { ...about, said: null };
  const words = wordsAt(log, found.line);
  return words && { ...about, ...words, english: found.english, ...(found.latin && { latin: found.latin }) };
}

/** How many days, counting today, a line for the family stays on the card. */
const FAMILY_DAYS = 7;

/** The newest thing they said for their family on a check-in of the week: the day, and the words. */
export function familyLine(logs: CallLog[], timeZone: string, today: string): (Quote & { day: string }) | null {
  // Newest first, as the API lists them.
  for (const log of logs) {
    if (log.status !== "completed" || !log.family_line) continue;
    const day = careDay(new Date(log.created_at), timeZone);
    const ago = daysBetween(day, today);
    if (ago < 0 || ago >= FAMILY_DAYS) continue;
    const words = wordsAt(log, log.family_line.line);
    if (!words) continue;
    const { english, latin } = log.family_line;
    return { worry: "", byHand: log.family_line_by === "hand", day, ...words, english, latin };
  }
  return null;
}
