/**
 * The parent's own words behind a worry.
 *
 * The server sends a line number, never words, so a quote can only be a line of the saved
 * transcript that the parent said. No model wrote any of it.
 */

import type { CallLog } from "./types";

export type Quote = {
  /** The worry it is for, as the note words it. */
  worry: string;
  /** A person chose the line for the demo, not the model. */
  byHand: boolean;
} & ({ said: string; english?: string } | { said: null });

const PARENT = "User: "; // as the transcript marks the parent's lines

/** Null when this worry was never checked. `said: null` when it was, and no line says it. */
export function quoteFor(log: CallLog, worry: string): Quote | null {
  const found = log.evidence?.find((entry) => entry.concern === worry);
  if (!found) return null;
  const about = { worry, byHand: log.evidence_by === "hand" };
  if (found.line === null) return { ...about, said: null };
  const line = log.transcript?.split("\n")[found.line] ?? "";
  // A number that does not point at something they said is no answer at all.
  if (!line.startsWith(PARENT)) return null;
  return { ...about, said: line.slice(PARENT.length), english: found.english };
}
