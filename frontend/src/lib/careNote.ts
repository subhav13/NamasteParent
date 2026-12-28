/**
 * A short note one family member can send another. It is built from what the card shows, and
 * never holds a phone number, a medicine's strength or a transcript.
 */

import { askedAbout, dayName, medicineSummary, type Brief, type DayView } from "./brief";
import { daysBetween } from "./doses";

export interface CareNoteInput {
  name: string;
  today: string;
  brief: Brief;
  week: DayView[];
  /** The next confirmed visit, on or after today. */
  visit?: { date: string; note: string } | null;
  /** How many of the last seven days the family rang. */
  rang: number;
  /** The newest check-in's note, in the reader's language where a translation is saved. */
  latest?: { day: string; summary: string; concerns: string[] } | null;
}

export const AI_LINE = "Written by an AI from check-in calls; it can be wrong.";

// Digits of any script: a translated note may write them in its own.
const STRENGTH =
  /\s?\(?(?<![\p{L}\p{Nd}])\p{Nd}+(?:[.,]\p{Nd}+)?\s?(?:mg|mcg|µg|ug|g|ml|iu|units?|मिलीग्राम|मि\.?ग्रा\.?)(?![\p{L}])\)?/giu;
// Eight digits or more, however they are spaced.
const PHONE = /\+?\p{Nd}(?:[\s().-]?\p{Nd}){7,}/gu;

export function scrub(text: string): string {
  return text.replace(PHONE, "[number removed]").replace(STRENGTH, "");
}

export function careNote({ name, today, brief, week, visit, rang, latest }: CareNoteInput): string {
  const lines = [`${name}: from the check-in calls`, ""];
  if (brief.reasons.length) {
    // An urgent worry can be days old: the reader must not take it for today's.
    lines.push(
      "Worth asking about:",
      ...brief.reasons.map(({ kind, title, days }) =>
        kind === "urgent" ? `• ${title} (${dayName(days.at(-1)!, today)})` : `• ${title}`,
      ),
    );
  } else if (week.some(({ medicines }) => medicines.text.includes("unverified"))) {
    lines.push("Medicine reports are unverified. Please check with your parent.");
  } else {
    lines.push(brief.level === "clear" ? "Nothing worrying was mentioned." : "No clear picture from the latest calls.");
  }
  lines.push(...brief.notes);

  const answered = week.filter(({ call }) => call === "answered").length;
  lines.push("", `Last 7 days: a check-in on ${answered} of 7.`);
  if (week.some(({ medicines }) => askedAbout(medicines))) lines.push(`Medicines: ${medicineSummary(week)}`);
  if (visit) {
    const ahead = daysBetween(today, visit.date);
    const weekday = new Intl.DateTimeFormat("en-IN", { weekday: "long", timeZone: "UTC" });
    const when = ["today", "tomorrow"][ahead] ?? (ahead < 7 ? weekday.format(new Date(visit.date)) : dayName(visit.date, today));
    lines.push(`Next visit: ${when}${visit.note ? ` (${visit.note.replace(/[.\s]+$/, "")})` : ""}.`);
  }
  lines.push(rang ? `We talked on ${rang} of the last 7 days.` : "We have not talked in the last 7 days.");

  if (latest?.summary) {
    lines.push("", `Latest check-in, ${dayName(latest.day, today).toLowerCase()}:`, latest.summary);
    if (latest.concerns.length) lines.push(latest.concerns.join(", "));
  }
  lines.push("", AI_LINE);
  return scrub(lines.join("\n"));
}
