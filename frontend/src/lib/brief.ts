/**
 * What to call a parent about, and their last seven days, worked out from answers already saved.
 * No model and no request. The demo and the app run this same code.
 *
 * Every reason carries the days it comes from, and the type has no way to write one without them.
 * A day with no answer is a gap, never good news.
 */

import spec from "./urgency.json";
import { addDays, careDay, daysBetween, LATER, medicineDays, NO_ANSWER, type MedicineDay } from "./doses";
import { checkInState, latestCheckIn } from "./health";
import { quoteFor, type Quote } from "./herWords";
import type { SentenceId } from "./sentences";
import type { CallLog, FamilyDay, Gender, MedicineAnswer, Reminder } from "./types";

/** A day in the parent's time zone, as 2027-01-04. */
export type Day = string;
export type Days = [Day, ...Day[]];

export type ReasonKind =
  | "urgent"
  | "missed-dose"
  | "recurring"
  | "new-worry"
  | "visit"
  | "skipped-meal"
  | "low-mood"
  | "open-dose";

interface Said {
  title: string;
  /** The check-ins (or, for a visit, the appointment) this comes from. Oldest first. */
  days: Days;
  /** The first thing to say, one of the 25. Each is a question: none tells anyone to take or skip a medicine. */
  say: SentenceId;
  /** For a dose: the medicine that question is about. */
  tablet?: string;
  /** For a worry: what they said, where that was checked. */
  quotes?: Quote[];
}

/** A visit is still to come. Everything else was heard on a call, at a moment a talk can follow. */
export type Reason = Said & ({ kind: "visit" } | { kind: Exclude<ReasonKind, "visit">; heardAt: number });

export const MAX_REASONS = 3;
export const WEEK = 7;

export interface BriefInput {
  /** Newest first, as the API lists them. */
  logs: CallLog[];
  timeZone: string;
  gender?: Gender | null;
  /** From confirmed documents only. */
  reminders?: Reminder[];
  /** When the family says they talked with this parent. */
  talks?: FamilyDay[];
  now?: number;
}

/**
 * Whether the family has talked with them since something heard on `day` at `heardAt`. A talk
 * earlier the same day does not count: the news came after it.
 */
function talkedAfter(talks: FamilyDay[], day: Day, heardAt: number): boolean {
  return talks.some(
    (talk) => talk.day >= day && (talk.created_at ? Date.parse(talk.created_at) > heardAt : talk.day > day),
  );
}

export function talkedSince(reason: Reason, talks: FamilyDay[]): boolean {
  return reason.kind !== "visit" && talkedAfter(talks, reason.days.at(-1)!, reason.heardAt);
}

export type Level = "follow-up" | "watch" | "clear" | "unknown" | "stale" | "none";

export interface Brief {
  level: Level;
  reasons: Reason[];
  /** Something pleasant to ask about, when there is no reason to worry. */
  nice: string | null;
  /** That the latest try did not reach them, or that the news is old. */
  notes: string[];
}

// --- one day, from all of its calls -----------------------------------------

/** A worry in the note's own words, when it was heard, and what they said. */
interface Mention {
  words: string;
  at: number;
  quote: Quote | null;
}

/** How they felt or slept: the note's words, and its grade from 1 (very poor) to 5 where it gave one. */
interface Reading {
  words: string | null;
  grade: number | null;
  at: number;
}

interface DayFacts {
  day: Day;
  /** When the day's last completed call was made. */
  at: Date;
  eaten: string[];
  skipped: string[];
  skippedAt: number;
  mood: Reading | null;
  sleep: Reading | null;
  /** Worries and difficulties. */
  worries: Mention[];
  company: string | null;
  dishes: string[];
}

const MEALS = ["breakfast", "lunch", "dinner"] as const;
const said = (value: string | null | undefined) =>
  value && !/^(unknown|not mentioned|none|n\/a)?$/i.test(value.trim()) ? value.trim() : null;
const union = (first: string[], second: string[]) => [...first, ...second.filter((item) => !first.includes(item))];

function reading(words: string | null | undefined, grade: number | null | undefined, at: number): Reading | null {
  const graded = grade && Number.isInteger(grade) && grade >= 1 && grade <= 5 ? grade : null;
  return said(words) || graded ? { words: said(words), grade: graded, at } : null;
}

function factsOf(log: CallLog, day: Day): DayFacts {
  const at = Date.parse(log.created_at);
  return {
    day,
    at: new Date(at),
    eaten: MEALS.filter((meal) => log[`${meal}_items`]?.length),
    skipped: (log.skipped_meals ?? []).map((meal) => meal.toLowerCase()),
    skippedAt: at,
    mood: reading(log.mood, log.mood_score, at),
    sleep: reading(log.sleep, log.sleep_score, at),
    worries: union(log.concerns ?? [], log.mobility_issues ?? []).map((words) => ({ words, at, quote: quoteFor(log, words) })),
    company: said(log.social_isolation_check),
    dishes: MEALS.flatMap((meal) => log[`${meal}_items`] ?? []).filter((item) => item !== "eaten"),
  };
}

/** As the server puts two calls of a day together: newer answers win, and nothing is forgotten. */
function merge(older: DayFacts, log: CallLog): DayFacts {
  const newer = factsOf(log, older.day);
  // A worry said again was heard again, at the later call. What they were found to have said
  // about it earlier still stands where the later call found nothing.
  const again = older.worries.map((old) => {
    const now = newer.worries.find(({ words }) => words === old.words);
    if (!now) return old;
    return { ...now, quote: now.quote?.said || !old.quote?.said ? (now.quote ?? old.quote) : old.quote };
  });
  const news = newer.worries.filter(({ words }) => !older.worries.some((old) => old.words === words));
  return {
    day: older.day,
    at: newer.at,
    eaten: union(older.eaten, newer.eaten),
    skipped: union(older.skipped, newer.skipped),
    skippedAt: newer.skipped.length ? newer.skippedAt : older.skippedAt,
    mood: newer.mood ?? older.mood,
    sleep: newer.sleep ?? older.sleep,
    worries: [...again, ...news],
    company: newer.company ?? older.company,
    dishes: union(older.dishes, newer.dishes),
  };
}

