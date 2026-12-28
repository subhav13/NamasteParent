import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { brief, weekOf } from "./brief";
import { AI_LINE, careNote, scrub, type CareNoteInput } from "./careNote";
import type { CallLog } from "./types";

const NOW = Date.parse("2027-01-08T14:30:00Z");
const log: CallLog = {
  id: "1",
  created_at: "2027-01-08T05:00:00Z",
  status: "completed",
  vitality_score: 70,
  transcript: "User: my number is +91 99999 43210",
  medicine_status: "missed",
  medicine_answers: [{ name: "Amlodipine 5 mg", dose: "breakfast", answer: "forgot it" }],
};

function note(more: Partial<CareNoteInput> = {}): string {
  const input = { logs: [log], timeZone: "Asia/Kolkata", now: NOW };
  return careNote({ name: "Basanti", today: "2027-01-08", brief: brief(input), week: weekOf(input), rang: 1, ...more });
}

describe("the note for the family", () => {
  it("says what to ask, how the week went and that an AI wrote it", () => {
    const text = note({ visit: { date: "2027-01-10", note: "Sugar test." } });
    assert.match(text, /• Forgot Amlodipine this morning\n/);
    assert.match(text, /a check-in on 1 of 7/);
    assert.match(text, /Next visit: Sunday \(Sugar test\)\./);
    assert.match(text, /We talked on 1 of the last 7 days\./);
    assert.ok(text.endsWith(AI_LINE));
  });

  it("holds no phone number, no strength and no transcript", () => {
    const text = note({
      latest: { day: "2027-01-08", summary: "She takes Metformin 500 mg. Ring 99999 12345 or +91-99999-00001.", concerns: ["ସେ ୫୦୦ mg ନେଲେ"] },
    });
    for (const banned of ["12345", "99999", "500", "5 mg", "mg", "User:", "my number"]) assert.ok(!text.includes(banned), banned);
    assert.match(text, /She takes Metformin\./);
  });

  it("holds no words of the parent's, quoted or not", () => {
    const quoted: CallLog = {
      ...log,
      transcript: "User: seene mein dard hai",
      concerns: ["chest pain"],
      evidence: [{ concern: "chest pain", line: 0 }],
    };
    const input = { logs: [quoted], timeZone: "Asia/Kolkata", now: NOW };
    const text = note({ brief: brief(input), week: weekOf(input) });
    assert.match(text, /Chest pain/);
    assert.ok(!text.includes("seene"));
  });

  it("leaves ordinary numbers alone", () => {
    assert.equal(scrub("2 parathas, 3 of 4 days, 9:45, on 12 Jan"), "2 parathas, 3 of 4 days, 9:45, on 12 Jan");
    assert.equal(scrub("Calpol 650mg and Dolo (500 mg), 10 ml syrup, 1.5 g"), "Calpol and Dolo, syrup,");
  });

  it("does not claim a quiet week was a good one", () => {
    const input = { logs: [], timeZone: "Asia/Kolkata", now: NOW };
    const text = careNote({ name: "Sunita", today: "2027-01-08", brief: brief(input), week: weekOf(input), rang: 0 });
    assert.match(text, /No clear picture/);
    assert.match(text, /a check-in on 0 of 7/);
    assert.match(text, /We have not talked/);
    assert.ok(!text.includes("Medicines:"));
  });

  it("says which day an urgent worry is from", () => {
    const logs = [log, { ...log, id: "0", created_at: "2027-01-07T05:00:00Z", concerns: ["chest pain"] }];
    const input = { logs, timeZone: "Asia/Kolkata", now: NOW };
    const text = careNote({ name: "Basanti", today: "2027-01-08", brief: brief(input), week: weekOf(input), rang: 0 });
    assert.match(text, /• Chest pain \(Yesterday\)/);
  });
});

it("qualifies a historical positive in the shared note itself", () => {
  const input = { logs: [{ ...log, medicine_status: "taken", medicine_answers: [] }], timeZone: "Asia/Kolkata", now: NOW };
  const text = note({ brief: brief(input), week: weekOf(input) });
  assert.match(text, /Medicines: Reported taken \(unverified\) on the one day we asked/);
  assert.doesNotMatch(text, /Nothing worrying/);
});

it("qualifies a partial historical report even with a missed dose reason", () => {
  const partial: CallLog = { ...log, medicine_status: "partial", medicine_answers: [
    { name: "Telma", dose: "breakfast", answer: "forgot it" },
    { name: "Iron", dose: "breakfast", answer: "took it" },
  ] };
  const input = { logs: [partial], timeZone: "Asia/Kolkata", now: NOW };
  const text = note({ brief: brief(input), week: weekOf(input), latest: { day: "2027-01-08", summary: "She took Iron this morning.", concerns: [] } });
  assert.match(text, /Medicines: .*unverified/i);
  assert.ok(text.indexOf("unverified") < text.indexOf("She took Iron"));
});
