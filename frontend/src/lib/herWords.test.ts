import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { brief } from "./brief";
import { familyLine, quoteFor } from "./herWords";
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

  it("show what a short answer was answering, as the companion's and never as theirs", () => {
    const answered = (answer: string) =>
      quoteFor(
        call(0, ["chest pain"], [{ concern: "chest pain", line: 1 }], {
          transcript: `Assistant: Seene mein dard hai?\nUser: ${answer}`,
        }),
        "chest pain",
      );
    for (const answer of ["haan ji", "nahi", "kal raat se"]) {
      const quote = answered(answer);
      assert.ok(quote && quote.said === answer, answer); // their words and nothing else
      assert.equal(quote.asked, "Seene mein dard hai?", answer);
    }
    const sentence = answered("mere seene mein kal raat se dard hai");
    assert.ok(sentence && sentence.said !== null && sentence.asked === undefined);
  });

  it("find the question past an earlier line of their own, and none where nothing was asked", () => {
    const log = (transcript: string, line: number) =>
      quoteFor(call(0, ["cough"], [{ concern: "cough", line }], { transcript }), "cough");
    const later = log("Assistant: Khansi hai?\nUser: haan\nUser: kal se", 2);
    assert.ok(later && later.said !== null && later.asked === "Khansi hai?");
    const unprompted = log("User: khansi hai", 0);
    assert.ok(unprompted && unprompted.said !== null && unprompted.asked === undefined);
  });

  it("keep a line found this morning when this evening's call finds none", () => {
    const evening = { created_at: "2027-01-08T11:00:00Z", id: "evening" };
    for (const worry of ["chest pain", "knee pain"]) {
      const [reason] = reasons(
        call(0, [worry], [{ concern: worry, line: null }], evening),
        call(0, [worry], [{ concern: worry, line: 3 }]),
      );
      assert.deepEqual(reason.quotes?.map(({ said }) => said), ["seene mein bhi dard hai"], worry);
    }
  });

  it("keep an earlier day's line, with its day, when the latest call finds none", () => {
    const [recurring] = reasons(
      call(0, ["knee pain"], [{ concern: "knee pain", line: null }]),
      call(1, ["knee pain"], [{ concern: "knee pain", line: 1 }]),
    );
    assert.deepEqual(
      recurring.quotes?.map(({ said, day }) => [said, day]),
      [["ghutne mein kal se dard hai", "2027-01-07"]],
    );
  });

  it("say a worry was not found only where no call found it", () => {
    const [recurring] = reasons(
      call(0, ["knee pain"], [{ concern: "knee pain", line: null }]),
      call(1, ["knee pain"], [{ concern: "knee pain", line: null }]),
    );
    assert.deepEqual(recurring.quotes?.map(({ said, day }) => [said, day]), [[null, "2027-01-08"]]);
  });

  it("give the card one line for the family: theirs, the newest of the week", () => {
    const family = (...logs: CallLog[]) => familyLine(logs, "Asia/Kolkata", "2027-01-08");
    const marked = (daysAgo: number, line: number, more: Partial<CallLog> = {}) =>
      call(daysAgo, [], [], { family_line: { line }, ...more });
    const line = family(call(0, []), marked(2, 1), marked(3, 3));
    assert.deepEqual([line?.said, line?.day, line?.byHand], ["ghutne mein kal se dard hai", "2027-01-06", false]);
    // Never the companion's line, a line that is not there, a week-old one, or a call not completed.
    for (const number of [0, 2, 9, -1]) assert.equal(family(marked(0, number)), null, `line ${number}`);
    assert.equal(family(marked(7, 1)), null);
    assert.equal(family(marked(0, 1, { status: "failed" })), null);
    assert.equal(family(marked(6, 1))?.day, "2027-01-02");
  });

  it("are waited for while the server says the check is running", () => {
    const pending = call(0, ["cough"], undefined, { summary: "A cough.", evidence_pending: true });
    assert.equal(awaitingNote([pending], "en-IN"), pending.id);
    assert.equal(awaitingNote([{ ...pending, evidence_pending: false }], "en-IN"), undefined);
    assert.equal(awaitingNote([{ ...pending, evidence_pending: false }], "ta-IN"), pending.id); // the translation
  });
});
