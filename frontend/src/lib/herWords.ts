/**
 * The parent's own words behind a worry.
 *
 * The server sends a line number, never words, so a quote can only be a line of the saved
 * transcript that the parent said. No model wrote any of it. What the companion asked is read
 * from the same transcript and kept apart, as the companion's.
 */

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

/** Null when this worry was never checked. `said: null` when it was, and no line says it. */
export function quoteFor(log: CallLog, worry: string): Quote | null {
  const found = log.evidence?.find((entry) => entry.concern === worry);
  if (!found) return null;
  const about = { worry, byHand: log.evidence_by === "hand" };
  if (found.line === null) return { ...about, said: null };
  const lines = log.transcript?.split("\n") ?? [];
  const line = lines[found.line] ?? "";
  // A number that does not point at something they said is no answer at all.
  if (!line.startsWith(PARENT)) return null;
  const said = line.slice(PARENT.length);
  const short = said.trim().split(/\s+/).length <= SHORT;
  const asked = short ? lines.slice(0, found.line).findLast((before) => before.startsWith(COMPANION)) : undefined;
  return { ...about, said, english: found.english, ...(asked && { asked: asked.slice(COMPANION.length) }) };
}