/** Completed calls, one entry per day, newest day first. */
export function byDay(logs: CallLog[], timeZone: string): DayFacts[] {
  const days = new Map<Day, DayFacts>();
  const oldestFirst = logs
    .filter((log) => log.status === "completed")
    .toSorted((a, b) => Date.parse(a.created_at) - Date.parse(b.created_at));
  for (const log of oldestFirst) {
    const day = careDay(new Date(log.created_at), timeZone);
    const earlier = days.get(day);
    days.set(day, earlier ? merge(earlier, log) : factsOf(log, day));
  }
  return [...days.values()].reverse();
}

// --- words for a day ----------------------------------------------------------

const weekday = (day: Day) => new Intl.DateTimeFormat("en-IN", { weekday: "long", timeZone: "UTC" }).format(new Date(day));
const date = (day: Day) =>
  new Intl.DateTimeFormat("en-IN", { day: "numeric", month: "short", timeZone: "UTC" }).format(new Date(day));

/** "Today", "Yesterday", "Tuesday", or "20 Dec". */
export function dayName(day: Day, today: Day): string {
  const ago = daysBetween(day, today);
  if (ago === 0) return "Today";
  if (ago === 1) return "Yesterday";
  return ago > 1 && ago < WEEK ? weekday(day) : date(day);
}

// --- medicines ----------------------------------------------------------------

type Dose = MedicineAnswer["dose"];

interface Missed {
  name: string;
  dose: Dose;
  verb: "Forgot" | "Did not take" | "Missed";
  /** The check-in that said so, and when it was made. */
  saidOn: Day;
  heardAt: number;
  /** The day the dose was due. */
  dueOn: Day;
  /** Confirmed as taken before the meal, which changes the question. */
  beforeMeal: boolean;
}

/** Confirmed as taken before the meal, which changes the question. */
function isBeforeMeal(name: string, dose: Dose, reminders: Reminder[]): boolean {
  const slots = reminders
    .filter((r) => r.kind === "medicine" && r.title.toLowerCase() === name.toLowerCase())
    .flatMap((r) => r.slots);
  return slots.includes(`before_${dose}` as never) && !slots.includes(`after_${dose}` as never);
}

/** The doses a day's medicines say were not taken. `day` is the day they were due. */
function missedOn(day: Day, medicine: MedicineDay, reminders: Reminder[]): Missed[] {
  const place = (given: string, dose: Dose, verb: Missed["verb"], saidOn: Day, heardAt: number): Missed => {
    // A call saved with a blank name still says that something was missed.
    const name = given.trim() || "a medicine";
    return { name, dose, verb, saidOn, heardAt, dueOn: day, beforeMeal: isBeforeMeal(name, dose, reminders) };
  };

  const answered = medicine.answers
    .filter(({ answer }) => answer === "forgot it" || answer === "refused it")
    .map(({ name, dose, answer, saidOn, heardAt }) =>
      place(name, dose, answer === "forgot it" ? "Forgot" : "Did not take", saidOn, heardAt),
    );
  if (answered.length || medicine.status !== "missed") return answered;
  // A miss heard of without saying which dose: only that something was missed.
  const names = medicine.pending.length ? medicine.pending : ["a medicine"];
  return names.map((name) => place(name, "not said", "Missed", medicine.saidOn, medicine.heardAt));
}

function whenDue({ dose, dueOn }: Missed, today: Day): string {
  const ago = daysBetween(dueOn, today);
  const evening = dose === "dinner" || dose === "bedtime";
  if (ago === 0) {
    return { breakfast: "this morning", lunch: "this afternoon", dinner: "this evening", bedtime: "tonight", "not said": "today" }[dose];
  }
  if (ago === 1) {
    if (evening) return "last night";
    return { breakfast: "yesterday morning", lunch: "yesterday afternoon" }[dose as "breakfast"] ?? "yesterday";
  }
  return `on ${dayName(dueOn, today)}${evening ? " night" : ""}`;
}

const POSSESSIVE: Record<string, string> = { female: "her", male: "his" };
/** "her blood pressure tablet", but "Amlodipine". */
function theirs(name: string, gender: Gender | null | undefined): string {
  if (name === "a medicine" || name[0] !== name[0].toLowerCase()) return name;
  return `${POSSESSIVE[gender ?? ""] ?? "their"} ${name}`;
}

/** About the dose itself, which comes round every day. Old news gets the general question. */
function doseQuestion({ dose, beforeMeal }: Missed, stale: boolean): SentenceId {
  if (stale || dose === "not said") return "medicines";
  return dose === "bedtime" ? dose : `${dose}-${beforeMeal ? "before" : "after"}`;
}

const lowerFirst = (text: string) => text[0].toLowerCase() + text.slice(1);

/** The medicines of the seven days that end with `latest`, newest day first. */
type Medicines = [day: Day, medicine: MedicineDay][];

function missedReason(
  days: Medicines,
  latest: Day,
  today: Day,
  stale: boolean,
  { gender, reminders = [] }: BriefInput,
): Reason | null {
  const missed = days.flatMap(([day, medicine]) => missedOn(day, medicine, reminders));
  const daysMissed = new Set(missed.map(({ saidOn }) => saidOn));
  // One old miss is history, and shows in the week. A new or repeated one is worth a call.
  if (!daysMissed.has(latest) && daysMissed.size < 2) return null;

  const names = [...new Set(missed.map(({ name }) => name))];
  const said = (name: string) => {
    const mine = missed.filter((one) => one.name === name);
    const onDays = new Set(mine.map(({ dueOn }) => dueOn)).size; // the days it was missed, not the days it was said
    const what = `${mine[0].verb} ${theirs(name, gender)}`;
    return onDays > 1 ? `${what} on ${onDays} of the last ${WEEK} days` : `${what} ${whenDue(mine[0], today)}`;
  };
  return {
    kind: "missed-dose",
    title: names.map((name, index) => (index ? lowerFirst(said(name)) : said(name))).join("; "),
    days: [...daysMissed].toSorted() as Days,
    heardAt: Math.max(...missed.map(({ heardAt }) => heardAt)),
    say: doseQuestion(missed[0], stale),
    tablet: missed[0].name,
  };
}

