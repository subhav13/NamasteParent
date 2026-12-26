import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import path from "node:path";
import { after, before, describe, it, mock } from "node:test";
import { api } from "./api";
import { brief, byDay, isUrgent, medicineSummary, topicOf, weekOf, type BriefInput } from "./brief";
import { demo } from "./demo/mode";
import { DEMO_PHRASES } from "./demo/phrases";
import { careDay, newerWins, tally } from "./doses";
import { confirmation, reviewForm } from "./prescriptions";
import { zonedDay } from "./schedule";
import type { CallLog, MedicineAnswer } from "./types";

const ZONE = "Asia/Kolkata";
// 8 PM in India: after every demo call of the day.
const NOW = Date.parse("2027-01-08T14:30:00Z");

/** A completed call `daysAgo`, at 10:30 AM in India. */
const call = (daysAgo: number, values: Partial<CallLog> = {}): CallLog => ({
  id: `${daysAgo}-${JSON.stringify(values).length}`,
  created_at: new Date(Date.parse("2027-01-08T05:00:00Z") - daysAgo * 86_400_000).toISOString(),
  status: "completed",
  vitality_score: 100,
  ...values,
});
const forgot = (name: string, dose: MedicineAnswer["dose"]): MedicineAnswer => ({ name, dose, answer: "forgot it" });
const input = (logs: CallLog[], more: Partial<BriefInput> = {}): BriefInput => ({ logs, timeZone: ZONE, now: NOW, ...more });
const titles = (logs: CallLog[], more?: Partial<BriefInput>) => brief(input(logs, more)).reasons.map(({ title }) => title);

describe("what to call about, on the demo's recorded calls", () => {
  before(() => {
    mock.timers.enable({ apis: ["Date"], now: NOW });
    demo.start();
  });
  after(() => {
    demo.stop();
    mock.timers.reset();
  });

  const cardFor = async (index: number) => {
    const parent = (await api.listParents())[index];
    const documents = await api.listDocuments(parent.id);
    return brief({
      logs: await api.getCallLogs(parent.id),
      timeZone: ZONE,
      gender: parent.gender,
      reminders: documents.filter((d) => d.status === "confirmed").flatMap((d) => d.reminders),
    });
  };

  it("names Sunita's forgotten tablet and her knee, with sentences the demo can say", async () => {
    const card = await cardFor(0);
    assert.deepEqual(
      card.reasons.map(({ kind, title, days, say }) => ({ kind, title, days, say })),
      [
        { kind: "missed-dose", title: "Forgot her blood pressure tablet last night", days: ["2027-01-08"], say: DEMO_PHRASES[0] },
        {
          kind: "recurring",
          title: "Knee pain, two days running; stairs are now difficult",
          days: ["2027-01-07", "2027-01-08"],
          say: DEMO_PHRASES[1],
        },
      ],
    );
    assert.equal(card.level, "follow-up");
  });

  it("asks the same of Sunita before the day's call, when the newest one is yesterday's", async () => {
    mock.timers.setTime(Date.parse("2027-01-08T02:00:00Z")); // 7:30 AM in India
    try {
      const card = await cardFor(0);
      assert.match(card.reasons[0].title, /^Forgot her blood pressure tablet on \w+day night$/);
      assert.deepEqual(card.reasons.map(({ say }) => say), [DEMO_PHRASES[0], DEMO_PHRASES[1]]);
    } finally {
      mock.timers.setTime(NOW);
    }
  });

  it("finds nothing worrying for Meenakshi, and the concert with her sister", async () => {
    const card = await cardFor(1);
    assert.deepEqual([card.level, card.reasons], ["clear", []]);
    assert.match(card.nice ?? "", /concert|music event.*sister/i);
  });

  it("names Basanti's forgotten Amlodipine once the prescription is confirmed, and not before", async () => {
    assert.deepEqual((await cardFor(2)).reasons, []);
    const parent = (await api.listParents())[2];
    const [sample] = await api.listDocuments(parent.id);
    await api.confirmDocument(parent.id, sample.id, confirmation(reviewForm(sample, zonedDay(new Date(), ZONE))));
    try {
      const card = await cardFor(2);
      assert.deepEqual(card.reasons.map(({ title }) => title), ["Forgot Amlodipine this morning"]);
      assert.equal(card.reasons[0].say, "Did you take your morning medicine after breakfast?");
    } finally {
      await api.deleteDocument(parent.id, sample.id);
    }
  });
});

