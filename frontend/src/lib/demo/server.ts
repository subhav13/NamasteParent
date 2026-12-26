/**
 * Answers the dashboard's requests in the demo, from recorded data and without a server.
 *
 * The people are invented. Everything they and the companion say, and every note and translation,
 * was recorded from real calls with Sarvam by scripts/check_calls_live.py. The prescription was
 * drawn and read by scripts/check_documents_live.py. What the app makes of each call (meals,
 * scores) is worked out again by its own rules: scripts/rebuild_demo.py.
 */

import { medicineDays } from "../doses";
import { DEFAULT_TIME_ZONE, zonedDay, zonedParts, zonedTimeToUtc } from "../schedule";
import type { SentenceId } from "../sentences";
import type {
  AskedAloud,
  CallLog,
  CareDocument,
  DocumentConfirmation,
  DocumentKind,
  DocumentDraft,
  FamilyCalls,
  FamilyQuestion,
  MedicineAnswer,
  NoteTranslation,
  Parent,
  Profile,
  TrendPoint,
} from "../types";
import { demoNow } from "./clock";
import recorded from "./data.json";
import exhibit from "./dictate.json";
import { addDays, fitsRecording, remindersFrom } from "./fits";

/** An answer of a recorded call: the demo's calls move with the day, so its dose's day is relative. */
type RecordedAnswer = Omit<MedicineAnswer, "day"> & { days_before: number };

interface RecordedCall {
  key: string;
  days_ago: number;
  at: string;
  transcript: string;
  log: Omit<CallLog, "id" | "created_at" | "medicine_answers"> & { medicine_answers?: RecordedAnswer[] };
  trend: Omit<TrendPoint, "date"> | null;
  translations: Record<string, Omit<NoteTranslation, "language">>;
  /** A call about a document, shown once the visitor has confirmed that document. */
  needs?: DocumentKind;
  /** Why an answer in this recording was added by hand. */
  marked_by_hand?: string;
  /** Who chose the lines quoted under the note's worries. */
  evidence_by?: string;
  family_line_by?: string;
  captions?: { english: string[]; spans: number[][] };
  /** A turn of the companion's that is one of the card's first sentences, naming this tablet. */
  asked?: { say: SentenceId; tablet: string; turn: number; latin?: string };
}

interface RecordedPerson extends Partial<Parent> {
  id: string;
  name: string;
  phone_number: string;
  language: string;
  daily_call_time: string;
  calls: RecordedCall[];
  document?: { draft: DocumentDraft; picture: string };
}

export const PEOPLE = recorded.people as unknown as RecordedPerson[];
/** Until the model is run on them, a person chose the lines quoted in the demo, and it says so. */
export const QUOTES_BY_HAND = PEOPLE.some(({ calls }) =>
  calls.some(({ evidence_by, family_line_by }) => evidence_by === "hand" || family_line_by === "hand"),
);

export const NOT_IN_DEMO = "This is a demo, so nobody is called and nothing is changed. Run your own copy to do this.";

const profile: Profile = {
  id: "demo",
  name: "Demo visitor",
  email: "demo@example.com",
  phone_number: null,
  age: null,
  gender: null,
  reading_language: "en-IN",
};

/**
 * The calls that have happened, as far as this visitor's story has got: newest first. A call about
 * a document is one of them once what was confirmed fits it.
 */
function happened(person: RecordedPerson, now: Date): RecordedCall[] {
  const confirmed = (kind: DocumentKind) =>
    documents.get(person.id)?.find((document) => document.kind === kind && document.status === "confirmed");
  return person.calls.filter((call) => {
    if (!call.needs) return true;
    const document = confirmed(call.needs);
    return Boolean(document) && fitsRecording(document!.reminders, callTime(person, call, now));
  });
}

/** A recorded call as its note was written, whether or not the visitor's story has got to it. */
export function recordedLog(key: string): CallLog {
  for (const person of PEOPLE) {
    const call = person.calls.find((candidate) => candidate.key === key);
    if (call) return toLog(person, call, demoNow());
  }
  throw new Error(`The demo has no recording called ${key}.`);
}

/** The call before the one about the document: the day the visitor's confirmation is dated to. */
function dayBefore(person: RecordedPerson, now: Date): Date {
  const call = person.calls.find((candidate) => !candidate.needs)!;
  return callTime(person, call, now);
}