const SUBJECT: Record<string, string> = { female: "she", male: "he" };

/**
 * Doses the family should hear of, though nothing says they were missed: asked about and not
 * answered, or still to be taken when last heard of. A gap is never good news.
 */
function openReason(days: Medicines, latest: Day, today: Day, { gender, reminders = [] }: BriefInput): Reason | null {
  const open = days.flatMap(([day, medicine]) => {
    const recent = (saidOn: Day) => saidOn === latest || daysBetween(day, latest) <= 1;
    const place = (name: string, dose: Dose, saidOn: Day, heardAt: number) => ({
      name: name.trim() || "a medicine",
      dose,
      dueOn: day,
      saidOn,
      heardAt,
      beforeMeal: isBeforeMeal(name, dose, reminders),
    });
    const doses = medicine.answers
      .filter(({ answer, saidOn }) => (answer === NO_ANSWER || answer === "not verified" || answer === LATER) && recent(saidOn))
      .map(({ name, dose, saidOn, heardAt }) => place(name, dose, saidOn, heardAt));
    if (doses.length || medicine.answers.length || medicine.status !== "pending" || !recent(medicine.saidOn)) return doses;
    // Heard of without saying which dose: only that something was still to be taken.
    const names = medicine.pending.length ? medicine.pending : ["a medicine"];
    return names.map((name) => place(name, "not said", medicine.saidOn, medicine.heardAt));
  });
  if (!open.length) return null;

  const named = open.map((one) => `${theirs(one.name, gender)} ${whenDue({ ...one, verb: "Missed" }, today)}`);
  return {
    kind: "open-dose",
    title: `We don't know if ${SUBJECT[gender ?? ""] ?? "they"} took ${[...new Set(named)].join(", or ")}`,
    days: [...new Set(open.map(({ saidOn }) => saidOn))].toSorted() as Days,
    heardAt: Math.max(...open.map(({ heardAt }) => heardAt)),
    say: doseQuestion({ ...open[0], verb: "Missed" }, false),
    tablet: open[0].name,
  };
}

// --- worries ------------------------------------------------------------------

export type Topic =
  | "chest"
  | "breathing"
  | "fall"
  | "dizziness"
  | "fever"
  | "head"
  | "knee"
  | "back"
  | "stomach"
  | "sleep"
  | "tired"
  | "sad";

// A fall, however it is put. "Fell ill", "hair fall" and a sugar reading that fell are not one.
const FALL = [
  String.raw`(?<!\b(?:hair|sugar|pressure|bp|level|levels|reading|count|temperature|fever|mood|weight|price|prices|tooth|teeth) (?:has |have |had |suddenly )?)`,
  String.raw`\b(?:fell|fall|falls|fallen|falling)\b`,
  String.raw`(?! (?:asleep|ill|sick|short|behind|out with|from \d|to \d|by \d|in (?:blood )?(?:sugar|pressure|temperature)))`,
  String.raw`|\bslipped\b(?! (?:(?:her|his|my|their|the) )?(?:mind|dis[ck]))`,
].join("");

// The first that matches names the worry, so the graver ones come first.
const TOPICS: [Topic, RegExp, label: string, ask: SentenceId][] = [
  ["chest", /\bchest\b/i, "Chest discomfort", "chest"],
  ["breathing", /breath|wheez|asthma/i, "Breathing trouble", "breathing"],
  ["fall", new RegExp(FALL, "i"), "A fall", "fall"],
  ["dizziness", /dizz|giddi|vertigo|light-?headed/i, "Dizziness", "dizziness"],
  ["fever", /\bfever/i, "Fever", "fever"],
  ["head", /head ?ache|migraine|head (pain|hurt)|pain in [\w ]*head\b/i, "Headache", "head"],
  ["knee", /\bknees?\b/i, "Knee pain", "knee"],
  ["back", /back ?ache|back pain|(lower|upper|my|her|his) back\b|back (is )?(hurt|sore|stiff)/i, "Back pain", "back"],
  ["stomach", /stomach|abdom|indigestion|acidity|constipat|diarrh|nausea|vomit|loose motion/i, "Stomach trouble", "stomach"],
  ["sleep", /\bsleep|\bslept\b|insomnia/i, "Trouble sleeping", "sleep"],
  ["tired", /tired|fatigue|weakness|exhaust/i, "Tiredness", "tired"],
  ["sad", /\bsad|lonel|low mood|feeling low|depress|upset|anxi/i, "Feeling low or lonely", "feeling"],
];

export function topicOf(worry: string): Topic | null {
  return TOPICS.find(([, pattern]) => pattern.test(worry))?.[0] ?? null;
}

/** Trouble getting about, which is added to the ache it goes with. */
const MOVING: [RegExp, what: string][] = [
  [/stairs?\b/i, "stairs are"],
  [/\bwalk|getting up|standing up/i, "walking is"],
];
const ACHES: Topic[] = ["knee", "back", "dizziness", "fall"];