describe("the reasons", () => {
  it("does not call one day's worry recurring, however often it was said that day", () => {
    const [reason] = brief(input([call(0, { concerns: ["knee pain", "knee is sore"] })])).reasons;
    assert.deepEqual([reason.kind, reason.title, reason.days.length], ["new-worry", "Knee pain", 1]);
    assert.equal(brief(input([call(0, { concerns: ["knee pain"] }), call(0, { concerns: ["knee pain"] })])).reasons[0].kind, "new-worry");
  });

  it("groups a worry by topic across days, and says how often", () => {
    const logs = [
      call(0, { concerns: ["headache in the evening"] }),
      call(2, { concerns: ["head ache"] }),
      call(5, { concerns: ["migraine"] }),
    ];
    assert.deepEqual(titles(logs), ["Headache on 3 of the last 7 days"]);
    // Older than a week before the newest call, it is not part of it.
    assert.deepEqual(titles([logs[0], call(9, { concerns: ["head ache"] })]), ["Headache in the evening"]);
  });

  it("keeps what fits no topic in its own words", () => {
    assert.deepEqual(titles([call(0, { concerns: ["a cough"] }), call(1, { concerns: ["A cough."] })]), [
      "A cough, two days running",
    ]);
    assert.equal(topicOf("a cough"), null);
    assert.equal(topicOf("she came back from the market"), null);
    assert.notEqual(topicOf("trouble falling asleep"), "fall");
  });

  it("drops a single worry from an earlier day", () => {
    assert.deepEqual(titles([call(0, {}), call(2, { concerns: ["fatigue"] })]), []);
  });

  it("puts urgent words first, with no more than three reasons", () => {
    const logs = [
      call(0, {
        concerns: ["chest pain since morning", "a cough"],
        medicine_status: "missed",
        medicine_answers: [forgot("Amlodipine", "breakfast")],
        skipped_meals: ["lunch"],
        mood: "low",
      }),
    ];
    const card = brief(input(logs));
    assert.deepEqual(card.reasons.map(({ kind }) => kind), ["urgent", "missed-dose", "new-worry"]);
    assert.equal(card.reasons[0].title, "Chest pain since morning");
    assert.equal(card.level, "follow-up");
  });

  it("knows urgent words, and what was denied", () => {
    for (const worry of ["chest pain", "difficulty breathing", "she fell in the bathroom", "felt faint", "slurred speech"]) {
      assert.ok(isUrgent(worry), worry);
    }
    for (const worry of ["no chest pain", "fell asleep late", "difficulty climbing stairs", "without any breathlessness"]) {
      assert.ok(!isUrgent(worry), worry);
    }
  });

  it("never tells anyone to take or skip a medicine", () => {
    const logs = [call(0, { medicine_status: "missed", medicine_answers: [forgot("Amlodipine", "breakfast")] })];
    for (const reason of brief(input(logs)).reasons) assert.match(reason.say, /\?$/);
  });

  it("shows a missed dose only while it is new or repeated", () => {
    const missed = (daysAgo: number) =>
      call(daysAgo, { medicine_status: "missed", medicine_answers: [forgot("Amlodipine", "breakfast")] });
    assert.deepEqual(titles([call(0), missed(3)]), []);
    assert.deepEqual(titles([call(0), missed(2), missed(3)]), ["Forgot Amlodipine on 2 of the last 7 days"]);
  });

  it("does not report a dose that a later call that day found taken", () => {
    const morning = call(0, { medicine_status: "missed", medicine_answers: [forgot("Amlodipine", "breakfast")] });
    const later = {
      ...call(0, { medicine_status: "taken", medicine_answers: [{ name: "Amlodipine", dose: "breakfast", answer: "took it" }] }),
      created_at: new Date(Date.parse(morning.created_at) + 3_600_000).toISOString(),
    };
    assert.deepEqual(titles([later, morning]), []);
    assert.equal(weekOf(input([later, morning])).at(-1)!.medicines.text, "taken");
  });

  it("dates a dose by when it was due, not by the call", () => {
    const at = (dose: MedicineAnswer["dose"], more?: Partial<BriefInput>) =>
      titles([call(0, { medicine_status: "missed", medicine_answers: [forgot("vitamin D", dose)] })], {
        gender: "male",
        ...more,
      })[0];
    // The call was at 10:30 AM.
    assert.equal(at("breakfast"), "Forgot his vitamin D this morning");
    assert.equal(at("dinner"), "Forgot his vitamin D last night");
    assert.equal(at("lunch"), "Forgot his vitamin D yesterday afternoon");
    assert.equal(at("not said"), "Forgot his vitamin D today");
    // Seen two days later, it is no longer "last night".
    assert.match(at("dinner", { now: NOW + 2 * 86_400_000 }) ?? "", /^Forgot his vitamin D on \w+day night$/);
  });

  it("says a visit is coming only within three days", () => {
    const visit = (ends_on: string) => ({ kind: "follow_up" as const, title: "Sugar test", strength: "", slots: [], starts_on: "2027-01-01", ends_on });
    assert.deepEqual(titles([call(0)], { reminders: [visit("2027-01-09")] }), ["A visit to the doctor tomorrow: Sugar test"]);
    assert.deepEqual(titles([call(0)], { reminders: [visit("2027-01-12")] }), []);
    assert.deepEqual(titles([call(0)], { reminders: [visit("2027-01-07")] }), []);
    assert.deepEqual(titles([], { reminders: [visit("2027-01-08")] }), ["A visit to the doctor today: Sugar test"]);
  });

  it("does not read old news as today's", () => {
    const old = [call(4, { skipped_meals: ["lunch"], mood: "low" })];
    const card = brief(input(old));
    assert.deepEqual([card.level, card.reasons, card.nice], ["stale", [], null]);
    assert.deepEqual(card.notes, ["The last check-in was 4 days ago.", "Skipped: lunch."]);
    assert.deepEqual(brief(input([call(4)])).notes[1], "Nothing worrying was mentioned in it.");
    assert.equal(brief(input([call(4, { concerns: ["knee pain"] })])).level, "follow-up");
  });

  it("never flags a parent without saying why", () => {
    const card = brief(input([call(0, { medicine_status: "partial" })]));
    assert.deepEqual([card.level, card.reasons], ["watch", []]);
    assert.deepEqual(card.notes, ["Some medicines may not have been taken."]);
  });

  it("says when the latest try did not reach them", () => {
    const missed = call(0, { status: "failed", failure_reason: "not_answered" });
    assert.deepEqual(brief(input([missed, call(1)])).notes, ["The latest check-in did not reach them."]);
    assert.deepEqual(brief(input([])), { level: "none", reasons: [], nice: null, notes: [] });
  });
});

