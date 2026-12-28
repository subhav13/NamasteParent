import type { SentenceId } from "./sentences";

export type CallStatus = "pending" | "in-progress" | "processing" | "completed" | "failed";

export interface DynamicReschedule {
  rescheduled_at?: string;
  scheduled_for?: string;
  delay_minutes?: number;
  reason?: string;
}

/** A check-in's summary and worries in another language. */
export interface NoteTranslation {
  language: string;
  summary: string;
  concerns: string[];
}

/** The latest call row embedded in each parent from GET /api/parents. */
export interface LatestCall {
  id: string;
  created_at: string;
  status: CallStatus;
  summary?: string | null;
  failure_reason?: string | null;
  extracted_data?: {
    mood?: string | null;
    dynamic_reschedule?: DynamicReschedule | null;
  } | null;
  translation?: NoteTranslation | null;
}

export interface Parent {
  id: string;
  name: string;
  phone_number: string;
  child_name?: string | null;
  medical_context?: string | null;
  takes_medications: boolean;
  gender?: Gender | null;
  /** On how many days a week the family means to ring. */
  weekly_call_goal?: number;
  /** A medicine confirmed from a prescription is running. Worked out by the server. */
  medicines_confirmed: boolean;
  daily_call_time: string;
  timezone?: string | null;
  language: string;
  paused_until?: string | null;
  next_call_at?: string | null;
  ad_hoc_calls_remaining?: number | null;
  call_logs?: LatestCall[];
}

/** What a parent said about one dose: a medicine, a meal and a day. */
export interface MedicineAnswer {
  name: string;
  dose: "breakfast" | "lunch" | "dinner" | "bedtime" | "not said";
  /**
   * "no answer": a call had to ask about this dose and did not hear of it. "due later": spoken of
   * before its time, so it says nothing of the day yet.
   */
  answer: "took it" | "forgot it" | "will take it later" | "refused it" | "not verified" | "no answer" | "due later";
  /** The day the dose was due, as 2027-01-04. The server gives it. */
  day?: string | null;
}

export interface CallLog {
  id: string;
  created_at: string;
  status: CallStatus;
  is_ad_hoc?: boolean;
  attempt_count?: number;
  transcript?: string | null;
  summary?: string | null;
  failure_reason?: string | null;
  recording_url?: string | null;
  mood?: string | null;
  /** The note's own grades, 1 (very poor) to 5. 0 or missing: not graded. */
  mood_score?: number | null;
  sleep_score?: number | null;
  medicine_status?: string | null;
  medicines_taken?: string[];
  medicines_pending?: string[];
  medicine_answers?: MedicineAnswer[];
  breakfast_items?: string[];
  lunch_items?: string[];
  dinner_items?: string[];
  snacks_items?: string[];
  skipped_meals?: string[];
  sleep?: string | null;
  concerns?: string[];
  mobility_issues?: string[];
  /** A worry with no entry was not checked. */
  evidence?: NoteEvidence[];
  /** The check is still running. */
  evidence_pending?: boolean;
  /** Only the demo sends this: "hand", or the model that chose the lines. */
  evidence_by?: string | null;
  /** The line of theirs their family would want to hear, where a check found one. */
  family_line?: FamilyLine | null;
  /** Only the demo sends this: who chose that line. */
  family_line_by?: string | null;
  /** Only the demo sends this: a first sentence the companion says in this call's recording. */
  asked?: AskedAloud | null;
  social_isolation_check?: string | null;
  vitality_score?: number | null;
  dynamic_reschedule?: DynamicReschedule | null;
  translation?: NoteTranslation | null;
  /** Only the demo sends this: why an answer in the recording was added by hand. */
  marked_by_hand?: string | null;
}

/** A question of the family's own for the next call. */
export interface FamilyQuestion {
  id: string;
  text: string;
  language: string;
  status: "waiting" | "had" | "answered" | "returned";
  /** Calls on which Asha put it and no answer was found, calls nobody checked, and calls that
   * never got to it. */
  unanswered: number;
  unchecked: number;
  unreached: number;
  call_id: string | null;
  /** A line of the transcript, never a summary, and what it answered. */
  answer: string | null;
  answer_to: string | null;
  created_at: string;
  /** On the list for the next call. */
  next: boolean;
  /** Why a waiting one will not be asked after all. */
  refused: string | null;
}

/** What Dictate made of a voice note, to check before anything is kept. */
export interface HeardNote {
  transcript: string;
  text: string;
  changed: { heard: string; wrote: string }[];
  questions: string[];
  refused: string | null;
}

/** A line number in the transcript. The words are always read from there. */
export interface FamilyLine {
  line: number;
  /** Only the demo sends these. */
  english?: string;
  latin?: string;
}