// What the companion itself treats as an emergency, in the words a note puts it.
const HURTS = String.raw`(?:pain\w*|hurt\w*|ach(?:e|es|ing)|tight\w*|pressure|heav\w*|discomfort|burn\w*)`;
const URGENT = new RegExp(
  [
    String.raw`\bchest\b[^.,;]{0,20}?\b${HURTS}`,
    String.raw`\b${HURTS}[^.,;]{0,20}?\bchest\b`,
    "urgent follow-up",
    "low blood sugar",
    "severe dizziness",
    "heart attack",
    String.raw`(?:difficult\w*|trouble|problem\w*|hard|unable|not able|cannot|can't|could ?not|couldn't) (?:in |to |with )?breath\w*`,
    String.raw`breath(?:ing)? (?:difficult\w*|problem\w*|trouble|issue\w*)`,
    "breathless",
    String.raw`short(?:ness)? of breath`,
    "faint",
    "unconscious",
    "passed out",
    String.raw`black(?:ed|ing) out`,
    "collapsed",
    FALL,
    "heavy bleeding",
    String.raw`bleeding (?:heavily|a lot)`,
    String.raw`(?:vomit\w*|cough\w*(?: up)?|spit\w*) (?:of )?blood`,
    String.raw`blood in (?:(?:the|her|his) )?(?:vomit|stool|urine|sputum)`,
    String.raw`(?:weak|numb)\w* (?:on|in|down) (?:(?:the|her|his|my) )?(?:one|left|right) side`,
    String.raw`(?:one|left|right)[- ]sided? (?:weakness|numbness)`,
    "sudden weakness",
    String.raw`face [\w ]*droop`,
    "slurred",
    String.raw`\bstroke\b`,
    "suicid",
    String.raw`wants? to die`,
    String.raw`(?:not|n't) want to live`,
    String.raw`end (?:her|his|my|their) (?:own )?life`,
    String.raw`harm (?:her|him|them)self`,
  ].join("|"),
  "gi",
);
export const urgencyRules = { ...spec, urgent: URGENT.source };

type Span = [number, number];
type Assertion = "ASSERTED" | "DENIED" | "UNCERTAIN" | "NON_ASSERTED" | "UNKNOWN";
type Polarity = "affirmative" | "negative" | "unspecified";
type Evidence = {
  span: Span;
  subject: Span;
  role: "shared" | "object" | "event" | "unresolved";
  subjectPolarity: Polarity;
  reportPolarity: Polarity;
  assertion: Assertion;
  urgentCandidate: boolean;
};
type Member = {
  start: number; text: string; owner: string; noun: string; frame: string; tail: string;
  uncertainOwner: boolean; finiteHead: boolean; missingPredicate: boolean; question: boolean;
};
type Pattern = Exclude<keyof typeof spec, "bounds" | "decisions">;
const rx = Object.fromEntries(Object.entries(urgencyRules)
  .filter(([, value]) => typeof value === "string")
  .map(([key, value]) => [key, new RegExp(String(value), "i")])) as Record<Pattern, RegExp>;

function* parts(text: string, separator: RegExp): Generator<[number, string]> {
  let start = 0;
  for (const match of text.matchAll(new RegExp(separator, "gi"))) {
    yield [start, text.slice(start, match.index)];
    start = match.index + match[0].length;
  }
  yield [start, text.slice(start)];
}

function noun(words: string): boolean {
  if (rx.excludedHead.test(words) || !rx.nounGroup.test(words) || rx.event.test(words)) return false;
  if (rx.urgent.exec(words)?.[0] === words) return true;
  return words.split(/\s+/).every((w, i, tokens) => !rx.auxiliary.test(w) &&
    (!rx.change.test(w) || (i < tokens.length - 1 && rx.modifier.test(w))));
}

function readMember(offset: number, text: string): Member {
  let marker = rx.owner.exec(text);
  // Only negate the objects of a locally negated possession predicate.
  for (const verb of text.matchAll(new RegExp(rx.possession, "gi"))) {
    if (rx.negator.test(text.slice(0, verb.index))) {
      if (!marker || verb.index < marker.index) marker = verb;
      break;
    }
  }
  if (marker && (rx.urgent.test(text.slice(0, marker.index)) || rx.pain.test(text.slice(0, marker.index))
    || rx.excludedHead.test(text.slice(marker.index + marker[0].length)))) marker = null;
  const body = text.slice(marker ? marker.index + marker[0].length : 0).trimStart();
  // A leading finite predicate owns this member. A trailing auxiliary
  // can still be part of a passive report shared by the whole list.
  const head = rx.urgent.exec(body) ?? rx.pain.exec(body);
  const prefix = head ? body.slice(0, head.index) : body;
  const finiteHead = !!head && rx.finiteHead.test(prefix);
  // Retain modality from the whole predicate, even before a negative marker.
  const governing = text.slice(0, text.length - body.length + prefix.length);
  const question = rx.question.test(governing);
  const uncertainOwner = question || rx.doubt.test(governing);
  const missingPredicate = !!head && rx.subject.test(prefix) && !finiteHead && !rx.finite.test(head[0]);
  const match = rx.reportFrame.exec(body);
  const frame = match?.index && !rx.independent.test(body) ? match : null;
  return {
    finiteHead, uncertainOwner, missingPredicate, question,
    start: offset + text.length - body.length, text: body, owner: marker?.[0] ?? "",
    noun: (frame ? body.slice(0, frame.index) : body).trimEnd(),
    frame: frame?.[0] ?? "", tail: frame ? body.slice(frame.index + frame[0].length) : "",
  };
}

function newEvent(member: Member): boolean {
  if (member.finiteHead || rx.independent.test(member.text)) return true;
  const hit = rx.urgent.exec(member.noun);
  if (!hit) return false;
  const after = member.noun.slice(hit.index + hit[0].length).trim().split(/\s+/);
  const predicate = after.find(word => !rx.auxiliary.test(word)) ?? "";
  return rx.event.test(member.noun.slice(hit.index)) || rx.finite.test(hit[0]) || rx.change.test(predicate);
}

// A noun can own a finite predicate. A fragment cannot assert an event.
function nominalClause(member: Member): Member {
  if (member.owner || member.frame || member.finiteHead || rx.subject.test(member.text)) return member;
  const hit = rx.urgent.exec(member.noun) ?? rx.pain.exec(member.noun);
  if (!hit) return { ...member, uncertainOwner: member.uncertainOwner || !rx.finiteHead.test(member.text) };
  if (rx.event.test(hit[0]) || rx.finite.test(hit[0])) return member;
  const end = hit.index + hit[0].length;
  const subject = member.noun.slice(0, end);
  const tail = member.noun.slice(end).trim();
  const words = tail.split(/\s+/);
  const predicate = words.find(word => !rx.auxiliary.test(word)) ?? "";
  const finite = rx.finiteChange.test(predicate) || rx.finiteHead.exec(words[0])?.[0] === words[0];
  if (noun(subject) && finite && rx.change.test(predicate) && !rx.negation.test(tail)) return member;
  return { ...member, uncertainOwner: true };
}

