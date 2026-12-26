import assert from "node:assert/strict";
import { describe, it } from "node:test";
import data from "./demo/data.json";
import { fitsRecording } from "./demo/fits";
import { move, START, STEP_ORDER, type Move, type Story } from "./demo/story";
import type { Reminder } from "./types";

const next: Move = { type: "next" };
const back: Move = { type: "back" };
const reminder = (title: string, slots: Reminder["slots"], ends_on: string | null = null): Reminder => ({
  kind: "medicine",
  title,
  strength: "",
  slots,
  starts_on: "2027-01-03",
  ends_on,
});
// Confirmed the day before, as the form fills it in from what was read.
const AS_READ = data.people[2].document!.draft.medicines.map((medicine) => reminder(medicine.name, medicine.slots as Reminder["slots"]));
const CALLED = new Date("2027-01-04T09:45:00+05:30");

const walk = (moves: Move[], from: Story = START) => moves.reduce(move, from);
const confirm: Move = { type: "confirm", reminders: AS_READ };

describe("the demo's story", () => {
  it("has four steps, the call first, and stops at the paper until the visitor confirms", () => {
    assert.deepEqual(STEP_ORDER, ["moment", "paper", "note", "yours"]);
    assert.equal(walk([next, next, next]).step, "paper");
    const note = walk([next, confirm]);
    assert.deepEqual(note, { step: "note", confirmed: AS_READ });
    assert.deepEqual(walk([next, next], note), { step: "yours", confirmed: AS_READ });
  });

  it("starts at the paper for someone who heard the call on the landing page", () => {
    assert.deepEqual(walk([{ type: "start" }]), { step: "paper" });
    assert.deepEqual(walk([{ type: "start" }, { type: "start" }]), { step: "paper" }, "twice is once");
  });

  it("cannot be confirmed before the paper is shown", () => {
    assert.deepEqual(walk([confirm]), START);
  });

  it("takes up the recording's medicines again without leaving the step", () => {
    const other = walk([next, { type: "confirm", reminders: [] }, next]);
    assert.deepEqual(walk([confirm], other), { step: "yours", confirmed: AS_READ });
  });

  it("goes back, and forgets the confirmation on the way back to the paper", () => {
    const end = walk([next, confirm, next]);
    assert.deepEqual(walk([back, back], end), { step: "paper" });
    assert.deepEqual(walk([back, back, back], end), { step: "moment" });
  });

  it("knows whether the visitor confirmed what the recording asks about", () => {
    const [metformin, amlodipine, paracetamol] = AS_READ;
    assert.equal(fitsRecording(AS_READ, CALLED), true);
    assert.equal(fitsRecording([amlodipine, metformin], CALLED), true, "a medicine taken only when needed changes nothing");
    assert.equal(fitsRecording([metformin, paracetamol], CALLED), false);
    assert.equal(fitsRecording([metformin, { ...amlodipine, slots: ["bedtime"] }], CALLED), false);
    assert.equal(fitsRecording([metformin, { ...amlodipine, ends_on: "2027-01-03" }], CALLED), false, "a course that has ended");
    assert.equal(fitsRecording([...AS_READ, reminder("Aspirin", ["after_breakfast"])], CALLED), false);
    assert.equal(fitsRecording([], CALLED), false);
  });
});
