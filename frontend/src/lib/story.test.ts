import assert from "node:assert/strict";
import { describe, it } from "node:test";
import data from "./demo/data.json";
import { move, matchesRecording, START, STEP_ORDER, type Move, type Story } from "./demo/story";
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

describe("the demo's story", () => {
  it("goes through six steps, and stops at the form until the visitor confirms", () => {
    assert.deepEqual(STEP_ORDER, ["clue", "paper", "decide", "told", "call", "yours"]);
    assert.equal(walk([next, next, next, next]).step, "decide");
    const told = walk([next, next, { type: "confirm", reminders: AS_READ }]);
    assert.deepEqual(told, { step: "told", confirmed: AS_READ });
    assert.deepEqual(walk([next, next, next], told), { step: "yours", confirmed: AS_READ });
  });

  it("cannot be confirmed from anywhere but the form", () => {
    for (const moves of [[], [next]] as Move[][]) {
      assert.deepEqual(walk([...moves, { type: "confirm", reminders: AS_READ }]), walk(moves));
    }
  });

  it("goes back, and forgets the confirmation on the way back to the form", () => {
    const end = walk([next, next, { type: "confirm", reminders: AS_READ }, next, next]);
    assert.deepEqual(walk([back, back, back], end), { step: "decide" });
    assert.deepEqual(walk([back, back, back], walk([back, back], end)), { step: "clue" });
  });

  it("knows whether the visitor confirmed what the recording asks about", () => {
    const [metformin, amlodipine, paracetamol] = AS_READ;
    assert.equal(matchesRecording(AS_READ, CALLED), true);
    assert.equal(matchesRecording([amlodipine, metformin], CALLED), true, "a medicine taken only when needed changes nothing");
    assert.equal(matchesRecording([metformin, paracetamol], CALLED), false);
    assert.equal(matchesRecording([metformin, { ...amlodipine, slots: ["bedtime"] }], CALLED), false);
    assert.equal(matchesRecording([metformin, { ...amlodipine, ends_on: "2027-01-03" }], CALLED), false, "a course that has ended");
    assert.equal(matchesRecording([...AS_READ, reminder("Aspirin", ["after_breakfast"])], CALLED), false);
    assert.equal(matchesRecording([], CALLED), false);
  });
});
