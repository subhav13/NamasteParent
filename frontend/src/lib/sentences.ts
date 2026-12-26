/**
 * The 25 first sentences the card can say. brief.ts names one; its words are only here.
 *
 * first_sentences.json holds each in English and, where someone or something has put it into one of
 * the ten languages, in that language. The app and the demo read the same table, and the app
 * translates live where it has no entry. The source of every entry is kept with it.
 */

import table from "./first_sentences.json";

export type SentenceId = keyof typeof table;

/**
 * Who put a sentence into their language: "recorded" a live translation run, "sarvam" the build
 * script or a translation just now, "checked" a person who speaks it, "asha" nobody, since the
 * companion said it that way on the call.
 */
export type Source = "recorded" | "sarvam" | "checked" | "asha";

/** A machine put it into their language, and nobody who speaks it has read it since. */
export const isMachine = (source: Source) => source === "recorded" || source === "sarvam";

export interface Ready {
  text: string;
  /** The same words in English letters. */
  latin?: string;
  source: Exclude<Source, "asha">;
  /** A file served with the demo that says it. */
  sound?: string;
}

const SENTENCES = table as unknown as Record<SentenceId, Record<string, unknown>>;

export const SENTENCE_IDS = Object.keys(table) as SentenceId[];

export const english = (id: SentenceId) => SENTENCES[id].en as string;

export function ready(id: SentenceId, language: string): Ready | null {
  return language === "en-IN" ? null : ((SENTENCES[id][language] as Ready | undefined) ?? null);
}