/** Calls are always recent. Before today's call time, the latest one was yesterday. */
export function callTime(person: RecordedPerson, call: RecordedCall, now: Date): Date {
  const today = zonedParts(now, DEFAULT_TIME_ZONE);
  const at = (value: string, daysAgo: number) => {
    const [hour, minute] = value.split(":").map(Number);
    return zonedTimeToUtc({ ...today, day: today.day - daysAgo, hour, minute }, DEFAULT_TIME_ZONE);
  };
  const early = at(person.calls[0].at, 0) > now ? 1 : 0;
  return at(call.at, call.days_ago + early);
}

function translated(call: RecordedCall, language: string): NoteTranslation | null {
  return language === "en-IN" ? null : { language, ...call.translations[language] };
}

function toLog(person: RecordedPerson, call: RecordedCall, now: Date): CallLog {
  const at = callTime(person, call, now);
  const calledOn = zonedDay(at, DEFAULT_TIME_ZONE);
  return {
    ...call.log,
    medicine_answers: call.log.medicine_answers?.map(({ days_before, ...answer }) => ({
      ...answer,
      day: addDays(calledOn, -days_before),
    })),
    id: call.key,
    created_at: at.toISOString(),
    transcript: call.transcript,
    recording_url: call.days_ago === 0 ? `/demo/${call.key}.m4a` : null,
    translation: translated(call, profile.reading_language),
    marked_by_hand: call.marked_by_hand,
    // A recording has our English, turn by turn, which helps a visitor who cannot read the quote.
    evidence: call.log.evidence?.map((entry) => ({
      ...entry,
      english: entry.line === null ? undefined : call.captions?.english[entry.line],
    })),
    evidence_by: call.evidence_by,
    family_line: call.log.family_line && {
      ...call.log.family_line,
      english: call.captions?.english[call.log.family_line.line] ?? call.log.family_line.english,
    },
    family_line_by: call.family_line_by,
    asked: askedAloud(call),
  };
}

const SPOKE = "Assistant: ";

/** The stretch of the recording where the companion says it, read from the transcript and its captions. */
function askedAloud({ asked, captions, transcript, key }: RecordedCall): AskedAloud | undefined {
  if (!asked || !captions) return undefined;
  const { say, tablet, turn, latin } = asked;
  const [from, to] = captions.spans[turn];
  const text = transcript.split("\n")[turn].slice(SPOKE.length);
  return { say, tablet, text, english: captions.english[turn], src: `/demo/${key}.m4a`, from, to, ...(latin && { latin }) };
}

/** As the server works it out: a confirmed medicine that is running today. */
function medicinesConfirmed(parentId: string, now: Date): boolean {
  const today = zonedDay(now, DEFAULT_TIME_ZONE);
  return (documents.get(parentId) ?? []).some(
    ({ status, reminders }) =>
      status === "confirmed" &&
      reminders.some(
        ({ kind, starts_on, ends_on }) => kind === "medicine" && starts_on <= today && (!ends_on || today <= ends_on),
      ),
  );
}

function toParent(recordedPerson: RecordedPerson, now: Date): Parent {
  const latest = toLog(recordedPerson, happened(recordedPerson, now)[0], now);
  const person: Partial<RecordedPerson> = { ...recordedPerson };
  delete person.calls;
  delete person.document;
  return {
    takes_medications: true,
    medicines_confirmed: medicinesConfirmed(recordedPerson.id, now),
    timezone: DEFAULT_TIME_ZONE,
    ...(person as Omit<RecordedPerson, "calls" | "document">),
    weekly_call_goal: WEEKLY_GOAL,
    call_logs: [{ ...latest, extracted_data: { mood: latest.mood } }],
  };
}

const SCORES: Record<string, number> = { taken: 1, partial: 0.5, missed: 0 };

function toTrends(person: RecordedPerson, now: Date): TrendPoint[] {
  const calls = happened(person, now);
  // Each answer counts on the day of its dose, as in the server's rows.
  const medicines = medicineDays(calls.map((call) => toLog(person, call, now)), DEFAULT_TIME_ZONE);
  return calls
    .flatMap((call) => {
      if (!call.trend) return [];
      const { year, month, day } = zonedParts(callTime(person, call, now), DEFAULT_TIME_ZONE);
      const date = new Date(Date.UTC(year, month - 1, day)).toISOString().slice(0, 10);
      return [{ date, ...call.trend, medication_score: SCORES[medicines.get(date)?.status ?? ""] ?? null }];
    })
    .reverse();
}

