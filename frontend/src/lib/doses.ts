/**
 * How answers about medicines add up, and which day a call belongs to. A small copy of
 * backend/app/services/medicine_answers.py and utils/scheduling.py, so that the card and the
 * week can put two calls of one day together without another request.
 *
 * backend/tests/fixtures/medicine_agreement.json holds cases that both sides must give.
 */

import { zonedParts } from "./schedule";
import type { CallLog, MedicineAnswer } from "./types";

const MISSED = new Set(["forgot it", "refused it"]);
const NOT_YET = new Set(["forgot it", "will take it later"]);
const ANY_DOSE = "not said";
/** A call before this hour belongs to the day before. */
export const DAY_STARTS_HOUR = 4;
const DAY_MS = 24 * 60 * 60 * 1000;

export interface Tally {
  status: string;
  taken: string[];
  pending: string[];
}

export function tally(answers: MedicineAnswer[]): Tally {
  const byName = new Map<string, Set<string>>();
  for (const { name, answer } of answers) byName.set(name, (byName.get(name) ?? new Set()).add(answer));
  const taken = [...byName].filter(([, said]) => said.size === 1 && said.has("took it")).map(([name]) => name);
  const pending = [...byName].filter(([, said]) => [...said].some((one) => NOT_YET.has(one))).map(([name]) => name);
  const said = new Set(answers.map(({ answer }) => answer as string));
  let status = "unknown";
  if (said.has("took it")) status = said.size === 1 ? "taken" : "partial";
  else if (said.size) status = [...said].some((one) => MISSED.has(one)) ? "missed" : "pending";
  return { status, taken, pending };
}

/** A newer answer replaces an older one about the same dose. */
export function newerWins(older: MedicineAnswer[], newer: MedicineAnswer[]): MedicineAnswer[] {
  const replaced = (old: MedicineAnswer) =>
    newer.some(
      (one) =>
        old.name.toLowerCase() === one.name.toLowerCase() &&
        (old.dose === one.dose || old.dose === ANY_DOSE || one.dose === ANY_DOSE),
    );
  return [...older.filter((old) => !replaced(old)), ...newer];
}

/** A saved report's answers, with one for each medicine it only lists as taken or pending. */
export function answersOf(log: Pick<CallLog, "medicine_answers" | "medicines_taken" | "medicines_pending">) {
  const given: MedicineAnswer[] = [...(log.medicine_answers ?? [])];
  const named = new Set(given.map(({ name }) => name.toLowerCase()));
  const listed = [
    [log.medicines_taken, "took it"],
    [log.medicines_pending, "will take it later"],
  ] as const;
  for (const [names, answer] of listed) {
    for (const name of names ?? []) {
      if (!named.has(name.toLowerCase())) given.push({ name, dose: ANY_DOSE, answer });
    }
  }
  return given;
}

/** The day, as 2027-01-04, that a moment counts towards for someone in `timeZone`. */
export function careDay(at: Date, timeZone: string): string {
  const { year, month, day, hour } = zonedParts(at, timeZone);
  const start = Date.UTC(year, month - 1, day) - (hour < DAY_STARTS_HOUR ? DAY_MS : 0);
  return new Date(start).toISOString().slice(0, 10);
}

export function addDays(day: string, days: number): string {
  return new Date(Date.parse(day) + days * DAY_MS).toISOString().slice(0, 10);
}

/** Whole days from `earlier` to `later`. */
export function daysBetween(earlier: string, later: string): number {
  return Math.round((Date.parse(later) - Date.parse(earlier)) / DAY_MS);
}
