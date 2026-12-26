import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { latestCheckIn } from "./health";
import type { CallLog } from "./types";

const log = (values: Partial<CallLog>): CallLog => ({
  id: "1",
  created_at: "2030-01-01T03:30:00Z",
  status: "completed",
  ...values,
});

describe("the latest check-in", () => {
  const at = (iso: string) => Date.parse(iso);

  it("is the newest completed call, and old after 48 hours", () => {
    const missed = log({ id: "no", status: "failed", failure_reason: "not_answered" });
    const found = latestCheckIn([missed, log({})], at("2030-01-03T03:30:00Z"));
    assert.deepEqual([found?.log.id, found?.daysAgo, found?.stale], ["1", 2, false]);
    assert.equal(latestCheckIn([log({})], at("2030-01-03T03:30:01Z"))?.stale, true);
    assert.equal(latestCheckIn([missed]), null);
  });
});
