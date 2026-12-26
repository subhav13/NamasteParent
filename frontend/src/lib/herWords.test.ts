import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { brief } from "./brief";
import { quoteFor } from "./herWords";
import { awaitingNote } from "./translation";
import type { CallLog, NoteEvidence } from "./types";

const NOW = Date.parse("2027-01-08T14:30:00Z");
const TRANSCRIPT = [
  "Assistant: Seene mein dard to nahi?",
  "User: ghutne mein kal se dard hai",
  "Assistant: Aur neend?",
  "User: seene mein bhi dard hai",
].join("\n");

const call = (daysAgo: number, concerns: string[], evidence?: NoteEvidence[], more: Partial<CallLog> = {}): CallLog => ({
  id: `call-${daysAgo}`,
  created_at: new Date(Date.parse("2027-01-08T05:00:00Z") - daysAgo * 86_400_000).toISOString(),
  status: "completed",
  vitality_score: 100,
  transcript: TRANSCRIPT,
  concerns,
  evidence,
  ...more,
});
const reasons = (...logs: CallLog[]) => brief({ logs, timeZone: "Asia/Kolkata", now: NOW }).reasons;

describe("the parent's words behind a worry", () => {
  it("are the line of the transcript the server points to", () => {
    const log = call(0, ["knee pain"], [{ concern: "knee pain", line: 1 }]);
    assert.deepEqual(quoteFor(log, "knee pain"), {
      worry: "knee pain",
      byHand: false,
      said: "ghutne mein kal se dard hai",
      english: undefined,
    });
  });

  it("are never the companion's line, and never a line that is not there", () => {
    for (const line of [0, 2, 9, -1]) {
      assert.equal(quoteFor(call(0, ["knee pain"], [{ concern: "knee pain", line }]), "knee pain"), null, `line ${line}`);
    }
  });

  it("say plainly when no line says it, and nothing when it was not checked", () => {
    assert.deepEqual(quoteFor(call(0, ["cough"], [{ concern: "cough", line: null }]), "cough"), {
      worry: "cough",
      byHand: false,
      said: null,
    });
    assert.equal(quoteFor(call(0, ["cough"]), "cough"), null);
    assert.equal(quoteFor(call(0, ["cough"], []), "cough"), null);
  });

  it("stand under the worry on the card", () => {
    const [urgent, fresh] = reasons(
      call(0, ["chest pain", "cough"], [
        { concern: "chest pain", line: 3 },
        { concern: "cough", line: null },
      ]),
    );
    assert.equal(urgent.kind, "urgent");
    assert.deepEqual(urgent.quotes?.map(({ said }) => said), ["seene mein bhi dard hai"]);
    assert.deepEqual(fresh.quotes?.map(({ said }) => said), [null]);
  });

  it("come from the newest day of a worry that repeats", () => {
    const [recurring] = reasons(
      call(0, ["knee pain"], [{ concern: "knee pain", line: 1 }]),
      call(1, ["knee ache"], [{ concern: "knee ache", line: 3 }]),
    );
    assert.equal(recurring.kind, "recurring");
    assert.deepEqual(recurring.quotes?.map(({ said }) => said), ["ghutne mein kal se dard hai"]);
  });

  it("change nothing about the card where nothing was checked", () => {
    const [plain] = reasons(call(0, ["cough"]));
    const [{ quotes, ...checked }] = reasons(call(0, ["cough"], [{ concern: "cough", line: null }]));
    const { quotes: none, ...rest } = plain;
    assert.deepEqual(checked, rest);
    assert.deepEqual([none, quotes?.length], [[], 1]);
  });

  it("are waited for while the server says the check is running", () => {
    const pending = call(0, ["cough"], undefined, { summary: "A cough.", evidence_pending: true });
    assert.equal(awaitingNote([pending], "en-IN"), pending.id);
    assert.equal(awaitingNote([{ ...pending, evidence_pending: false }], "en-IN"), undefined);
    assert.equal(awaitingNote([{ ...pending, evidence_pending: false }], "ta-IN"), pending.id); // the translation
  });
});
