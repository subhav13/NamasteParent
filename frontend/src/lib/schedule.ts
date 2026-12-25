import type { Parent } from "./types";

export const DEFAULT_TIME_ZONE = "Asia/Kolkata";
/** The backend only places scheduled calls between 7 AM and midnight, local time. */
export const EARLIEST_CALL_TIME = "07:00";

interface Parts {
  year: number;
  month: number;
  day: number;
  hour: number;
  minute: number;
}

export function zonedParts(date: Date, timeZone: string): Parts {
  const formatted = new Intl.DateTimeFormat("en-US", {
    timeZone,
    hourCycle: "h23",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  }).formatToParts(date);
  const read = (type: Intl.DateTimeFormatPartTypes) =>
    Number(formatted.find((part) => part.type === type)?.value);
  return {
    year: read("year"),
    month: read("month"),
    day: read("day"),
    hour: read("hour"),
    minute: read("minute"),
  };
}

/** Converts a wall-clock time in a time zone to the matching instant. */
export function zonedTimeToUtc(wall: Parts, timeZone: string): Date {
  const target = Date.UTC(wall.year, wall.month - 1, wall.day, wall.hour, wall.minute);
  let guess = target;
  // Two passes settle the offset on either side of a daylight-saving change.
  for (let pass = 0; pass < 2; pass += 1) {
    const seen = zonedParts(new Date(guess), timeZone);
    guess += target - Date.UTC(seen.year, seen.month - 1, seen.day, seen.hour, seen.minute);
  }
  return new Date(guess);
}

export function isPaused(pausedUntil: string | null | undefined, now = new Date()): boolean {
  return Boolean(pausedUntil) && new Date(pausedUntil as string) > now;
}

export function nextCallAt(
  dailyTime: string,
  timeZone: string,
  pausedUntil: string | null | undefined,
  now = new Date(),
): Date {
  const [hour, minute] = dailyTime.split(":").map(Number);
  const paused = isPaused(pausedUntil, now);
  const from = paused ? new Date(pausedUntil as string) : now;
  const day = zonedParts(from, timeZone);
  let candidate = zonedTimeToUtc({ ...day, hour, minute }, timeZone);
  if (candidate < from || (!paused && candidate.getTime() === from.getTime())) {
    candidate = zonedTimeToUtc({ ...day, day: day.day + 1, hour, minute }, timeZone);
  }
  return candidate;
}

/**
 * The server's own next_call_at wins while it lies ahead: it knows about retries, and about a
 * time change made after today's call. Otherwise the daily time is used.
 */
export function upcomingCall(
  parent: Pick<Parent, "daily_call_time" | "timezone" | "paused_until" | "next_call_at">,
  now = new Date(),
): Date {
  const stored = parent.next_call_at ? new Date(parent.next_call_at) : null;
  if (stored && stored > now && !isPaused(parent.paused_until, now)) return stored;
  return nextCallAt(
    parent.daily_call_time,
    parent.timezone || DEFAULT_TIME_ZONE,
    parent.paused_until,
    now,
  );
}

function dayNumber(date: Date, timeZone: string): number {
  const { year, month, day } = zonedParts(date, timeZone);
  return Date.UTC(year, month - 1, day) / 86_400_000;
}

/** "Today, 9:00 am", "Tomorrow, 9:00 am" or "Sat, 3 Jan, 9:00 am", as seen in the given zone. */
export function formatWhen(date: Date, timeZone: string, now = new Date()): string {
  const time = new Intl.DateTimeFormat("en-IN", {
    timeZone,
    hour: "numeric",
    minute: "2-digit",
    hour12: true,
  }).format(date);
  const offset = dayNumber(date, timeZone) - dayNumber(now, timeZone);
  const relative = { [-1]: "Yesterday", 0: "Today", 1: "Tomorrow" }[offset];
  const label =
    relative ??
    new Intl.DateTimeFormat("en-IN", {
      timeZone,
      weekday: "short",
      day: "numeric",
      month: "short",
    }).format(date);
  return `${label}, ${time}`;
}

function toDateInput(wall: Parts): string {
  const date = new Date(Date.UTC(wall.year, wall.month - 1, wall.day));
  return date.toISOString().slice(0, 10);
}

/** The day it is for someone in the given zone, as 2027-01-04. */
export function zonedDay(date: Date, timeZone: string): string {
  return toDateInput(zonedParts(date, timeZone));
}

/** Earliest date that can be picked for "resume calls on": tomorrow in the parent's zone. */
export function earliestResumeDate(timeZone: string, now = new Date()): string {
  const today = zonedParts(now, timeZone);
  return toDateInput({ ...today, day: today.day + 1 });
}

/** Pausing until a date means calls resume from the start of that day in the parent's zone. */
export function pauseUntilIso(dateInput: string, timeZone: string): string {
  const [year, month, day] = dateInput.split("-").map(Number);
  return zonedTimeToUtc({ year, month, day, hour: 0, minute: 0 }, timeZone).toISOString();
}

export function timeZoneOptions(current?: string): string[] {
  const supported = Intl.supportedValuesOf("timeZone");
  return [...new Set([DEFAULT_TIME_ZONE, ...(current ? [current] : []), ...supported])];
}
