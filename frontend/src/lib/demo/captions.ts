/**
 * A recorded call, turn by turn: what was said, when, and our English for it.
 *
 * The times were measured on the sound file and the English is our own, typed into data.json;
 * scripts/rebuild_demo.py checks that both still fit the recording.
 */

import { parseTranscript } from "../callStatus";
import recorded from "./data.json";

export interface CaptionLine {
  /** True where the companion speaks, false where the parent does. */
  asha: boolean;
  said: string;
  english: string;
  start: number;
  end: number;
}

export interface CaptionedRecording {
  /** The parent's name. */
  name: string;
  /** The language spoken on the call. */
  language: string;
  lines: CaptionLine[];
}

interface Recorded {
  name: string;
  language: string;
  calls: { key: string; transcript: string; captions?: { spans: number[][]; english: string[] } }[];
}

export function captionedRecording(key: string): CaptionedRecording {
  for (const person of recorded.people as unknown as Recorded[]) {
    const call = person.calls.find((candidate) => candidate.key === key);
    if (!call?.captions) continue;
    const { spans, english } = call.captions;
    const lines = parseTranscript(call.transcript).map((turn, index) => ({
      asha: turn.speaker === "companion",
      said: turn.text,
      english: english[index],
      start: spans[index][0],
      end: spans[index][1],
    }));
    return { name: person.name, language: person.language, lines };
  }
  throw new Error(`The demo has no captioned recording called ${key}.`);
}

/** The turn being heard, or just heard. -1 before the first word. */
export function lineAt(lines: CaptionLine[], seconds: number): number {
  return lines.findLastIndex((line) => line.start <= seconds);
}

/** Seconds from the parent's last word to Asha's first, for each reply. */
export function replyWaits(lines: CaptionLine[]): number[] {
  return lines.flatMap((line, index) => (index > 0 && line.asha && !lines[index - 1].asha ? [line.start - lines[index - 1].end] : []));
}
