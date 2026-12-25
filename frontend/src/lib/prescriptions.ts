import type { CareDocument, DocumentConfirmation, ReadMedicine, Reminder, Slot } from "./types";

/** In the order of the day. Mirrors backend/app/services/dose_times.py. */
export const SLOTS: { id: Slot; label: string }[] = [
  { id: "before_breakfast", label: "Before breakfast" },
  { id: "after_breakfast", label: "After breakfast" },
  { id: "before_lunch", label: "Before lunch" },
  { id: "after_lunch", label: "After lunch" },
  { id: "before_dinner", label: "Before dinner" },
  { id: "after_dinner", label: "After dinner" },
  { id: "bedtime", label: "Bedtime" },
];

export const MAX_MEDICINES = 12;
export const MAX_FILE_BYTES = 10 * 1024 * 1024;
export const FILE_TYPES = ["application/pdf", "image/jpeg", "image/png"];

/** The same answers as the server's, without sending the file first. */
export function fileProblem(file: Pick<File, "size" | "type">): string | undefined {
  if (!FILE_TYPES.includes(file.type)) return "Please choose a PDF, a JPEG or a PNG.";
  if (file.size > MAX_FILE_BYTES) return "This file is too large. The limit is 10 MB.";
  return undefined;
}

export interface MedicineForm {
  /** Tells rows apart while they are added and removed. */
  key: number;
  name: string;
  strength: string;
  slots: Slot[];
  /** As typed. Empty means until it is removed. */
  days: string;
  /** What was read, to compare with the paper. Absent for a row the family added. */
  read?: ReadMedicine;
}

export interface ReviewForm {
  medicines: MedicineForm[];
  followUpDate: string;
  followUpNote: string;
}

const DAY_MS = 24 * 60 * 60 * 1000;

/** Days left of a course, counting today. A course that is over keeps its last day. */
function daysLeft(endsOn: string | null, today: string): string {
  if (!endsOn) return "";
  return String(Math.max(1, Math.round((Date.parse(endsOn) - Date.parse(today)) / DAY_MS) + 1));
}

/** Starts from what was confirmed, or else from what was read. */
export function reviewForm({ draft, reminders, status }: CareDocument, today: string): ReviewForm {
  if (status === "confirmed") {
    const visit = reminders.find(({ kind }) => kind === "follow_up");
    return {
      medicines: reminders
        .filter(({ kind }) => kind === "medicine")
        .map(({ title, strength, slots, ends_on }, key) => ({
          key,
          name: title,
          strength,
          slots,
          days: daysLeft(ends_on, today),
          read: draft?.medicines?.find(({ name }) => name === title),
        })),
      followUpDate: visit?.ends_on && visit.ends_on >= today ? visit.ends_on : "",
      followUpNote: visit?.title ?? "",
    };
  }
  const followUp = draft?.follow_up;
  return {
    medicines: (draft?.medicines ?? []).map((read, key) => ({
      key,
      name: read.name,
      strength: read.strength,
      slots: read.slots,
      days: read.days ? String(read.days) : "",
      read,
    })),
    // A date that has passed cannot be a reminder.
    followUpDate: followUp?.date && followUp.date >= today ? followUp.date : "",
    followUpNote: followUp?.note ?? "",
  };
}

/** Why the form cannot be confirmed yet. */
export function reviewProblem(
  { medicines, followUpDate }: ReviewForm,
  today: string,
  kind: CareDocument["kind"],
): string | undefined {
  if (medicines.some(({ name }) => !name.trim())) return "Every medicine needs a name. Remove the ones you do not want.";
  if (medicines.some(({ days }) => days && !(Number.isInteger(Number(days)) && Number(days) >= 1 && Number(days) <= 365)))
    return "Days must be a whole number from 1 to 365, or empty.";
  if (medicines.length > MAX_MEDICINES) return `At most ${MAX_MEDICINES} medicines can be confirmed. Please remove some.`;
  if (followUpDate && followUpDate < today) return "The follow-up date has already passed.";
  // A lab report can be kept for its values alone.
  if (kind !== "lab_report" && medicines.length === 0 && !followUpDate)
    return "There is nothing to confirm yet. Add a medicine or a follow-up date.";
  return undefined;
}

export function confirmation({ medicines, followUpDate, followUpNote }: ReviewForm): DocumentConfirmation {
  return {
    medicines: medicines.map(({ name, strength, slots, days }) => ({
      name: name.trim(),
      strength: strength.trim(),
      slots: SLOTS.map(({ id }) => id).filter((id) => slots.includes(id)),
      days: days ? Number(days) : null,
    })),
    follow_up: followUpDate ? { date: followUpDate, note: followUpNote.trim() } : null,
  };
}

const TIMING_NOTES: Record<string, string> = {
  as_needed: "Taken only when needed, so nobody will ask about it unless you choose a time.",
  not_daily: "Not taken every day, so nobody will ask about it unless you choose a time.",
  unclear: "We could not tell when it is taken. Please choose.",
};

export function timingNote(medicine: MedicineForm): string | undefined {
  if (medicine.slots.length > 0) return undefined;
  return TIMING_NOTES[medicine.read?.timing_note ?? ""] ?? "No time chosen, so nobody will ask about it.";
}

/** "1-0-1 · After food · 30 days", to compare with the paper. */
export function printedLine({ frequency, food, duration }: ReadMedicine): string {
  return [frequency, food, duration].filter(Boolean).join(" · ");
}

/** A day such as 2027-01-04, written out so that day and month cannot be confused. */
export function longDate(day: string): string {
  return new Intl.DateTimeFormat("en-IN", { timeZone: "UTC", day: "numeric", month: "long", year: "numeric" }).format(
    new Date(day),
  );
}

/** "After breakfast and after dinner, until 24 January 2027" */
export function reminderText({ kind, slots, ends_on }: Reminder, today: string): string {
  if (kind === "follow_up") return ends_on ? `On ${longDate(ends_on)}` : "";
  const names = SLOTS.filter(({ id }) => slots.includes(id)).map(({ label }) => label.toLowerCase());
  if (names.length === 0) return "Not asked about";
  const times = new Intl.ListFormat("en", { type: "conjunction" }).format(names);
  const text = times[0].toUpperCase() + times.slice(1);
  if (!ends_on) return text;
  return ends_on < today ? `Finished on ${longDate(ends_on)}` : `${text}, until ${longDate(ends_on)}`;
}