const WEEKLY_GOAL = 3;
/** Part of the invented story: how many days ago the family last rang, where they did. */
const RANG_DAYS_AGO: Record<string, number> = { sunita: 3, meenakshi: 2 };
/** Each day rung, and when that was said. */
const familyDays = new Map<string, Map<string, string>>();

/** The days this visitor's family has rung, starting from the story's. */
function rang(parentId: string, now: Date): Map<string, string> {
  let days = familyDays.get(parentId);
  if (!days) {
    days = new Map();
    const ago = RANG_DAYS_AGO[parentId];
    if (ago !== undefined) {
      const day = addDays(zonedDay(now, DEFAULT_TIME_ZONE), -ago);
      const [year, month, date] = day.split("-").map(Number);
      // In the evening, after that day's check-in.
      days.set(day, zonedTimeToUtc({ year, month, day: date, hour: 19, minute: 0 }, DEFAULT_TIME_ZONE).toISOString());
    }
    familyDays.set(parentId, days);
  }
  return days;
}

function familyCalls(change?: (days: Map<string, string>, day: string) => void): Handler {
  return ([id, day]) => {
    if (!PEOPLE.some((person) => person.id === id)) return refuse("Parent not found.", 404);
    const days = rang(id, demoNow());
    change?.(days, day);
    const list = [...days].map(([on, created_at]) => ({ day: on, created_at })).toSorted((a, b) => a.day.localeCompare(b.day));
    return json({ goal: WEEKLY_GOAL, days: list } satisfies FamilyCalls);
  };
}

/** The sample questions of one person, on her next call. Written by us, and labelled where shown. */
const questions = new Map<string, FamilyQuestion[]>([
  [
    exhibit.person,
    exhibit.kept.map((text, index) => ({
      id: `sample-question-${index + 1}`,
      text,
      language: "en-IN",
      status: "waiting",
      unanswered: 0,
      unchecked: 0,
      unreached: 0,
      call_id: null,
      answer: null,
      answer_to: null,
      created_at: new Date(demoNow().getTime() - 60 * 60 * 1000).toISOString(),
      next: true,
      refused: null,
    })),
  ],
]);

/** What the visitor has confirmed or removed, until the page reloads. */
const documents = new Map<string, CareDocument[]>(
  PEOPLE.map((person) => [
    person.id,
    person.document
      ? [
          {
            id: `${person.id}-prescription`,
            kind: "prescription",
            status: "review",
            created_at: dayBefore(person, demoNow()).toISOString(),
            reminders: [],
            ...person.document,
          },
        ]
      : [],
  ]),
);

const json = (body: unknown, status = 200) => Response.json(body, { status });
const refuse = (detail: string, status = 400) => json({ detail }, status);

type Handler = (parts: string[], body: Record<string, string>) => Response | Promise<Response>;

function withDocument(answer: (document: CareDocument, body: unknown, parentId: string) => Response): Handler {
  return ([parentId, id], body) => {
    const document = documents.get(parentId)?.find((candidate) => candidate.id === id);
    return document ? answer(document, body, parentId) : refuse("Prescription not found.", 404);
  };
}

function withPerson(answer: (person: RecordedPerson) => unknown): Handler {
  return ([id]) => {
    const person = PEOPLE.find((candidate) => candidate.id === id);
    return person ? json(answer(person)) : refuse("Parent not found.", 404);
  };
}

const notInDemo: Handler = () => refuse(NOT_IN_DEMO);