// A coordinated object list is local to one predicate scope.
function* members(clause: string, offset: number) {
  for (const [boundary, scope] of parts(clause, rx.subordinator)) {
    for (const [relative, text] of parts(scope, rx.coordination)) {
      const pos = boundary + relative;
      let nested = boundary > 0 && relative === 0;
      let start = 0;
      if (rx.possession.test(text)) {
        let objectStart: number | undefined;
        const possession = new RegExp(rx.possession, "iy");
        for (const token of text.matchAll(/\S+/g)) {
          const at = token.index;
          possession.lastIndex = at;
          if (possession.test(text)) objectStart = at + token[0].length;
          if (objectStart === undefined || !rx.subject.test(token[0]) || !text.slice(objectStart, at).trim()) continue;
          const part = readMember(offset + pos + start, text.slice(start, at).trimEnd());
          yield { pos: pos + start, member: nested ? nominalClause(part) : part, nested };
          start = at;
          nested = true;
          objectStart = undefined;
        }
      }
      const part = readMember(offset + pos + start, text.slice(start));
      yield { pos: pos + start, member: nested ? nominalClause(part) : part, nested };
    }
  }
}

function* groups(clause: string, offset: number) {
  let group: Member[] = [];
  let end = 0;
  for (const { pos, member, nested } of members(clause, offset)) {
    if (nested && group.length) {
      if (group[0].question || (member.missingPredicate && !newEvent(member))) {
        member.uncertainOwner = true;
        member.question ||= group[0].question;
      }
      yield group;
      group = [];
    }
    const choice = rx.alternative.test(clause.slice(end, pos));
    const alternative = choice && !rx.subject.test(member.text);
    if (group[0]?.question && choice && (!alternative || member.owner || group.at(-1)?.frame)) {
      // The predicate can have its own subject inside a shared question.
      member.uncertainOwner = true;
      member.question = true;
    }
    end = member.start - offset + member.text.length;
    const previous = group.at(-1);
    if (previous && (member.owner || previous.frame
      || (newEvent(member) && !(alternative && group[0].uncertainOwner))
      || (!group[0].uncertainOwner && !noun(previous.noun)))) {
      yield group;
      group = [];
    }
    group.push(member);
  }
  if (group.length) yield group;
}

function resolve(group: Member[], index: number, hit: RegExpExecArray, urgentCandidate: boolean): Evidence {
  const first = group[0], last = group[group.length - 1], member = group[index];
  const end = member.start + hit.index + hit[0].length;
  const span: Span = [member.start + hit.index, end];
  if (!urgentCandidate && hit[0].toLowerCase() === "fell") {
    return { span, subject: span, role: "unresolved", subjectPolarity: "unspecified",
      reportPolarity: "unspecified", assertion: "NON_ASSERTED", urgentCandidate };
  }
  const before = member.text.slice(0, hit.index);
  const after = member.noun.slice(hit.index + hit[0].length).trim();
  const predicate = after.split(/\s+/).find(w => !rx.auxiliary.test(w)) ?? "";
  const change = rx.change.test(predicate);
  const event = rx.event.test(member.text.slice(hit.index)) || (urgentCandidate && rx.finite.test(hit[0]));
  const active = rx.activeDenial.test(first.owner);
  const object = active || rx.objectDenial.test(first.owner) || rx.possession.test(first.owner);
  const complement = rx.complement.exec(last.tail);
  const state = !!complement && rx.change.test(complement[1]);
  const negativeFrame = rx.negation.test(last.frame);
  // A complement alone cannot change an explicitly negative subject.
  const independent = !!index && (event || change || (object && member === last && state));
  let subject: Span = [first.start, Math.max(end, last.start + last.noun.length)];
  if (independent || change || event || group.length === 1) {
    const verb = rx.subjectVerb.exec(before);
    subject = [member.start + (verb ? verb.index + verb[0].length : 0), end];
  }
  if (!index && group.length > 1 && object && state) {
    const prior = group[group.length - 2];
    subject = [first.start, prior.start + prior.noun.length];
  }
  const reportPolarity = negativeFrame || (active && !independent) ? "negative" : last.frame ? "affirmative" : "unspecified";
  const negative = rx.denied.test(before) || (!!first.owner && !active && !independent);
  const doubt = first.uncertainOwner || rx.uncertain.test(before) || rx.doubt.test([after, last.frame, last.tail].join(" "));
  const outsideBounds = group.length > spec.bounds.members || last.start + last.noun.length - first.start > spec.bounds.subject
    || last.tail.length > spec.bounds.tail;
  const insideComplement = member === last && hit.index >= last.noun.length + last.frame.length;
  const unresolvedNegation = member.finiteHead && !rx.denied.test(before) && !negativeFrame && rx.negation.test(before);
  const unowned = negative && !rx.denied.test(before) && rx.possession.test(first.owner)
    && !noun(member.text.slice(0, hit.index + hit[0].length));
  const incomplete = !!(unowned || unresolvedNegation || (complement && !state && !insideComplement)
    || (index && member.missingPredicate)
    || (index && first.owner && after && !independent)
    || (change && rx.negation.test(after)));
  const facts: Record<string, boolean> = {
    doubt, outsideBounds, negativeReport: reportPolarity === "negative",
    negativeSubject: negative, incomplete,
    positive: independent || !!last.frame || !first.owner, unresolved: true,
  };
  const assertion = spec.decisions.find(([key]) => facts[key])![1] as Assertion;
  const role = rx.independent.test(before) ? "object"
    : independent || event || change || member.finiteHead ? "event" : object ? "object" : "shared";
  return {
    span, subject, role: assertion === "UNKNOWN" || assertion === "UNCERTAIN" ? "unresolved" : role,
    subjectPolarity: negative ? "negative" : !active || independent ? "affirmative" : "unspecified",
    reportPolarity, assertion, urgentCandidate,
  };
}

