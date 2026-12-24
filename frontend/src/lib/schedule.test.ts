import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  earliestResumeDate,
  formatWhen,
  isPaused,
  nextCallAt,
  pauseUntilIso,
  timeZoneOptions,
  upcomingCall,
} from "./schedule";

const now = new Date("2030-03-10T02:00:00Z"); // 07:30 in Kolkata

describe("nextCallAt", () => {
  it("uses today when the local time is still ahead", () => {
    assert.equal(nextCallAt("09:00", "Asia/Kolkata", null, now).toISOString(), "2030-03-10T03:30:00.000Z");
  });

  it("rolls to tomorrow when the local time has passed", () => {
    assert.equal(nextCallAt("07:15", "Asia/Kolkata", null, now).toISOString(), "2030-03-11T01:45:00.000Z");
  });

  it("handles a daylight-saving change between today and tomorrow", () => {
    const before = new Date("2030-03-09T20:00:00Z"); // 15:00 in New York, the day before the change
    assert.equal(
      nextCallAt("09:00", "America/New_York", null, before).toISOString(),
      "2030-03-10T13:00:00.000Z",
    );
  });

  it("starts from the pause end, and ignores an expired pause", () => {
    const until = pauseUntilIso("2030-03-20", "Asia/Kolkata");
    assert.equal(nextCallAt("09:00", "Asia/Kolkata", until, now).toISOString(), "2030-03-20T03:30:00.000Z");
    assert.equal(
      nextCallAt("09:00", "Asia/Kolkata", "2030-01-01T00:00:00Z", now).toISOString(),
      "2030-03-10T03:30:00.000Z",
    );
    assert.equal(isPaused(until, now), true);
    assert.equal(isPaused(null, now), false);
  });
});

describe("upcomingCall", () => {
  const parent = { daily_call_time: "09:00:00", timezone: "Asia/Kolkata" };

  it("prefers a future next_call_at, unless paused", () => {
    const stored = "2030-03-11T03:30:00.000Z";
    assert.equal(upcomingCall({ ...parent, next_call_at: stored }, now).toISOString(), stored);
    assert.equal(
      upcomingCall({ ...parent, next_call_at: stored, paused_until: "2030-03-20T00:00:00Z" }, now)
        .toISOString(),
      "2030-03-20T03:30:00.000Z",
    );
  });

  it("falls back to the daily time when next_call_at is missing or past", () => {
    for (const next_call_at of [null, "2030-03-01T00:00:00Z"]) {
      assert.equal(upcomingCall({ ...parent, next_call_at }, now).toISOString(), "2030-03-10T03:30:00.000Z");
    }
  });
});

describe("formatting", () => {
  it("labels days relative to the parent's time zone", () => {
    assert.match(formatWhen(new Date("2030-03-10T03:30:00Z"), "Asia/Kolkata", now), /^Today, 9:00\s?am$/i);
    assert.match(formatWhen(new Date("2030-03-11T03:30:00Z"), "Asia/Kolkata", now), /^Tomorrow, /);
    assert.match(formatWhen(new Date("2030-03-20T03:30:00Z"), "Asia/Kolkata", now), /20 Mar/);
  });

  it("builds pause dates in the parent's time zone", () => {
    assert.equal(pauseUntilIso("2030-03-20", "Asia/Kolkata"), "2030-03-19T18:30:00.000Z");
    assert.equal(earliestResumeDate("Asia/Kolkata", new Date("2030-03-31T20:00:00Z")), "2030-04-02");
  });

  it("lists the default zone first without duplicates", () => {
    const zones = timeZoneOptions("Asia/Kolkata");
    assert.equal(zones[0], "Asia/Kolkata");
    assert.equal(zones.length, new Set(zones).size);
  });
});
