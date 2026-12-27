import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  chosen,
  confirmation,
  fileProblem,
  longDate,
  printedLine,
  reminderText,
  reviewForm,
  reviewProblem,
  shownReading,
  timingNote,
} from "./prescriptions";
import type { CareDocument, Choice, ReadLine, ReadMedicine, Reminder } from "./types";

const TODAY = "2026-10-05";

const read = (changes: Partial<ReadMedicine> = {}): ReadMedicine => ({
  name: "Metformin",
  strength: "500 mg",
  frequency: "1-0-1",
  food: "After food",
  duration: "30 days",
  unsure: [],
  slots: ["after_breakfast", "after_dinner"],
  timing_note: "",
  days: 30,
  ...changes,
});

const document = (changes: Partial<CareDocument> = {}): CareDocument => ({
  id: "d1",
  kind: "prescription",
  status: "review",
  created_at: "2026-10-05T04:00:00+00:00",
  draft: {
    medicines: [read(), read({ name: "Paracetamol", frequency: "SOS", slots: [], timing_note: "as_needed", days: null })],
    follow_up: { printed: "12/10/2026", date: "2026-10-12", note: "Sugar test", unsure: false },
    partial: false,
  },
  reminders: [],
  ...changes,
});

const reminder = (changes: Partial<Reminder> = {}): Reminder => ({
  kind: "medicine",
  title: "Metformin",
  strength: "500 mg",
  slots: ["after_dinner"],
  starts_on: "2026-10-01",
  ends_on: null,
  ...changes,
});

describe("checking a prescription", () => {
  it("starts from what was read, and sends what the family left", () => {
    const form = reviewForm(document(), TODAY);
    assert.equal(reviewProblem(form, TODAY, "prescription"), undefined);
    form.medicines[0].slots = ["after_dinner", "before_breakfast"];
    form.medicines[0].name = "  Metformin SR ";
    assert.deepEqual(confirmation(form), {
      medicines: [
        { name: "Metformin SR", strength: "500 mg", slots: ["before_breakfast", "after_dinner"], days: 30 },
        { name: "Paracetamol", strength: "500 mg", slots: [], days: null },
      ],
      follow_up: { date: "2026-10-12", note: "Sugar test" },
    });
  });

  it("starts a change from what was confirmed, not from what was read", () => {
    const confirmed = document({
      status: "confirmed",
      reminders: [
        reminder({ title: "Metformin", ends_on: "2026-10-14" }),
        reminder({ title: "Finished", ends_on: "2026-10-01" }),
        reminder({ kind: "follow_up", title: "Eye test", slots: [], ends_on: "2026-10-04" }),
      ],
    });
    const form = reviewForm(confirmed, TODAY);
    assert.deepEqual(form.medicines.map(({ name, days }) => [name, days]), [["Metformin", "10"], ["Finished", "1"]]);
    assert.equal(form.medicines[0].read?.frequency, "1-0-1");
    assert.deepEqual([form.followUpDate, form.followUpNote], ["", "Eye test"], "a past visit needs a new date");
  });

  it("does not offer a follow-up date that has passed", () => {
    assert.equal(reviewForm(document(), "2026-10-13").followUpDate, "");
    assert.equal(reviewForm(document(), "2026-10-12").followUpDate, "2026-10-12");
  });

  it("says what is missing", () => {
    const form = reviewForm(document(), TODAY);
    const [first] = form.medicines;
    const problem = (changes: object, kind: CareDocument["kind"] = "prescription") =>
      reviewProblem({ ...form, ...changes }, TODAY, kind) ?? "";
    assert.match(problem({ medicines: [{ ...first, name: " " }] }), /needs a name/);
    for (const days of ["0", "366", "2.5", "ten"]) assert.match(problem({ medicines: [{ ...first, days }] }), /whole number/);
    assert.match(problem({ medicines: Array(13).fill(first) }), /At most 12/);
    assert.match(problem({ followUpDate: "2026-10-04" }), /already passed/);
    assert.match(problem({ medicines: [], followUpDate: "" }), /nothing to confirm/);
    assert.equal(problem({ medicines: [] }), "", "a follow-up alone is enough");
    assert.equal(problem({ medicines: [], followUpDate: "" }, "lab_report"), "", "a lab report can just be kept");
  });

  it("explains a medicine without a time", () => {
    const [timed, needed] = reviewForm(document(), TODAY).medicines;
    assert.equal(timingNote(timed), undefined);
    assert.match(timingNote(needed) ?? "", /only when needed/);
    assert.match(timingNote({ ...needed, read: undefined }) ?? "", /No time chosen/);
    assert.equal(printedLine(needed.read!), "SOS · After food · 30 days");
  });
});

describe("a confirmed reminder", () => {
  it("is described in words, with dates that cannot be misread", () => {
    assert.equal(longDate("2026-10-03"), "3 October 2026");
    const twice = reminder({ slots: ["after_dinner", "after_breakfast"], ends_on: "2026-11-03" });
    assert.equal(reminderText(twice, TODAY), "After breakfast and after dinner, until 3 November 2026");
    assert.equal(reminderText(reminder(), TODAY), "After dinner");
    assert.equal(reminderText(reminder({ slots: [], ends_on: "2026-10-09" }), TODAY), "Not asked about");
    assert.equal(reminderText(reminder({ ends_on: "2026-10-04" }), TODAY), "Finished on 4 October 2026");
    assert.equal(reminderText(reminder({ kind: "follow_up", ends_on: "2026-10-12" }), TODAY), "On 12 October 2026");
  });
});

