/**
 * The demo's time. Its story is about the call made at a quarter to ten, and Asha's recorded question
 * there asks about "this morning". Earlier in the same day that call would have to be yesterday's,
 * and the card would say "yesterday" over a question about today. So the demo's clock does not stand
 * before its call: in the morning it reads a minute after it.
 */

import { DAY_STARTS_HOUR } from "../doses";
import { DEFAULT_TIME_ZONE, zonedParts, zonedTimeToUtc } from "../schedule";

/** When the story's call was made: data.json says so too, and a test holds the two together. */
export const STORY_CALL_AT = { hour: 9, minute: 45 };

export function demoNow(real: Date = new Date()): Date {
  const today = zonedParts(real, DEFAULT_TIME_ZONE);
  // Before this hour the care day is still yesterday, and yesterday's call is "today's".
  if (today.hour < DAY_STARTS_HOUR) return real;
  const call = zonedTimeToUtc({ ...today, ...STORY_CALL_AT }, DEFAULT_TIME_ZONE);
  return real > call ? real : new Date(call.getTime() + 60_000);
}
