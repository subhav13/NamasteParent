/**
 * What the next call will ask about: a small copy of backend/app/services/call_plan.py,
 * doses.py and reminders.py, so that the demo can show it change as a medicine is switched on or off.
 *
 * backend/tests/fixtures/next_call.json is written by the Python code, and both sides must give
 * it, so the browser cannot show a plan the server would not make.
 */

import { zonedParts } from "./schedule";
import type { MedicineAnswer, Reminder, Slot } from "./types";

const HOUR = 60;
// From when each meal can have been eaten is the server's business; only "due" matters here.
const MEALS: [name: string, dueFrom: number][] = [
  ["breakfast", 10 * HOUR],
  ["lunch", 14 * HOUR + 30],
  ["dinner", 21 * HOUR],
];
// In the order of backend/app/services/dose_times.py.
const SLOTS: [slot: Slot, at: number][] = [
  ["before_breakfast", 8 * HOUR + 30],
  ["after_breakfast", 9 * HOUR + 30],
  ["before_lunch", 13 * HOUR + 30],
  ["after_lunch", 14 * HOUR + 30],
  ["before_dinner", 20 * HOUR + 30],
  ["after_dinner", 21 * HOUR + 30],
  ["bedtime", 22 * HOUR + 30],
];
const TODAY: Record<string, string> = { breakfast: "this morning", lunch: "this afternoon", dinner: "this evening", bedtime: "tonight" };
const YESTERDAY: Record<string, string> = { breakfast: "yesterday", lunch: "yesterday", dinner: "last night", bedtime: "last night" };
const DAY_MS = 24 * 60 * 60 * 1000;
const FOLLOW_UP_DAYS = 3;
const MAX_MEDICINES = 8;
const SETTLED = new Set(["took it", "forgot it", "refused it"]);

export interface CallContext {
  takes_medications?: boolean;
  medicines_confirmed?: boolean;
  reminders?: Pick<Reminder, "kind" | "title" | "slots" | "starts_on" | "ends_on">[];
  /** The doses earlier calls settled. */
  doses_answered?: MedicineAnswer[];
  /** What today's earlier calls established. */
  today_metrics?: {
    coverage_report?: { known_today?: string[] } | null;
    raw_report?: { sleep_score?: number; mood_score?: number } | null;
  } | null;
}

export interface CallPlan {
  topics: string[];
  known: string[];
  not_yet: string[];
  medicines: string[];
  visit: string;
  no_medicines: boolean;
}

/** The clock on the parent's wall, as a number of milliseconds that can be compared. */
function wall(at: Date, timeZone: string): number {
  const { year, month, day, hour, minute } = zonedParts(at, timeZone);
  return Date.UTC(year, month - 1, day, hour, minute) + (at.getTime() % 60_000);
}

const isoDay = (ms: number) => new Date(ms).toISOString().slice(0, 10);

function doseWords(slot: Slot, today: boolean): string {
  const [relation, meal] = slot === "bedtime" ? ["", "bedtime"] : slot.split("_");
  const day = (today ? TODAY : YESTERDAY)[meal];
  return relation ? `${day} ${relation} ${meal}` : `${day} at bedtime`;
}

/** A confirmed dose that has come round, with the times of day it was due at. */
interface Dose {
  name: string;
  meal: string;
  day: string;
  slots: Slot[];
}

function dosesDue(reminders: NonNullable<CallContext["reminders"]>, now: number): Dose[] {
  const due = new Map<string, Dose>();
  for (const reminder of reminders) {
    if (reminder.kind !== "medicine") continue;
    for (const day of [isoDay(now - DAY_MS), isoDay(now)]) {
      for (const [slot, minutes] of SLOTS) {
        const at = Date.parse(day) + minutes * 60_000;
        const running = reminder.starts_on <= day && (!reminder.ends_on || day <= reminder.ends_on);
        if (!reminder.slots.includes(slot) || !running || !(now - DAY_MS < at && at <= now)) continue;
        const meal = slot.split("_").at(-1)!;
        const key = `${reminder.title.toLowerCase()} ${meal} ${day}`;
        const dose = due.get(key) ?? { name: reminder.title, meal, day, slots: [] };
        if (!dose.slots.includes(slot)) dose.slots.push(slot);
        due.set(key, dose);
      }
    }
  }
  return [...due.values()];
}

