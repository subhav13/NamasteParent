/**
 * The landing page's moment in other languages. `public/demo/dubs.json` lists what there is: it is
 * written by `scripts/dub_demo.py` after a run, and until then lists nothing, so nothing is offered.
 */

import { READING_LANGUAGES } from "../languages";

export interface DubLine {
  asha: boolean;
  start: number;
  end: number;
  text: string;
}

export interface Dub {
  file: string;
  /** The day it was made. */
  on: string;
  lines: DubLine[];
}

export interface DubList {
  /** The clip these were made from. */
  clip_sha256: string;
  /** Who speaks when in it. */
  turns: { asha: boolean; start: number; end: number }[];
  dubs: Record<string, Dub>;
}

export interface Offer extends Dub {
  code: string;
  language: string;
}

/** The order they are offered in: Hindi and English first, then as the app lists them. */
const ORDER = ["hi-IN", "en-IN", ...READING_LANGUAGES.map(({ code }) => code)];

/** What can be heard. A dub of another cut of the clip is not offered. */
export function offers(list: DubList | null, clip: string): Offer[] {
  if (!list || list.clip_sha256 !== clip) return [];
  return [...new Set(ORDER)].flatMap((code) => {
    const dub = list.dubs[code];
    const language = READING_LANGUAGES.find((candidate) => candidate.code === code)?.name;
    return dub && language ? [{ ...dub, code, language }] : [];
  });
}
