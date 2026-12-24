import { callOutcome } from "./callStatus";
import type { CallLog } from "./types";

export function moodEmoji(mood: string | null | undefined): string {
  const lower = (mood ?? "").toLowerCase();
  if (/unwell|sick|pain|\bill\b/.test(lower)) return "🤒";
  if (/sad|low|bad/.test(lower)) return "😟";
  if (/tired|fatigue|sleepy/.test(lower)) return "😴";
  if (/cheerful|joy|excellent/.test(lower)) return "😄";
  if (/good|happy|great|fine/.test(lower)) return "😊";
  if (/angry|frustrat/.test(lower)) return "😠";
  if (/neutral|calm|okay|\bok\b/.test(lower)) return "😐";
  return "🙂";
}

export interface CheckInState {
  level: "follow-up" | "watch" | "clear" | "unknown";
  message: string;
}

/** How the latest completed call should be flagged. Missing data never reads as "all clear". */
export function checkInState(log: CallLog): CheckInState {
  const score = log.vitality_score;
  if (log.concerns?.length) {
    return { level: "follow-up", message: `Concerns mentioned: ${log.concerns.join(", ")}.` };
  }
  if (log.medicine_status === "missed") {
    return { level: "follow-up", message: "They mentioned missing a medicine." };
  }
  if (log.mobility_issues?.length) {
    return { level: "follow-up", message: "They mentioned difficulty moving or dizziness." };
  }
  if (score != null && score < 70) {
    return { level: "follow-up", message: "Some answers suggest you should check in yourself." };
  }
  if (log.medicine_status === "partial") {
    return { level: "watch", message: "Some medicines may not have been taken." };
  }
  if (log.skipped_meals?.length) {
    return { level: "watch", message: `Skipped: ${log.skipped_meals.join(", ")}.` };
  }
  if (/sad|unwell/i.test(log.mood ?? "")) {
    return { level: "watch", message: "They sounded sad or unwell." };
  }
  if (score == null) {
    return { level: "unknown", message: "Not enough was said to tell how the day is going." };
  }
  return { level: "clear", message: "Nothing worrying was mentioned in the latest call." };
}

const MOOD_WORTH_ASKING = /\b(sad|unwell|low|tired|pain|lonely)\b/i;
/** Older than this, "have they eaten" or "taken it yet" is no longer a sensible question. */
const FRESH_MS = 48 * 60 * 60 * 1000;
const MEALS = ["breakfast_items", "lunch_items", "dinner_items"] as const;

/** Things to ask on your own call, drawn only from what was said on a check-in. At most three. */
export function conversationStarters(log: CallLog): string[] {
  const starters = (log.concerns ?? []).slice(0, 2).map(
    (concern) => `Follow up on: ${concern.replace(/[.\s]+$/, "")}.`,
  );
  if (log.mobility_issues?.length) starters.push("Ask how getting around has been.");
  if (log.medicines_pending?.length) {
    starters.push(`Ask whether they have taken ${log.medicines_pending.join(", ")} yet.`);
  } else if (log.medicine_status && ["missed", "partial", "pending"].includes(log.medicine_status)) {
    starters.push("Ask about their medicines.");
  }
  if (log.skipped_meals?.length) {
    starters.push(`Ask if they have eaten since skipping ${log.skipped_meals.join(" and ")}.`);
  }
  if (MOOD_WORTH_ASKING.test(log.mood ?? "")) starters.push("Ask how they are feeling.");
  // "eaten" only records that there was a meal, so there is no dish to ask about.
  const dish = MEALS.flatMap((meal) => log[meal] ?? []).find((item) => item !== "eaten");
  if (dish) starters.push(`Ask about the ${dish}.`);
  return starters.slice(0, 3);
}

export interface CallPrompt {
  /** Set when the latest check-in never reached them. */
  note: string | null;
  starters: string[];
}

/** `logs` are newest first. */
export function callPrompt(logs: CallLog[], now = Date.now()): CallPrompt {
  const latest = logs[0];
  const unanswered =
    latest && callOutcome(latest.status, latest.dynamic_reschedule, latest.failure_reason) === "No answer";
  const completed = logs.find((log) => log.status === "completed");
  return {
    note: unanswered ? "The latest check-in did not reach them." : null,
    starters:
      completed && now - Date.parse(completed.created_at) <= FRESH_MS ? conversationStarters(completed) : [],
  };
}