/** What has settled this dose, if anything has. An answer still without a meal fitted none. */
function answerTo(dose: Dose, answers: MedicineAnswer[]): string | undefined {
  return answers.findLast(
    ({ name, dose: meal, day, answer }) =>
      SETTLED.has(answer) &&
      name.toLowerCase() === dose.name.toLowerCase() &&
      meal === dose.meal &&
      (day === dose.day || !day),
  )?.answer;
}

const words = (dose: Dose, now: number) => dose.slots.map((slot) => doseWords(slot, dose.day === isoDay(now)));

function toAsk(doses: Dose[], now: number): string[] {
  const named = new Map<string, { name: string; times: string[] }>();
  for (const dose of doses) {
    const key = dose.name.toLowerCase();
    const entry = named.get(key) ?? { name: dose.name, times: [] };
    entry.times.push(...words(dose, now));
    named.set(key, entry);
  }
  return [...named.values()].map(({ name, times }) => `${name} (${times.join(", ")})`).slice(0, MAX_MEDICINES);
}

function upcomingVisit(reminders: NonNullable<CallContext["reminders"]>, now: number): string {
  const today = Date.parse(isoDay(now));
  const visits = reminders
    .filter((r) => r.kind === "follow_up" && r.ends_on)
    .map((r) => ({ day: r.ends_on!, note: r.title, ahead: (Date.parse(r.ends_on!) - today) / DAY_MS }))
    .filter(({ ahead }) => ahead >= 0 && ahead <= FOLLOW_UP_DAYS)
    .toSorted((a, b) => (a.day === b.day ? (a.note < b.note ? -1 : 1) : a.day < b.day ? -1 : 1));
  if (!visits.length) return "";
  const { day, note, ahead } = visits[0];
  const weekday = new Intl.DateTimeFormat("en-US", { weekday: "long", timeZone: "UTC" }).format(new Date(day));
  const when = ["today", "tomorrow"][ahead] ?? `on ${weekday}`;
  return `${note || "visit to the doctor"} (${when})`;
}

export function nextCall(parent: CallContext, at: Date, timeZone: string): CallPlan {
  const now = wall(at, timeZone);
  const clock = (now - Date.parse(isoDay(now))) / 60_000;

  const row = parent.today_metrics ?? {};
  const known = [...(row.coverage_report?.known_today ?? [])];
  for (const [topic, score] of [["Sleep", row.raw_report?.sleep_score], ["Mood", row.raw_report?.mood_score]] as const) {
    if (score) known.push(`${topic} discussed`);
  }
  const covered = known.join(" ").toLowerCase();

  const open = MEALS.filter(([name]) => !covered.includes(name));
  const due = open.filter(([, from]) => clock >= from).map(([name]) => name);
  const notYet = open.filter(([, from]) => clock < from).map(([name]) => name);

  const reminders = parent.reminders ?? [];
  const answers = parent.doses_answered ?? [];
  const doses = dosesDue(reminders, now);
  const asked = doses.filter((dose) => !answerTo(dose, answers));
  const medicines = toAsk(asked, now);
  const visit = upcomingVisit(reminders, now);
  const takes = Boolean(parent.takes_medications || parent.medicines_confirmed);
  let told = known;
  let settled = covered.includes("medicine taken");
  if (doses.length) {
    // With doses to go by, each is named: "Medicine taken" could contradict the ones asked.
    told = known.filter((entry) => !entry.startsWith("Medicine"));
    for (const dose of doses) {
      const said = answerTo(dose, answers);
      if (said) told.push(`${dose.name} (${words(dose, now).join(", ")}): ${said}`);
    }
    settled = !asked.length;
  }

  const topics = ["wellbeing", ...(covered.includes("sleep") ? [] : ["sleep"]), ...due.map((meal) => `${meal} (due)`)];
  if (medicines.length || (takes && !settled)) topics.push("medicines");
  if (visit) topics.push("the coming visit");
  topics.push("activity");
  return { topics, known: told, not_yet: notYet, medicines, visit, no_medicines: !takes && !medicines.length };
}
