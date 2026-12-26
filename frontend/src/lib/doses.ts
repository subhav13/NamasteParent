/**
 * How answers about medicines add up, and which day a call belongs to. A small copy of
 * backend/app/services/doses.py and utils/scheduling.py, so that the card and the week can put
 * two calls of one day together without another request. The day of a dose is never worked out
 * here: it arrives with the answer.
 *
 * backend/tests/fixtures/medicine_agreement.json holds cases that both sides must give.
 */

import { zonedParts } from "./schedule";
import type { CallLog, MedicineAnswer } from "./types";

const MISSED = new Set(["forgot it", "refused it"]);
const NOT_YET = new Set(["forgot it", "will take it later"]);
const BAD_NEWS = new Set(["missed", "partial", "pending"]);
export const ANY_MEAL = "not said";
export const NO_ANSWER = "no answer";
/** A call before this hour belongs to the day before. */
export const DAY_STARTS_HOUR = 4;
const DAY_MS = 24 * 60 * 60 * 1000;

export interface Tally {
  status: string;
  taken: string[];
  pending: string[];
}

/** "Taken" needs an answer for every dose, and it must be that one. `heard` is bad news that names no dose. */
export function tally(answers: MedicineAnswer[], heard?: string | null): Tally {
  const byName = new Map<string, { name: string; said: Set<string> }>();
  for (const { name, answer } of answers) {
    const entry = byName.get(name.toLowerCase()) ?? { name, said: new Set<string>() };
    entry.said.add(answer);
    byName.set(name.toLowerCase(), entry);
  }
  const medicines = [...byName.values()];
  const taken = medicines.filter(({ said }) => said.size === 1 && said.has("took it")).map(({ name }) => name);
  const pending = medicines.filter(({ said }) => [...said].some((one) => NOT_YET.has(one))).map(({ name }) => name);
  const said = new Set(answers.map(({ answer }) => answer as string));
  let status = heard && BAD_NEWS.has(heard) ? heard : "unknown";
  if ([...said].some((one) => MISSED.has(one))) status = said.has("took it") ? "partial" : "missed";
  else if (said.has("will take it later")) status = "pending";
  else if (said.size === 1 && said.has("took it")) status = "taken";
  return { status, taken, pending };
}

/** Where either did not say which meal or day it meant, it is taken to be the same. */
function sameDose(one: MedicineAnswer, other: MedicineAnswer): boolean {
  return (
    one.name.toLowerCase() === other.name.toLowerCase() &&
    (one.dose === other.dose || one.dose === ANY_MEAL || other.dose === ANY_MEAL) &&
    (one.day === other.day || !one.day || !other.day)
  );
}

/** A newer answer replaces an older one about the same dose. Hearing nothing of a dose replaces nothing. */
export function newerWins(older: MedicineAnswer[], newer: MedicineAnswer[]): MedicineAnswer[] {
  const heard = newer.filter(({ answer }) => answer !== NO_ANSWER);
  const kept = older.filter((old) => !heard.some((one) => sameDose(old, one)));
  const silent = newer.filter((one) => one.answer === NO_ANSWER && !kept.some((old) => sameDose(old, one)));
  return [...kept, ...heard, ...silent];
}

type Said = Pick<CallLog, "medicine_answers" | "medicines_taken" | "medicines_pending">;

/** A saved report's answers, with one for each medicine it only lists as taken or pending. */
export function answersOf(log: Said) {
  const given: MedicineAnswer[] = [...(log.medicine_answers ?? [])];
  const named = new Set(given.map(({ name }) => name.toLowerCase()));
  const listed = [
    [log.medicines_taken, "took it"],
    [log.medicines_pending, "will take it later"],
  ] as const;
  for (const [names, answer] of listed) {
    for (const name of names ?? []) {
      if (!named.has(name.toLowerCase())) given.push({ name, dose: ANY_MEAL, answer });
    }
  }
  return given;
}

/** Bad news in a report that says of no dose what happened to it. */
export function unexplained(log: Said & Pick<CallLog, "medicine_status">): string | null {
  const status = log.medicine_status ?? "";
  return answersOf(log).some(({ answer }) => answer !== NO_ANSWER) || !BAD_NEWS.has(status) ? null : status;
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