export function analyzeUrgency(text: string) {
  const evidence: Evidence[] = [];
  for (const [offset, clause] of parts(text, rx.boundary)) {
    for (const group of groups(clause, offset)) {
      group.forEach((member, index) => {
        const urgent = [...member.text.matchAll(URGENT)];
        const hits = urgent.map(hit => ({ hit, candidate: true }));
        for (const hit of member.text.matchAll(new RegExp(rx.pain, "gi"))) {
          if (!urgent.some(u => u.index <= hit.index && hit.index < u.index + u[0].length)) {
            hits.push({ hit, candidate: false });
          }
        }
        for (const { hit, candidate } of hits.sort((a, b) => a.hit.index - b.hit.index)) {
          evidence.push(resolve(group, index, hit, candidate));
        }
      });
    }
  }
  const denied = evidence.filter(e => e.assertion === "DENIED").map(e => e.span);
  const disposition = evidence.some(e => e.urgentCandidate && e.assertion === "ASSERTED") ? "URGENT"
    : evidence.some(e => ["UNCERTAIN", "UNKNOWN", "ASSERTED"].includes(e.assertion)) ? "FOLLOW_UP" : "NO_SIGNAL";
  return { evidence, denied, disposition };
}

export function isUrgent(worry: string): boolean {
  return analyzeUrgency(worry).disposition === "URGENT";
}

const sentence = (text: string) => {
  const trimmed = text.trim().replace(/[.\s]+$/, "");
  return trimmed ? trimmed[0].toUpperCase() + trimmed.slice(1) : trimmed;
};
const COUNTS = ["", "one", "two", "three", "four", "five", "six", "seven"];

interface Worry {
  topic: Topic | null;
  words: string;
  days: Set<Day>;
  /** The newest words for it. */
  latest: string;
  heardAt: number;
  /** Newest day first. */
  mentions: (Mention & { day: Day })[];
}

/** Once for each line, and once for each worry that no line says. */
function unique(quotes: Quote[]): Quote[] {
  const key = (quote: Quote) => (quote.said === null ? `not found: ${quote.worry}` : `${quote.asked ?? ""} ${quote.said}`);
  return [...new Map(quotes.map((quote) => [key(quote), quote])).values()];
}

/**
 * What they said about one worry, from mentions newest first: the lines of the newest day a line
 * was found on. Only where none ever was is it said that none was.
 */
function quotesOf(mentions: Worry["mentions"]): Quote[] {
  const checked = mentions.flatMap(({ quote, day }) => (quote ? [{ ...quote, day }] : []));
  const found = checked.filter((quote) => quote.said !== null);
  const from = found.length ? found : checked;
  return unique(from.filter(({ day }) => day === from[0].day)).slice(0, 2);
}

/** Worries of the week, grouped by topic, or by their own words when there is none. */
function worries(days: DayFacts[]): Worry[] {
  const groups = new Map<string, Worry>();
  for (const { day, worries: mentioned } of days) {
    for (const mention of mentioned) {
      const { words, at } = mention;
      const topic = topicOf(words);
      const key = topic ?? words.toLowerCase().replace(/[^\p{L}\p{N} ]/gu, "").trim();
      if (!key) continue;
      const group = groups.get(key) ?? { topic, words, days: new Set<Day>(), latest: words, heardAt: at, mentions: [] };
      group.mentions.push({ ...mention, day });
      group.days.add(day);
      group.heardAt = Math.max(group.heardAt, at);
      groups.set(key, group);
    }
  }
  return [...groups.values()];
}

/** How far back from `latest` a worry has been there without a break. */
function running(days: Set<Day>, latest: Day): number {
  let count = 0;
  while (days.has(addDays(latest, -count))) count += 1;
  return count;
}

function worryReasons(days: DayFacts[], latest: Day, stale: boolean) {
  const all = worries(days);
  const movingNow = MOVING.find(([pattern]) =>
    days.find(({ day }) => day === latest)?.worries.some(({ words }) => pattern.test(words)),
  );
  const movedBefore = movingNow && days.some(({ day, worries: w }) => day !== latest && w.some(({ words }) => movingNow[0].test(words)));
  // Trouble with stairs or walking rides on the ache it belongs to, where there is one.
  const ache = movingNow && all.find((worry) => worry.topic && ACHES.includes(worry.topic) && worry.days.size > 1);
  const isMoving = (worry: Worry) => !worry.topic && movingNow !== undefined && movingNow[0].test(worry.words);

  const recurring: Reason[] = [];
  const fresh: Reason[] = [];
  for (const worry of all) {
    if (ache && isMoving(worry)) continue;
    const [, , label, ask] = TOPICS.find(([topic]) => topic === worry.topic) ?? [null, null, null, "since-last" as const];
    const sorted = [...worry.days].toSorted() as Days;
    if (worry.days.size > 1) {
      const inARow = running(worry.days, latest);
      const name = label ?? sentence(worry.latest);
      let title =
        inARow === worry.days.size
          ? `${name}, ${COUNTS[inARow]} days running`
          : `${name} on ${worry.days.size} ${stale ? "days" : `of the last ${WEEK} days`}`;
      let say = ask;
      if (worry === ache) {
        title += `; ${movingNow![1]} ${movedBefore ? "still" : "now"} difficult`;
        if (worry.topic === "knee" && movingNow![1] === "stairs are") {
          say = "knee-stairs";
        }
      }
      // Trouble with stairs that rides on this ache is quoted with it.
      const riding = worry === ache ? all.filter(isMoving).flatMap(({ mentions }) => mentions) : [];
      const quotes = quotesOf([...worry.mentions, ...riding].toSorted((a, b) => b.day.localeCompare(a.day)));
      recurring.push({ kind: "recurring", title, days: sorted, heardAt: worry.heardAt, say, quotes });
    } else if (worry.days.has(latest)) {
      const quotes = quotesOf(worry.mentions);
      fresh.push({ kind: "new-worry", title: sentence(worry.latest), days: sorted, heardAt: worry.heardAt, say: ask, quotes });
    }
  }
  return { recurring: recurring.toSorted((a, b) => b.days.length - a.days.length), fresh };
}

