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