const ROUTES: [method: string, path: RegExp, handler: Handler][] = [
  ["GET", /^\/user\/profile$/, () => json(profile)],
  [
    "PATCH",
    /^\/user\/profile$/,
    (_, changes) => json(Object.assign(profile, changes)),
  ],
  ["DELETE", /^\/user\/account$/, notInDemo],
  ["GET", /^\/parents$/, () => json(PEOPLE.map((person) => toParent(person, demoNow())))],
  ["POST", /^\/parents$/, notInDemo],
  ["PUT", /^\/parents\/([^/]+)$/, notInDemo],
  ["DELETE", /^\/parents\/([^/]+)$/, notInDemo],
  ["POST", /^\/parents\/([^/]+)\/(?:un)?pause$/, notInDemo],
  [
    "GET",
    /^\/parents\/([^/]+)\/logs$/,
    withPerson((person) => {
      const now = demoNow();
      return happened(person, now).map((call) => toLog(person, call, now));
    }),
  ],
  ["GET", /^\/parents\/([^/]+)\/trends$/, withPerson((person) => toTrends(person, demoNow()))],
  [
    "POST",
    /^\/parents\/([^/]+)\/logs\/([^/]+)\/translation$/,
    ([, key], { language }) => {
      const call = PEOPLE.flatMap((person) => person.calls).find((candidate) => candidate.key === key);
      return call ? json({ language, ...call.translations[language] }) : refuse("Call log not found.", 404);
    },
  ],
  // The one real request: a sound file that is served with the dashboard itself.
  ["GET", /^\/parents\/([^/]+)\/recordings\/([^/]+)$/, ([, key]) => fetch(`/demo/${key}.m4a`)],
  ["DELETE", /^\/parents\/([^/]+)\/recordings\/([^/]+)$/, notInDemo],
  // The demo's sentences are already in the table it shares with the app, so it asks for none.
  ["POST", /^\/translate$/, notInDemo],
  ["POST", /^\/speech$/, notInDemo],
  ["POST", /^\/transliterate$/, notInDemo],
  ["GET", /^\/parents\/([^/]+)\/prescriptions$/, ([id]) => json(documents.get(id) ?? [])],
  ["POST", /^\/parents\/([^/]+)\/prescriptions$/, notInDemo],
  ["GET", /^\/parents\/([^/]+)\/prescriptions\/([^/]+)$/, withDocument((document) => json(document))],
  [
    "PUT",
    /^\/parents\/([^/]+)\/prescriptions\/([^/]+)\/confirm$/,
    withDocument((document, body, parentId) => {
      // Dated to yesterday's call, so that the next one asks about last night's dose too.
      const person = PEOPLE.find((candidate) => candidate.id === parentId)!;
      const starts_on = zonedDay(dayBefore(person, demoNow()), DEFAULT_TIME_ZONE);
      const reminders = remindersFrom(body as DocumentConfirmation, starts_on);
      return json(Object.assign(document, { status: "confirmed", reminders }));
    }),
  ],
  [
    "DELETE",
    /^\/parents\/([^/]+)\/prescriptions\/([^/]+)$/,
    withDocument((removed, _, parentId) => {
      documents.set(parentId, documents.get(parentId)!.filter((document) => document !== removed));
      return new Response(null, { status: 204 });
    }),
  ],
  ["GET", /^\/parents\/([^/]+)\/family-calls$/, familyCalls()],
  ["PUT", /^\/parents\/([^/]+)\/family-calls\/([^/]+)$/, familyCalls((days, day) => void days.set(day, demoNow().toISOString()))],
  ["DELETE", /^\/parents\/([^/]+)\/family-calls\/([^/]+)$/, familyCalls((days, day) => void days.delete(day))],
  ["GET", /^\/parents\/([^/]+)\/questions$/, ([id]) => json(questions.get(id) ?? [])],
  // The demo has no gate and no Dictate, so it takes no question of the visitor's.
  ["POST", /^\/parents\/([^/]+)\/questions(?:\/note)?$/, notInDemo],
  [
    "DELETE",
    /^\/parents\/([^/]+)\/questions\/([^/]+)$/,
    ([parentId, id]) => {
      questions.set(parentId, (questions.get(parentId) ?? []).filter((question) => question.id !== id));
      return new Response(null, { status: 204 });
    },
  ],
  ["POST", /^\/calls\/trigger\/([^/]+)$/, notInDemo],
];

/** Stands in for `fetch`. A path nobody thought of fails, rather than reaching a server. */
export async function demoFetch(input: string, init: RequestInit = {}): Promise<Response> {
  const method = init.method ?? "GET";
  const path = input.slice(input.indexOf("/api/") + 4).split("?")[0];
  for (const [wanted, pattern, handler] of ROUTES) {
    const match = wanted === method ? pattern.exec(path) : null;
    if (match) {
      const body = typeof init.body === "string" ? JSON.parse(init.body) : {};
      return handler(match.slice(1).map(decodeURIComponent), body);
    }
  }
  return refuse(`The demo has no answer for ${method} ${path}.`, 501);
}
