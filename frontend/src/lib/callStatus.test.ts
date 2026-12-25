import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { callKind, callOutcome, cardCall, parseTranscript, shouldPoll } from "./callStatus";
import { checkInState } from "./health";
import { awaitingTranslation } from "./translation";
import type { CallLog, LatestCall } from "./types";

describe("call status", () => {
  it("maps API statuses to plain labels", () => {
    assert.equal(callOutcome("pending"), "In progress");
    assert.equal(callOutcome("in-progress"), "In progress");
    assert.equal(callOutcome("processing"), "In progress");
    assert.equal(callOutcome("completed"), "Completed");
    assert.equal(callOutcome("failed"), "No answer");
    assert.equal(callOutcome("failed", { delay_minutes: 30 }), "Rescheduled");
    assert.equal(callOutcome("failed", null, "not_answered"), "No answer");
    assert.equal(callOutcome("failed", null, "too_short"), "Very short call");
    assert.equal(callOutcome("failed", null, "call_dropped"), "Call could not be completed");
    assert.equal(callOutcome("failed", null, "system_error"), "Call could not be completed");
    // The callback was wanted but could not be arranged.
    assert.equal(
      callOutcome("failed", { delay_minutes: 30 }, "system_error"),
      "Call could not be completed",
    );
    assert.equal(callKind({ is_ad_hoc: true }), "Extra call");
    assert.equal(callKind({}), "Scheduled call");
  });

  it("polls only for an active call in a visible tab", () => {
    assert.equal(shouldPoll([{ status: "completed" }, { status: "processing" }], false), true);
    assert.equal(shouldPoll([{ status: "pending" }], true), false);
    assert.equal(shouldPoll([{ status: "completed" }, { status: "failed" }], false), false);
    assert.equal(shouldPoll([], false), false);
  });

  it("splits a transcript into chat turns", () => {
    assert.deepEqual(parseTranscript("Assistant: Namaste\nUser: Haan\naur sab theek\n"), [
      { speaker: "companion", text: "Namaste" },
      { speaker: "parent", text: "Haan\naur sab theek" },
    ]);
    assert.deepEqual(parseTranscript(null), []);
  });

  it("never reads missing data as all clear", () => {
    const log = { id: "1", created_at: "2030-01-01T00:00:00Z", status: "completed" as const };
    assert.equal(checkInState(log).level, "unknown");
    assert.equal(checkInState({ ...log, vitality_score: 90 }).level, "clear");
    assert.equal(checkInState({ ...log, vitality_score: 90, concerns: ["knee pain"] }).level, "follow-up");
    assert.equal(checkInState({ ...log, medicine_status: "partial" }).level, "watch");
  });
});

const note = (changes: Partial<CallLog> = {}): CallLog => ({
  id: "b",
  created_at: "2026-10-05T04:00:00Z",
  status: "completed",
  summary: "Asha had poha.",
  ...changes,
});
const listed = (changes: Partial<LatestCall> = {}): LatestCall => ({
  id: "b",
  created_at: "2026-10-05T04:00:00Z",
  status: "completed",
  ...changes,
});
const tamil = { language: "ta-IN", summary: "ஆஷா", concerns: [] };

describe("a note that is being translated", () => {
  it("is waited for only when the newest call is done and not in the reading language", () => {
    assert.equal(awaitingTranslation([note()], "ta-IN"), "b");
    assert.equal(awaitingTranslation([note()], "en-IN"), undefined);
    assert.equal(awaitingTranslation([note({ translation: tamil })], "ta-IN"), undefined);
    assert.equal(awaitingTranslation([note({ status: "failed" })], "ta-IN"), undefined);
    assert.equal(awaitingTranslation([note({ summary: "" })], "ta-IN"), undefined);
    assert.equal(awaitingTranslation([note({ translation: tamil }), note({ id: "a" })], "ta-IN"), undefined);
    assert.equal(awaitingTranslation([], "ta-IN"), undefined);
  });

  it("reaches the parent's card from the open history", () => {
    assert.deepEqual(cardCall(listed(), note({ translation: tamil }))?.translation, tamil);
    assert.equal(cardCall(listed({ status: "in-progress" }), note())?.status, "completed");
    assert.deepEqual(cardCall(listed({ translation: tamil }), note())?.translation, tamil);
  });

  it("does not put an older history over a newer family list", () => {
    const newer = listed({ id: "c", created_at: "2026-10-06T04:00:00Z" });
    assert.equal(cardCall(newer, note()), newer);
    const ended = listed();
    assert.equal(cardCall(ended, note({ status: "processing" })), ended);
    assert.equal(cardCall(undefined, undefined), undefined);
    assert.equal(cardCall(listed({ id: "a", created_at: "2026-10-04T04:00:00Z" }), note())?.id, "b");
  });
});
