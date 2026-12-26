/**
 * The 25 first sentences the card can say. brief.ts names one; its words are only here.
 *
 * first_sentences.json holds each in English and, where someone or something has put it into one of
 * the ten languages, in that language. The app and the demo read the same table, and the app
 * translates live where it has no entry. The source of every entry is kept with it.
 */

import table from "./first_sentences.json";

export type SentenceId = keyof typeof table;

export interface Ready {
  text: string;
  /** The same words in English letters. */
  latin?: string;
  /** "recorded" from a live run, "sarvam" from the build script, "checked" by a person who speaks it. */
  source: "recorded" | "sarvam" | "checked";
  /** A file served with the demo that says it. */
  sound?: string;
}

const SENTENCES = table as unknown as Record<SentenceId, Record<string, unknown>>;

export const SENTENCE_IDS = Object.keys(table) as SentenceId[];

export const english = (id: SentenceId) => SENTENCES[id].en as string;

export function ready(id: SentenceId, language: string): Ready | null {
  return language === "en-IN" ? null : ((SENTENCES[id][language] as Ready | undefined) ?? null);
}
