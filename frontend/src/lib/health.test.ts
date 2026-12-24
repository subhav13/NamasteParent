import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { callPrompt, conversationStarters } from "./health";
import type { CallLog } from "./types";

const log = (values: Partial<CallLog>): CallLog => ({
  id: "1",
  created_at: "2030-01-01T00:00:00Z",
  status: "completed",
  ...values,
});

describe("what to ask on your own call", () => {
  it("puts worries first and stops at three", () => {
    assert.deepEqual(
      conversationStarters(
        log({
          concerns: ["knee pain.", "cough", "third thing"],
          medicines_pending: ["vitamin D"],
          breakfast_items: ["poha"],
        }),
      ),
      ["Follow up on: knee pain.", "Follow up on: cough.", "Ask whether they have taken vitamin D yet."],
    );
  });

  it("offers a warm opener when nothing is wrong", () => {
    assert.deepEqual(conversationStarters(log({ breakfast_items: ["eaten"], lunch_items: ["dal"] })), [
      "Ask about the dal.",
    ]);
    assert.deepEqual(conversationStarters(log({})), []);
  });

  it("says when the latest check-in did not reach them, but not when the fault was ours", () => {
    const earlier = log({ id: "0", skipped_meals: ["lunch"] });
    const now = Date.parse("2030-01-02T00:00:00Z");
    const unanswered = callPrompt([log({ status: "failed", failure_reason: "not_answered" }), earlier], now);
    assert.equal(unanswered.note, "The latest check-in did not reach them.");
    assert.deepEqual(unanswered.starters, ["Ask if they have eaten since skipping lunch."]);
    assert.deepEqual(callPrompt([earlier], Date.parse("2030-01-04T00:00:00Z")).starters, []);
    assert.equal(callPrompt([log({ status: "failed", failure_reason: "system_error" })]).note, null);
    assert.equal(callPrompt([log({ status: "pending" })]).note, null);
    assert.deepEqual(callPrompt([]), { note: null, starters: [] });
  });
});