describe("the week", () => {
  it("tells apart no call, no answer, not asked and missed, and none of the gaps is good", () => {
    const logs = [
      call(0, { medicine_status: "unknown", mood: "Unknown" }),
      call(1, { medicine_status: "missed", sleep: "not very well" }),
      call(2, { status: "failed", failure_reason: "not_answered" }),
    ];
    const week = weekOf(input(logs));
    assert.deepEqual(week.map(({ day }) => day.slice(-2)), ["02", "03", "04", "05", "06", "07", "08"]);
    assert.deepEqual(week.slice(-3).map(({ call: c }) => c), ["no answer", "answered", "answered"]);
    assert.equal(week[0].medicines.text, "no call");
    assert.equal(week.at(-1)!.medicines.text, "not asked");
    assert.equal(week.at(-2)!.medicines.text, "missed");
    assert.equal(week.at(-2)!.sleep.text, "poorly");
    for (const view of week) {
      if (view.call !== "answered") {
        for (const cell of [view.mood, view.meals, view.medicines, view.sleep]) assert.equal(cell.state, "gap");
      }
    }
  });

  it("counts medicine days only among those asked", () => {
    const logs = [
      call(0, { medicine_status: "taken" }),
      call(1, { medicine_status: "missed" }),
      call(2, { medicine_status: "taken" }),
      call(3, { medicine_status: "taken" }),
      call(4, { medicine_status: "unknown" }),
    ];
    assert.equal(medicineSummary(weekOf(input(logs))), "Taken on 3 of the 4 days we asked.");
    assert.equal(medicineSummary(weekOf(input([]))), "Not asked about medicines on any of these days.");
  });
});

// The server's own rules, on the same cases: see medicine_agreement.json.
const agreement = JSON.parse(
  readFileSync(path.join(import.meta.dirname, "../../../backend/tests/fixtures/medicine_agreement.json"), "utf8"),
) as {
  cases: { said: MedicineAnswer["answer"][]; status: string; pending: string[]; vitality: number; headline: string }[];
  merges: { calls: MedicineAnswer[][]; status: string; taken: string[]; pending: string[] }[];
  days: [moment: string, timeZone: string, day: string][];
};

describe("the card's flag agrees with the chart", () => {
  for (const { said, status, pending, vitality, headline } of agreement.cases) {
    it(`${said.join(" then ")}: ${headline}`, () => {
      const answers = said.map((answer, index) => ({ name: "BP tablet", dose: (["dinner", "breakfast"] as const)[index], answer }));
      const saved = call(0, { medicine_status: status, medicines_pending: pending, vitality_score: vitality, medicine_answers: answers });
      const card = brief(input([saved]));
      assert.equal(card.level, headline);
      assert.equal(card.reasons.some(({ kind }) => kind === "missed-dose"), said.includes("forgot it") || said.includes("refused it"));
    });
  }
});

describe("the card adds calls up as the server does", () => {
  for (const { calls, status, taken, pending } of agreement.merges) {
    it(`${calls.map((c) => c.map((a) => `${a.name} ${a.dose} ${a.answer}`).join(", ") || "nothing").join(" then ")}`, () => {
      const together = calls.reduce((older, newer) => newerWins(older, newer), [] as MedicineAnswer[]);
      const found = tally(together);
      assert.deepEqual([found.status, found.taken, found.pending], [status, taken, pending]);
      const logs = calls.map((answers, index) => ({
        ...call(0),
        id: String(index),
        created_at: new Date(NOW - (calls.length - index) * 60_000).toISOString(),
        medicine_answers: answers,
        ...(({ status: s, taken: t, pending: p }) => ({ medicine_status: s, medicines_taken: t, medicines_pending: p }))(tally(answers)),
      }));
      assert.equal(byDay(logs.toReversed(), ZONE)[0].medicineStatus, status);
    });
  }

  it("counts a call before 4 AM towards the day before", () => {
    for (const [moment, timeZone, day] of agreement.days) assert.equal(careDay(new Date(moment), timeZone), day, moment);
  });
});
