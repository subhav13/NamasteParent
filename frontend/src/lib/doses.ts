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

export const DUE_LATER = "due later";
export const LATER = "will take it later";
const MISSED = new Set(["forgot it", "refused it"]);
const NOT_YET = new Set(["forgot it", LATER]);
const BAD_NEWS = new Set(["missed", "partial", "pending"]);
export const ANY_MEAL = "not said";
export const NO_ANSWER = "no answer";
// What says nothing yet of what happened. A real answer outweighs both, and "no answer" the other.
const RANK: Partial<Record<MedicineAnswer["answer"], number>> = { [DUE_LATER]: 0, [NO_ANSWER]: 1, "not verified": 2 };
/** A call before this hour belongs to the day before. */
export const DAY_STARTS_HOUR = 4;
const DAY_MS = 24 * 60 * 60 * 1000;

export interface Tally {
  status: string;
  taken: string[];
  pending: string[];
}

/** "Taken" needs an answer for every dose, and it must be that one. `heard` is bad news that names no dose. */
export function tally(all: MedicineAnswer[], heard?: string | null): Tally {
  const answers = all.filter(({ answer }) => answer !== DUE_LATER);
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

const rank = ({ answer }: MedicineAnswer) => RANK[answer] ?? 3;

/** A newer answer replaces an older one about the same dose. Hearing nothing of a dose replaces nothing that was heard of it. */
export function newerWins<T extends MedicineAnswer>(older: T[], newer: T[]): T[] {
  const kept = older.filter(
    (old) => !newer.some((one) => sameDose(old, one) && (rank(one) === 3 || rank(one) > rank(old))),
  );
  const heard = newer.filter((one) => rank(one) === 3);
  const silent = newer.filter((one) => rank(one) < 3 && !kept.some((old) => sameDose(old, one)));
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
  return answersOf(log).some((one) => rank(one) === 3) || !BAD_NEWS.has(status) ? null : status;
}

// --- each dose on its own day ---------------------------------------------------

/** A stored answer, with the day and moment of the call it was heard on. */
export type Heard = MedicineAnswer & { saidOn: string; heardAt: number };

type Note = Said & Pick<CallLog, "medicine_status">;
type Part = Omit<Note, "medicine_answers"> & { medicine_answers: Heard[] };

/** What is known of one day's medicines, from every call that spoke of them. */
export interface MedicineDay {
  answers: Heard[];
  status: string;
  taken: string[];
  pending: string[];
  /** The newest call that said anything of them. */
  saidOn: string;
  heardAt: number;
}

/**
 * A call's note as the days it is about, as `doses.by_day` gives it on the server: each answer
 * goes to the day of its dose.
 */
function byDoseDay(log: Note, callDay: string, heardAt: number): [day: string, part: Part][] {
  const answers = (log.medicine_answers ?? []).map((one) => ({ ...one, saidOn: callDay, heardAt }));
  const dayOf = (one: Heard) => (one.answer === DUE_LATER ? callDay : (one.day ?? callDay));
  const others = [...new Set(answers.map(dayOf))].filter((day) => day !== callDay).toSorted();
  if (!others.length) return [[callDay, { ...log, medicine_answers: answers }]];
  const part = (day: string, heard: string | null): Part => {
    const mine = answers.filter((one) => dayOf(one) === day);
    const { status, taken, pending } = tally(mine, heard);
    return { medicine_answers: mine, medicine_status: status, medicines_taken: taken, medicines_pending: pending };
  };
  return [[callDay, part(callDay, unexplained(log))], ...others.map((day): [string, Part] => [day, part(day, null)])];
}

const union = (first: string[], second: string[]) => [...first, ...second.filter((item) => !first.includes(item))];

/** Two calls about one day's medicines, put together as `merge_reports` does on the server. */
export function addToDay(older: MedicineDay | undefined, part: Part, saidOn: string, heardAt: number): MedicineDay {
  if (!older) {
    return {
      answers: part.medicine_answers,
      status: part.medicine_status || "unknown",
      taken: part.medicines_taken ?? [],
      pending: part.medicines_pending ?? [],
      saidOn,
      heardAt,
    };
  }
  const before = {
    medicine_answers: older.answers,
    medicines_taken: older.taken,
    medicines_pending: older.pending,
    medicine_status: older.status,
  };
  const answers = newerWins(answersOf(before), answersOf(part));
  const sum = tally(answers, unexplained(part) ?? unexplained(before));
  const byDose = answers.length > 0;
  const status = part.medicine_status && part.medicine_status !== "unknown" ? part.medicine_status : older.status;
  const said = saysSomething(part);
  return {
    answers: newerWins(older.answers, part.medicine_answers),
    status: byDose ? sum.status : status,
    taken: byDose ? sum.taken : union(older.taken, part.medicines_taken ?? []),
    pending: byDose ? sum.pending : union(older.pending, part.medicines_pending ?? []),
    saidOn: said ? saidOn : older.saidOn,
    heardAt: said ? heardAt : older.heardAt,
  };
}

const saysSomething = (part: Part) =>
  part.medicine_answers.some((one) => rank(one) === 3) || (part.medicine_status || "unknown") !== "unknown";

/** Every day's medicines, from completed calls. */
export function medicineDays(logs: CallLog[], timeZone: string): Map<string, MedicineDay> {
  const days = new Map<string, MedicineDay>();
  const oldestFirst = logs
    .filter((log) => log.status === "completed")
    .toSorted((a, b) => Date.parse(a.created_at) - Date.parse(b.created_at));
  for (const log of oldestFirst) {
    const heardAt = Date.parse(log.created_at);
    const callDay = careDay(new Date(heardAt), timeZone);
    for (const [day, part] of byDoseDay(log, callDay, heardAt)) {
      days.set(day, addToDay(days.get(day), part, callDay, heardAt));
    }
  }
  return days;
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