/** The companion's own question about a medicine, as a stretch of a recording. */
export interface AskedAloud {
  say: SentenceId;
  tablet: string;
  text: string;
  english: string;
  latin?: string;
  src: string;
  from: number;
  to: number;
}

/** Where in the call's transcript the parent said a worry of the note. */
export interface NoteEvidence {
  concern: string;
  /** Counted from 0, always a line of the parent's. Null: not found in their words. */
  line: number | null;
  /** Only the demo sends this: our own English for that line. */
  english?: string;
  /** Only the demo sends this: the line in English letters. */
  latin?: string;
}

/** A day the family talked with a parent, and when they last said so. */
export interface FamilyDay {
  day: string;
  created_at?: string | null;
}

/** The days the family says they talked with a parent, oldest first, and how many a week they aim for. */
export interface FamilyCalls {
  goal: number;
  days: FamilyDay[];
}

export interface TrendPoint {
  date: string;
  mood_score: number | null;
  nutrition_score: number | null;
  medication_score: number | null;
  sleep_score: number | null;
  concerns_count: number | null;
}

export type Gender = "male" | "female" | "other" | "prefer_not_to_say";

export interface Profile {
  id: string;
  name: string | null;
  email: string | null;
  phone_number: string | null;
  age: number | null;
  gender: Gender | null;
  reading_language: string;
}

export interface ProfileUpdate {
  name?: string;
  phone_number?: string;
  age?: number;
  gender?: Gender;
  reading_language?: string;
}

export interface ParentPayload {
  name: string;
  phone_number: string;
  child_name: string;
  medical_context: string;
  takes_medications: boolean;
  daily_call_time: string;
  call_frequency: "daily";
  timezone: string;
  language: string;
  consent_confirmed: boolean;
}

export type ParentUpdate = Partial<Omit<ParentPayload, "name"> & { weekly_call_goal: number }>;

export interface TriggerCallResult {
  message: string;
  call_id: string;
  log_id: string;
}

/** What signing in returns. */
export interface Session {
  access_token: string;
  token_type: string;
  user: { id: string; email: string; name: string | null };
}

export type DocumentKind = "prescription" | "lab_report";
export type Slot =
  | "before_breakfast"
  | "after_breakfast"
  | "before_lunch"
  | "after_lunch"
  | "before_dinner"
  | "after_dinner"
  | "bedtime";

/** One line of a prescription as a reader saw it, with when it is taken worked out. */
export interface ReadLine {
  name: string;
  strength: string;
  frequency: string;
  food: string;
  duration: string;
  slots: Slot[];
  timing_note: "" | "as_needed" | "not_daily" | "unclear";
  days: number | null;
}

/** What two readings of a line disagree in. */
export type Differs = "name" | "strength" | "times" | "days";

/** One medicine as it was read. `unsure` names the fields the reading was not sure of. */
export interface ReadMedicine extends ReadLine {
  unsure: string[];
  /** What a second reader made of the line. Absent where only one read the page. */
  check?: "same" | "differ" | "only_first";
  differs?: Differs[];
  /** The second reading of the line, where the two differ. */
  other?: ReadLine;
}

/** The second reader of a photo: which model, why it did not read it, and the lines only it saw. */
export interface SecondReading {
  by: string;
  why_not: null | "pdf" | "too_large" | "late" | "failed";
  also: string[];
}

/** What a family did about a line the two readers did not agree on. */
export type Choice = "first" | "second" | "typed" | "checked" | "removed";

export interface ReadTest {
  name: string;
  value: string;
  unit: string;
  range: string;
  flag: string;
  unsure: string[];
}

export interface DocumentDraft {
  medicines?: ReadMedicine[];
  tests?: ReadTest[];
  follow_up: { printed: string; date: string | null; note: string; unsure: boolean };
  /** Some pages could not be read. */
  partial: boolean;
  second?: SecondReading;
}

/** What a family member confirmed: the only thing a call can bring up. Dates are local days. */
export interface Reminder {
  kind: "medicine" | "follow_up";
  title: string;
  strength: string;
  slots: Slot[];
  starts_on: string;
  ends_on: string | null;
}

export interface CareDocument {
  id: string;
  kind: DocumentKind;
  status: "reading" | "review" | "confirmed" | "failed";
  created_at: string;
  draft: DocumentDraft | null;
  reminders: Reminder[];
  /** Only in the demo: the server never keeps the document. */
  picture?: string;
}

export interface DocumentConfirmation {
  medicines: { name: string; strength: string; slots: Slot[]; days: number | null }[];
  follow_up: { date: string; note: string } | null;
  /** One for each line the readers did not agree on: the server refuses it without. */
  answers?: { row: number; choice: Choice }[];
}