describe("choosing a file", () => {
  it("refuses what the server would refuse, before sending it", () => {
    assert.equal(fileProblem({ type: "image/jpeg", size: 10 * 1024 * 1024 }), undefined);
    assert.match(fileProblem({ type: "image/heic", size: 5 }) ?? "", /PDF, a JPEG or a PNG/);
    assert.match(fileProblem({ type: "application/pdf", size: 10 * 1024 * 1024 + 1 }) ?? "", /10 MB/);
  });
});

const line = (changes: Partial<ReadLine> = {}): ReadLine => ({
  name: "Metformin",
  strength: "500 mg",
  frequency: "1-0-1",
  food: "After food",
  duration: "30 days",
  slots: ["after_breakfast", "after_dinner"],
  timing_note: "",
  days: 30,
  ...changes,
});

/** Read twice: the second line differs in strength, and only one reader saw the third. */
const twice = (status: CareDocument["status"] = "review"): CareDocument =>
  document({
    status,
    draft: {
      medicines: [
        read({ check: "same" }),
        read({ name: "Amlodipine", strength: "5 mg", check: "differ", differs: ["strength"], other: line({ name: "Amlodipine", strength: "50 mg" }) }),
        read({ name: "Paracetamol", check: "only_first", slots: [], days: null }),
      ],
      follow_up: { printed: "", date: null, note: "", unsure: false },
      partial: false,
      second: { by: "gemma4", why_not: null, also: ["Telma"] },
    },
  });

const answerAll = (form: ReturnType<typeof reviewForm>, amlodipine: Choice = "second") => ({
  ...form,
  medicines: form.medicines.map((row) =>
    row.name === "Metformin" ? row : row.read?.check === "differ" ? chosen(row, amlodipine) : { ...row, answer: "checked" as const },
  ),
});

describe("a line two readers did not agree on", () => {
  it("starts with nothing chosen, and cannot be confirmed", () => {
    const form = reviewForm(twice(), TODAY);
    assert.deepEqual(form.open, [1, 2]);
    assert.deepEqual([form.medicines[1].strength, form.medicines[1].answer], ["", undefined]);
    assert.deepEqual(form.medicines[1].slots, ["after_breakfast", "after_dinner"], "what agrees stays");
    assert.equal(reviewProblem(form, TODAY, "prescription"), "Choose a reading for Amlodipine.");
    assert.equal(confirmation(form).answers, undefined);
  });

  it("says beside the fields what the chosen reading says, not the one passed over", () => {
    const other = line({ frequency: "SOS", slots: [], timing_note: "as_needed" });
    const row = { ...reviewForm(twice(), TODAY).medicines[1], read: read({ check: "differ", differs: ["times"], other }) };
    assert.equal(printedLine(shownReading(chosen(row, "first"))!), "1-0-1 · After food · 30 days");
    assert.equal(printedLine(shownReading(chosen(row, "second"))!), "SOS · After food · 30 days");
    assert.match(timingNote(chosen(row, "second"))!, /only when needed/i);
    assert.equal(shownReading(chosen(row, "typed")), undefined);
    assert.equal(timingNote(chosen(row, "typed")), "No time chosen, so nobody will ask about it.");
  });

  it("takes the reading the family chooses, and asks for the other line to be ticked", () => {
    const form = reviewForm(twice(), TODAY);
    form.medicines[1] = chosen(form.medicines[1], "second");
    assert.equal(form.medicines[1].strength, "50 mg");
    assert.match(reviewProblem(form, TODAY, "prescription")!, /^Only one reader saw Paracetamol\./);
    form.medicines[2].answer = "checked";
    assert.equal(reviewProblem(form, TODAY, "prescription"), undefined);
    const sent = confirmation(form);
    assert.equal(sent.medicines[1].strength, "50 mg");
    assert.deepEqual(sent.answers, [{ row: 1, choice: "second" }, { row: 2, choice: "checked" }]);
  });

  it("leaves empty what has to be typed, and only that", () => {
    const row = reviewForm(twice(), TODAY).medicines[1];
    const typed = chosen(row, "typed");
    assert.deepEqual([typed.name, typed.strength, typed.answer], ["Amlodipine", "", "typed"]);
    assert.equal(chosen(typed, "first").strength, "5 mg");
  });

  it("says a line was removed, even when another is added in its place", () => {
    const form = answerAll(reviewForm(twice(), TODAY));
    const added = { key: 9, name: "Telma", strength: "40 mg", slots: [], days: "" };
    const without = { ...form, medicines: [...form.medicines.filter((row) => row.place !== 2), added] };
    assert.deepEqual(confirmation(without).answers, [{ row: 1, choice: "second" }, { row: 2, choice: "removed" }]);
  });

  it("is not asked about again once it was confirmed", () => {
    const form = reviewForm(
      { ...twice("confirmed"), reminders: [reminder({ title: "Amlodipine", strength: "50 mg" })] },
      TODAY,
    );
    assert.deepEqual(form.open, []);
    assert.equal(reviewProblem(form, TODAY, "prescription"), undefined);
  });
});