// --- the card -----------------------------------------------------------------

// The note's field is as much about being alone as about company, so what is offered as nice has to
// say plainly that someone was with them, with nothing against it.
const TOGETHER = /\b(with|visit\w*|met|meet\w*|came|comes|coming|called|spoke|talked|chatted|joined|together)\b/i;
const SOMEONE =
  /\b(sister|brother|son|daughter|grand\w+|husband|wife|family|relatives?|friends?|neighbou?rs?|children|cousins?|nieces?|nephews?|visitors?|guests?)\b/i;
const AGAINST =
  /\b(no|not|never|nobody|none|without|lonel\w*|alone|isolat\w*|miss\w*|cancel\w*|worr\w*|argu\w*|quarrel\w*|fight\w*|fought|sick|ill|hospital|died|death|passed away|sad|upset|angry)\b|n't\b/i;
const isNiceCompany = (text: string) => TOGETHER.test(text) && SOMEONE.test(text) && !AGAINST.test(text);

function visitReason(reminders: Reminder[], today: Day): Reason | null {
  const visit = reminders
    .filter((r) => r.kind === "follow_up" && r.ends_on && daysBetween(today, r.ends_on) >= 0 && daysBetween(today, r.ends_on) <= 3)
    .toSorted((a, b) => a.ends_on!.localeCompare(b.ends_on!))[0];
  if (!visit) return null;
  const ahead = daysBetween(today, visit.ends_on!);
  const when = ["today", "tomorrow"][ahead] ?? `on ${weekday(visit.ends_on!)}`;
  return {
    kind: "visit",
    title: `A visit to the doctor ${when}${visit.title ? `: ${visit.title.replace(/[.\s]+$/, "")}` : ""}`,
    days: [visit.ends_on!],
    say: "visit",
  };
}

export function brief(input: BriefInput): Brief {
  const { logs, timeZone, reminders = [], now = Date.now() } = input;
  const today = careDay(new Date(now), timeZone);
  const checkIn = latestCheckIn(logs, now);
  const notes: string[] = [];
  const newest = logs[0];
  if (newest?.status === "failed" && newest.failure_reason === "not_answered") {
    notes.push("The latest check-in did not reach them.");
  }
  const visit = visitReason(reminders, today);
  if (!checkIn) {
    const reasons = visit ? [visit] : [];
    return { level: visit ? "watch" : "none", reasons, nice: null, notes };
  }

  const stale = checkIn.stale;
  if (stale) notes.push(`The last check-in was ${checkIn.daysAgo} days ago.`);
  const all = byDay(logs, timeZone);
  const latest = all[0];
  // The seven days that end with the newest check-in.
  const week = all.filter(({ day }) => daysBetween(day, latest.day) < WEEK);

  // Urgent words stay for the week, until the family has talked with them since. The newest day's
  // stay either way, marked as talked about.
  const talks = input.talks ?? [];
  const urgentNow = week
    .flatMap(({ day, worries: mentioned }) => mentioned.map((mention) => ({ ...mention, day })))
    .filter(({ words, day, at }) => isUrgent(words) && (day === latest.day || !talkedAfter(talks, day, at)));
  const urgentWords = [...new Map(urgentNow.map(({ words }) => [sentence(words).toLowerCase(), sentence(words)])).values()];
  // The week is newest first, so each worry's mentions are too.
  const urgentQuotes = unique(
    urgentWords.flatMap((title) => quotesOf(urgentNow.filter(({ words }) => sentence(words).toLowerCase() === title.toLowerCase()))),
  );
  const urgent: Reason | null = urgentNow.length
    ? {
        kind: "urgent",
        title: urgentWords.join("; "),
        days: [...new Set(urgentNow.map(({ day }) => day))].toSorted() as Days,
        heardAt: Math.max(...urgentNow.map(({ at }) => at)),
        say: "all-right",
        quotes: urgentQuotes,
      }
    : null;
  const medicines: Medicines = [...medicineDays(logs, timeZone)]
    .filter(([day]) => daysBetween(day, latest.day) >= 0 && daysBetween(day, latest.day) < WEEK)
    .toSorted(([a], [b]) => b.localeCompare(a));
  const { recurring, fresh } = worryReasons(week, latest.day, stale);
  // What was said about today's meals and mood is no longer a question a few days later.
  const skipped: Reason | null =
    !stale && latest.skipped.length
      ? {
          kind: "skipped-meal",
          title: `Skipped ${latest.skipped.join(" and ")}`,
          days: [latest.day],
          heardAt: latest.skippedAt,
          say: "eaten",
        }
      : null;
  const low: Reason | null =
    !stale && latest.mood?.grade && latest.mood.grade <= 2 && !latest.worries.some(({ words }) => topicOf(words) === "sad")
      ? { kind: "low-mood", title: "Sounded low", days: [latest.day], heardAt: latest.mood.at, say: "feeling" }
      : null;

  const reasons = [
    urgent,
    missedReason(medicines, latest.day, today, stale, input),
    ...recurring,
    ...fresh.filter((reason) => !urgentWords.includes(reason.title)),
    visit,
    // Old news is not asked about dose by dose: the card already says that it is old.
    stale ? null : openReason(medicines, latest.day, today, input),
    skipped,
    low,
  ]
    .filter((reason): reason is Reason => reason !== null)
    .slice(0, MAX_REASONS);

  const flagged = checkInState(checkIn.log);
  let level: Level = flagged.level;
  // A dose nobody knows about is no alarm, but it is not "nothing worrying" either.
  const onlyGaps = reasons.length > 0 && reasons.every(({ kind }) => kind === "open-dose");
  if (urgent) level = "follow-up";
  else if (onlyGaps && level === "clear") level = "unknown";
  else if (!onlyGaps && reasons.length && (level === "clear" || level === "unknown")) level = "watch";
  else if (stale && !reasons.length) level = "stale";
  // A flag is never left unexplained, and old good news is not passed off as today's.
  if (!reasons.length) {
    if (flagged.level === "follow-up" || flagged.level === "watch") notes.push(flagged.message);
    else if (stale) {
      notes.push(
        flagged.level === "clear" ? "Nothing worrying was mentioned in it." : "Not enough was said in it to tell how they were.",
      );
    }
  }

  let nice: string | null = null;
  if (!reasons.length && !stale && level === "clear") {
    if (latest.company && isNiceCompany(latest.company)) nice = sentence(latest.company);
    else if (latest.dishes[0]) nice = `The ${latest.dishes[0]}`;
  }
  return { level, reasons, nice, notes };
}

