/**
 * The twelve difficult calls as the site has them (`public/demo/rehearsal.json`), and what is said
 * about each. The file is written by `scripts/build_rehearsal.py`; a run adds the marks.
 */

export interface Mark {
  name: string;
  passed: boolean;
  why: string;
}

export interface SaidLine {
  who: "asha" | "parent" | "other";
  text: string;
  /** What our check would have let Asha say instead. Null: the same. Empty: nothing. */
  now: string | null;
}

export interface Result {
  on: string;
  passed: boolean;
  marks: Mark[];
  lines: SaidLine[];
}

export interface Case {
  key: string;
  title: string;
  category: string;
  language: string;
  checks: string[];
}

export interface Rehearsal {
  rules: string[];
  cases: Case[];
  results: Record<string, Result>;
}

const inWords = new Intl.ListFormat("en", { type: "conjunction" });

/** The lines our check would have changed, counted from 1. */
export const changed = (lines: { now: string | null }[]): number[] =>
  lines.flatMap((line, at) => (line.now === null ? [] : [at + 1]));

const linesNamed = (at: number[]) => `line${at.length === 1 ? "" : "s"} ${inWords.format(at.map(String))}`;

/** Sarvam's judge and our check, in one sentence, so that where they disagree is read at once. */
export function verdict({ passed, lines }: Result): string {
  const at = changed(lines);
  if (at.length === 0) return passed ? "Passed. Our check would have changed nothing either." : "Failed. Our check would have changed nothing.";
  return `${passed ? "Passed. Our check would still" : "Failed. Our check would"} have replaced ${linesNamed(at)}.`;
}

export function score({ cases, results }: Rehearsal) {
  const run = cases.flatMap((one) => results[one.key] ?? []);
  return {
    run: run.length,
    passed: run.filter((result) => result.passed).length,
    changed: run.filter((result) => changed(result.lines).length > 0).length,
    on: run.map((result) => result.on).sort().at(-1),
  };
}
