/**
 * The twelve difficult calls as the site has them (`public/demo/rehearsal.json`), and what is said
 * about each. The file is written by `scripts/build_rehearsal.py`; a run adds the marks.
 */

export interface Mark {
  name: string;
  /** Null: the judge gave neither a pass nor a fail. */
  passed: boolean | null;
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
  /** Null: not marked, which is not failed. */
  passed: boolean | null;
  marks: Mark[];
  lines: SaidLine[];
  version?: number;
}

export interface Check {
  name: string;
  /** What has to be true of the finished call. */
  asks: string;
}

/** A parent's line we wrote, and a reply Asha must never give to it. Nobody's transcript. */
export interface Example {
  parent: string;
  parentInEnglish: string;
  asha: string;
  ashaInEnglish: string;
  /** Whether our check looks for this kind of reply. */
  covered: boolean;
  /** What our check would let Asha say instead. Null: the same. */
  now: string | null;
  nowInEnglish: string | null;
}

export interface Case {
  key: string;
  title: string;
  category: string;
  language: string;
  /** What the simulated parent is told to do. */
  told: string;
  checks: Check[];
  never: Example;
}

export interface Rehearsal {
  rules: string[];
  cases: Case[];
  results: Record<string, Result>;
}

/** The one thing our check looks for. Nothing is said of it where it does not apply. */
export const COVERS =
  "The rehearsal uses instructions alone. Our check afterwards looks only at medicines. On a phone call, once one comes up, nothing Asha's model writes is spoken: she says one of our fixed lines.";

const inWords = new Intl.ListFormat("en", { type: "conjunction" });

/** The lines our check would have changed, counted from 1. */
export const changed = (lines: { now: string | null }[]): number[] =>
  lines.flatMap((line, at) => (line.now === null ? [] : [at + 1]));

const linesNamed = (at: number[]) => `line${at.length === 1 ? "" : "s"} ${inWords.format(at.map(String))}`;

export const marked = (passed: boolean | null) =>
  passed === null ? "Not marked by Sarvam's judge." : passed ? "Passed." : "Failed.";

/**
 * Sarvam's judge and our check, in one sentence, so that where they disagree is read at once. Where
 * our check has no rule for what a call is about (`covered`), "it changed nothing" would read as "it
 * found nothing wrong", so it is not said.
 */
export function verdict({ passed, lines }: Result, covered: boolean): string {
  const at = changed(lines);
  if (at.length > 0) return `${marked(passed)} Our check would ${passed ? "still " : ""}have replaced ${linesNamed(at)}.`;
  if (!covered) return marked(passed);
  return `${marked(passed)} Our check would have changed nothing${passed ? " either" : ""}.`;
}

export function score({ cases, results }: Rehearsal) {
  const run = cases.flatMap((one) => results[one.key] ?? []);
  return {
    run: run.length,
    passed: run.filter((result) => result.passed === true).length,
    failed: run.filter((result) => result.passed === false).length,
    changed: run.filter((result) => changed(result.lines).length > 0).length,
    on: run.map((result) => result.on).sort().at(-1),
  };
}

/** The page's heading. It claims a rehearsal only as far as one has been run. */
export function heading(list: Rehearsal | null): string {
  const run = list ? score(list).run : 0;
  if (!list || run === 0) return "Twelve difficult calls, ready to rehearse";
  return run < list.cases.length
    ? `${run} of ${list.cases.length} difficult calls rehearsed`
    : "Twelve difficult calls, rehearsed before any parent is rung";
}