// --- the week -----------------------------------------------------------------

/** "plain" is something said that nothing graded: neither good news nor bad. */
export type CellState = "good" | "watch" | "bad" | "plain" | "gap";
export interface Cell {
  state: CellState;
  text: string;
}

export interface DayView {
  day: Day;
  call: "answered" | "no answer" | "no call";
  mood: Cell;
  meals: Cell;
  medicines: Cell;
  sleep: Cell;
}

const gap = (text: string): Cell => ({ state: "gap", text });
/** Asked about, and not all answered: a gap, but not one nobody asked about. */
const UNVERIFIED = "asked, not verified";
const NOT_KNOWN = "not known";
export const askedAbout = ({ state, text }: Cell) => state !== "gap" || text === NOT_KNOWN || text === UNVERIFIED;

const MOOD_GRADES = ["very low", "low", "okay", "good", "very good"];
const SLEEP_GRADES = ["very poor", "poor", "okay", "well", "very well"];

/** Coloured by the note's own grade, never by guessing from its words. */
function gradedCell(said: Reading | null, names: string[]): Cell {
  if (!said) return gap("not asked");
  const { grade, words } = said;
  if (grade === null) return { state: "plain", text: words! };
  return { state: grade <= 2 ? "watch" : grade === 3 ? "plain" : "good", text: names[grade - 1] };
}

function mealsCell({ eaten, skipped }: DayFacts): Cell {
  if (skipped.length) return { state: "watch", text: `skipped ${skipped.join(", ")}` };
  if (!eaten.length) return gap("not asked");
  return { state: "good", text: eaten.length === 1 ? "1 meal" : `${eaten.length} meals` };
}

const MEDICINE_CELLS: Record<string, Cell> = {
  taken: { state: "good", text: "reported taken (unverified)" },
  missed: { state: "bad", text: "missed" },
  partial: { state: "watch", text: "partly taken (unverified)" },
  pending: { state: "watch", text: "not yet" },
};

/** The last seven days up to today, oldest first. */
export function weekOf({ logs, timeZone, now = Date.now() }: BriefInput): DayView[] {
  const today = careDay(new Date(now), timeZone);
  const facts = new Map(byDay(logs, timeZone).map((day) => [day.day, day]));
  const medicines = medicineDays(logs, timeZone);
  const unanswered = new Set(
    logs
      .filter((log) => log.status === "failed" && log.failure_reason === "not_answered")
      .map((log) => careDay(new Date(log.created_at), timeZone)),
  );
  return Array.from({ length: WEEK }, (_, index) => {
    const day = addDays(today, index - (WEEK - 1));
    const known = facts.get(day);
    // A later call can tell of a day's dose, also of a day nobody was called.
    const medicine = medicines.get(day);
    const asked = medicine?.answers.some(({ answer }) => answer === NO_ANSWER);
    const responded = medicine?.answers.some(({ answer }) => answer === "not verified");
    const dose = medicine && (MEDICINE_CELLS[medicine.status] ?? (responded ? gap(UNVERIFIED) : asked ? gap(NOT_KNOWN) : undefined));
    if (!known) {
      const call = unanswered.has(day) ? "no answer" : "no call";
      const empty = gap(call);
      return { day, call, mood: empty, meals: empty, medicines: dose ?? empty, sleep: empty };
    }
    return {
      day,
      call: "answered",
      mood: gradedCell(known.mood, MOOD_GRADES),
      meals: mealsCell(known),
      medicines: dose ?? gap("not asked"),
      sleep: gradedCell(known.sleep, SLEEP_GRADES),
    };
  });
}

/** "Taken on 3 of the 4 days we asked": never a bare percentage, and unasked days are left out. */
export function medicineSummary(week: DayView[]): string {
  const asked = week.filter(({ medicines }) => medicines.state !== "gap");
  const taken = asked.filter(({ medicines }) => medicines.state === "good").length;
  // A day that was asked about and is not known is neither counted nor passed off as not asked.
  const unsure = week.filter(({ medicines }) => [NOT_KNOWN, UNVERIFIED].includes(medicines.text)).length;
  const also = unsure ? ` Not known on ${unsure === 1 ? "one day" : `${unsure} days`}.` : "";
  if (!asked.length) return unsure ? also.trim() : "Not asked about medicines on any of these days.";
  if (asked.length === 1) {
    const partial = asked[0].medicines.text === MEDICINE_CELLS.partial.text;
    const report = taken ? "Reported taken (unverified)" : partial ? "Reported partly taken (unverified)" : "Not fully taken";
    return `${report} on the one day ${unsure ? "we know of" : "we asked"}.${also}`;
  }
  return `Reported taken (unverified) on ${taken} of the ${asked.length} days ${unsure ? "we know of" : "we asked"}.${also}`;
}

/** Days the family rang this week, against their aim. Doing more than the aim is not "5 of 3". */
export function weeklyCount(days: number, goal: number): string {
  const talked = `You talked on ${days} ${days === 1 ? "day" : "days"} this week.`;
  return `${talked} Your aim is ${goal}${days >= goal ? ": done" : `, with ${goal - days} to go`}.`;
}
