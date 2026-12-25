import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, it } from "node:test";
import { callPrompt, conversationStarters, statusCard } from "./health";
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

describe("the status card", () => {
  const good = log({ id: "good", vitality_score: 100, created_at: "2030-01-01T03:30:00Z" });
  const missed = (day: number) =>
    log({ id: `m${day}`, status: "failed", failure_reason: "not_answered", created_at: `2030-01-0${day}T03:30:00Z` });
  const at = (iso: string) => Date.parse(iso);

  it("does not show five days of silence as good news", () => {
    const logs = [missed(6), missed(5), missed(4), missed(3), missed(2), good];
    const card = statusCard(logs, "Asia/Kolkata", at("2030-01-06T04:00:00Z"));
    assert.equal(card?.level, "stale");
    assert.equal(card?.message, "The last check-in was 5 days ago. Nothing worrying was mentioned in it.");
    assert.match(card?.when ?? "", /1 Jan, 9:00/);
  });

  it("shows when a recent check-in happened and stays green for 48 hours", () => {
    const card = statusCard([good], "Asia/Kolkata", at("2030-01-01T05:00:00Z"));
    assert.equal(card?.level, "clear");
    assert.match(card?.when ?? "", /^Today, 9:00/);
    assert.equal(statusCard([good], "Asia/Kolkata", at("2030-01-03T03:30:00Z"))?.level, "clear");
    assert.equal(statusCard([good], "Asia/Kolkata", at("2030-01-03T03:30:01Z"))?.level, "stale");
    assert.equal(statusCard([missed(2)], "Asia/Kolkata"), null);
  });

  it("keeps an old worry flagged and says how old it is", () => {
    const worry = { ...good, concerns: ["knee pain"] };
    const card = statusCard([worry], "Asia/Kolkata", at("2030-01-05T04:00:00Z"));
    assert.equal(card?.level, "follow-up");
    assert.equal(card?.message, "The last check-in was 4 days ago. Concerns mentioned: knee pain.");
  });

  it("does not claim a parent who picked up was not reached", () => {
    for (const reason of ["too_short", "call_dropped", "system_error"]) {
      assert.equal(callPrompt([log({ status: "failed", failure_reason: reason })]).note, null, reason);
    }
  });
});

// What the server saves for each thing a parent can say about a tablet. Its tests read the same rows.
const agreement = JSON.parse(
  readFileSync(path.join(import.meta.dirname, "../../../backend/tests/fixtures/medicine_agreement.json"), "utf8"),
) as { cases: { said: string[]; status: string; pending: string[]; vitality: number; headline: string }[] };

describe("the headline about a dose agrees with the chart", () => {
  for (const { said, status, pending, vitality, headline } of agreement.cases) {
    it(`${said.join(" then ")}: ${headline}`, () => {
      const saved = log({ medicine_status: status, medicines_pending: pending, vitality_score: vitality });
      assert.equal(statusCard([saved], "Asia/Kolkata", Date.parse(saved.created_at))?.level, headline);
    });
  }
});
