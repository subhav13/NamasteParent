import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import path from "node:path";
import { after, before, describe, it, mock } from "node:test";
import { api } from "./api";
import { brief, isUrgent, urgencyRules, medicineSummary, talkedSince, topicOf, weekOf, weeklyCount, type BriefInput } from "./brief";
import { demo } from "./demo/mode";
import { addToDay, careDay, medicineDays, newerWins, tally, type MedicineDay } from "./doses";
import { confirmation, reviewForm } from "./prescriptions";
import { english } from "./sentences";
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
        { kind: "missed-dose", title: "Forgot her blood pressure tablet last night", days: ["2027-01-08"], say: "dinner-after" },
        {
          kind: "recurring",
          title: "Knee pain, two days running; stairs are now difficult",
          days: ["2027-01-07", "2027-01-08"],
          say: "knee-stairs",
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
      assert.deepEqual(card.reasons.map(({ say }) => say), ["dinner-after", "knee-stairs"]);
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
      assert.deepEqual([card.reasons[0].say, card.reasons[0].tablet], ["breakfast-after", "Amlodipine"]);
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

  // Both columns of one table: what must send a family to the phone at once, and what must not.
  const URGENCY: [urgent: boolean, worries: string[]][] = [
    [
      true,
      [
        "chest pain", "pain in her chest", "heaviness in chest", "chest hurts", "her chest is hurting",
        "difficulty breathing", "breathing difficulty", "could not breathe", "heart attack",
        "fall in the bathroom", "fall in bathroom yesterday", "recent fall", "slipped in the bathroom",
        "she fell in the bathroom", "had a fall", "fell out of bed", "weakness on left side",
        "blacked out", "vomiting blood", "felt faint", "slurred speech", "does not want to live",
        "not sleeping due to chest pain", "no relief from chest pain", "no appetite and chest pain",
      ],
    ],
    [
      false,
      [
        "fell ill last week", "fell sick", "her sugar fell", "sugar level fell to 90", "fell asleep late",
        "trouble falling asleep", "hair fall", "it slipped her mind", "difficulty climbing stairs",
        "no chest pain", "denies any chest pain", "no complaints of chest pain", "no chest pain or trouble breathing", "without any breathlessness", "did not fall",
        "she didn't faint",
      ],
    ],
  ];
  for (const [urgent, worries] of URGENCY) {
    for (const worry of worries) {
      it(`${urgent ? "is urgent" : "is not urgent"}: ${worry}`, () => assert.equal(isUrgent(worry), urgent));
    }
  }

  it("asks about a fall as a fall, and does not call an illness one", () => {
    assert.equal(topicOf("fall in the bathroom"), "fall");
    assert.notEqual(topicOf("fell ill with a cold"), "fall");
  });

  it("never tells anyone to take or skip a medicine", () => {
    const logs = [call(0, { medicine_status: "missed", medicine_answers: [forgot("Amlodipine", "breakfast")] })];
    for (const reason of brief(input(logs)).reasons) assert.match(english(reason.say), /\?$/);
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
    assert.equal(weekOf(input([later, morning])).at(-1)!.medicines.text, "reported taken (unverified)");
  });

  it("dates a dose by the day the server gave it, not by the call", () => {
    const at = (dose: MedicineAnswer["dose"], day?: string, more?: Partial<BriefInput>) =>
      titles([call(0, { medicine_status: "missed", medicine_answers: [{ ...forgot("vitamin D", dose), day }] })], {
        gender: "male",
        ...more,
      })[0];
    // The call was at 10:30 AM on the 8th.
    assert.equal(at("breakfast", "2027-01-08"), "Forgot his vitamin D this morning");
    assert.equal(at("dinner", "2027-01-07"), "Forgot his vitamin D last night");
    assert.equal(at("lunch", "2027-01-07"), "Forgot his vitamin D yesterday afternoon");
    assert.equal(at("not said"), "Forgot his vitamin D today");
    // Seen two days later, it is no longer "last night".
    assert.match(at("dinner", "2027-01-07", { now: NOW + 2 * 86_400_000 }) ?? "", /^Forgot his vitamin D on \w+day night$/);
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
    assert.equal(week.at(-2)!.sleep.text, "not very well");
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
    assert.equal(medicineSummary(weekOf(input(logs))), "Reported taken (unverified) on 3 of the 4 days we asked.");
    assert.equal(medicineSummary(weekOf(input([]))), "Not asked about medicines on any of these days.");
  });
});

describe("a dose is a medicine, a meal and a day", () => {
  const dose = (name: string, answer: MedicineAnswer["answer"], day = "2027-01-08"): MedicineAnswer =>
    ({ name, dose: "breakfast", answer, day });
  const today = (values: Partial<CallLog>) => weekOf(input([call(0, values)])).at(-1)!.medicines;

  it("never gives chart credit for a response or hides a historical result", () => {
    assert.deepEqual(today({ medicine_status: "unknown", medicine_answers: [dose("Metformin", "not verified")] }),
      { state: "gap", text: "asked, not verified" });
    assert.equal(today({ medicine_status: "taken", medicine_answers: [dose("Metformin", "took it")] }).state, "good");
  });

  it("is not known while a dose that was asked about has no answer, and is never green", () => {
    const answers = [dose("Metformin", "took it"), dose("Amlodipine", "no answer")];
    assert.deepEqual(today({ medicine_status: "unknown", medicines_taken: ["Metformin"], medicine_answers: answers }), {
      state: "gap",
      text: "not known",
    });
    const card = brief(input([call(0, { medicine_status: "unknown", medicine_answers: answers })]));
    assert.deepEqual([card.level, card.nice], ["unknown", null]);
  });

  it("is counted as not known, never as not asked", () => {
    const silent = call(0, { medicine_status: "unknown", medicine_answers: [dose("Amlodipine", "no answer")] });
    const taken = call(1, { medicine_status: "taken", medicine_answers: [dose("Amlodipine", "took it", "2027-01-07")] });
    assert.equal(medicineSummary(weekOf(input([silent]))), "Not known on one day.");
    assert.equal(medicineSummary(weekOf(input([silent, taken]))), "Reported taken (unverified) on the one day we know of. Not known on one day.");
  });

  it("is taken once a later call hears the rest", () => {
    const morning = call(0, { medicine_status: "unknown", medicine_answers: [dose("Metformin", "took it"), dose("Amlodipine", "no answer")] });
    const later = { ...call(0, { medicine_status: "taken", medicine_answers: [dose("Amlodipine", "took it")] }), id: "later", created_at: new Date(Date.parse("2027-01-08T11:00:00Z")).toISOString() };
    assert.equal(weekOf(input([later, morning])).at(-1)!.medicines.text, "reported taken (unverified)");
  });

  it("keeps a miss that was heard of without a dose", () => {
    const saved = call(0, { medicine_status: "missed", medicine_answers: [dose("Amlodipine", "no answer")] });
    assert.deepEqual(titles([saved]), ["Missed a medicine today", "We don't know if they took Amlodipine this morning"]);
  });

  it("keeps a miss that named no dose through a later call that heard nothing", () => {
    const morning = call(0, { medicine_status: "missed" });
    const evening = {
      ...call(0, { medicine_status: "unknown", medicine_answers: [dose("Amlodipine", "no answer")] }),
      id: "evening",
      created_at: "2027-01-08T11:00:00.000Z",
    };
    assert.equal(weekOf(input([evening, morning])).at(-1)!.medicines.text, "missed");
    assert.deepEqual(titles([evening, morning]), ["Missed a medicine today", "We don't know if they took Amlodipine this morning"]);
  });

  it("keeps last night's forgotten tablet when tonight's is taken", () => {
    const night = (answer: MedicineAnswer["answer"], day: string): MedicineAnswer => ({ name: "BP tablet", dose: "dinner", answer, day });
    const morning = call(0, { medicine_status: "missed", medicine_answers: [night("forgot it", "2027-01-07")] });
    const evening = { ...call(0, { medicine_status: "taken", medicine_answers: [night("took it", "2027-01-08")] }), id: "evening", created_at: "2027-01-08T16:00:00.000Z" };
    const card = brief(input([evening, morning], { now: Date.parse("2027-01-08T17:00:00Z") }));
    assert.deepEqual(card.reasons.map(({ title }) => title), ["Forgot BP tablet last night"]);
  });
});

describe("mood and sleep are coloured by the note's grade", () => {
  const cell = (row: "mood" | "sleep", values: Partial<CallLog>) => weekOf(input([call(0, values)])).at(-1)![row];

  it("takes the colour from the grade, whatever the words say", () => {
    assert.deepEqual(cell("sleep", { sleep: "Did not sleep well due to knee pain", sleep_score: 2 }), { state: "watch", text: "poor" });
    assert.deepEqual(cell("sleep", { sleep: "slept well without any disturbance", sleep_score: 4 }), { state: "good", text: "well" });
    assert.deepEqual(cell("mood", { mood: "not feeling well", mood_score: 1 }), { state: "watch", text: "very low" });
    assert.deepEqual(cell("mood", { mood: "okay", mood_score: 3 }), { state: "plain", text: "okay" });
  });

  it("shows ungraded words as they are, and never as good news", () => {
    for (const words of ["not feeling well", "not good", "crying", "scared", "doing well", "very happy"]) {
      for (const grade of [undefined, 0, 7]) {
        assert.deepEqual(cell("mood", { mood: words, mood_score: grade }), { state: "plain", text: words });
        assert.deepEqual(cell("sleep", { sleep: words, sleep_score: grade }), { state: "plain", text: words });
      }
    }
    assert.equal(cell("mood", { mood: "Unknown", mood_score: 0 }).state, "gap");
  });

  it("flags a low grade on the card", () => {
    const card = brief(input([call(0, { mood: "not feeling well", mood_score: 2 })]));
    assert.deepEqual([card.level, card.reasons.map(({ title }) => title)], ["watch", ["Sounded low"]]);
    // A sad worry from an earlier day is not on the card, so it does not stand in for today's grade.
    const later = brief(input([call(0, { mood_score: 1 }), call(3, { concerns: ["feeling lonely"] })]));
    assert.deepEqual(later.reasons.map(({ title }) => title), ["Sounded low"]);
  });
});

describe("urgent news stays until someone has talked since", () => {
  const chest = call(1, { concerns: ["chest pain since morning"], vitality_score: 70 });
  const ordinary = call(0, { breakfast_items: ["idli"] });
  const heard = Date.parse(chest.created_at);
  const talk = (ms: number, day = careDay(new Date(ms), ZONE)) => ({ day, created_at: new Date(ms).toISOString() });
  const HOUR = 3_600_000;

  it("keeps yesterday's chest pain on the card after an ordinary call", () => {
    const card = brief(input([ordinary, chest]));
    assert.deepEqual(card.reasons.map(({ kind, title, days }) => [kind, title, days]), [
      ["urgent", "Chest pain since morning", ["2027-01-07"]],
    ]);
    assert.deepEqual([card.level, card.nice], ["follow-up", null]);
  });

  it("also after a call that said little, or nothing, and in the family's note", () => {
    const card = brief(input([call(0, { vitality_score: null }), chest]));
    assert.equal(card.level, "follow-up");
  });

  it("drops it once the family has talked after that check-in, and not for a talk before it", () => {
    const open = (talks: BriefInput["talks"]) => brief(input([ordinary, chest], { talks })).reasons.length;
    assert.equal(open([talk(heard + HOUR)]), 0);
    assert.equal(open([talk(heard - HOUR)]), 1);
    // A day filled in afterwards, from before the check-in, is no talk about it.
    assert.equal(open([talk(NOW, "2027-01-06")]), 1);
  });

  it("is gone after a week", () => {
    assert.deepEqual(titles([ordinary, call(8, { concerns: ["chest pain"] })]), []);
  });

  it("counts a talk only when it came after the news", () => {
    const [reason] = brief(input([chest])).reasons;
    assert.equal(talkedSince(reason, [talk(heard - 1)]), false);
    assert.equal(talkedSince(reason, [talk(heard)]), false);
    assert.equal(talkedSince(reason, [talk(heard + 1)]), true);
    // With no moment saved, only a later day can be known to be after it.
    assert.equal(talkedSince(reason, [{ day: "2027-01-07" }]), false);
    assert.equal(talkedSince(reason, [{ day: "2027-01-08" }]), true);
  });

  it("takes the moment of the call that said it, not of a later one that day", () => {
    const said = call(0, { concerns: ["chest pain"] });
    const later = { ...call(0, { breakfast_items: ["idli"] }), created_at: new Date(Date.parse(said.created_at) + 3 * HOUR).toISOString() };
    const talks = [talk(Date.parse(said.created_at) + HOUR)];
    assert.equal(talkedSince(brief(input([later, said])).reasons[0], talks), true);
  });
});

describe("small things the card must not get wrong", () => {
  it("never reads as more days than the aim allows", () => {
    assert.equal(weeklyCount(5, 3), "You talked on 5 days this week. Your aim is 3: done.");
    assert.equal(weeklyCount(3, 3), "You talked on 3 days this week. Your aim is 3: done.");
    assert.equal(weeklyCount(1, 3), "You talked on 1 day this week. Your aim is 3, with 2 to go.");
    assert.equal(weeklyCount(0, 1), "You talked on 0 days this week. Your aim is 1, with 1 to go.");
  });

  it("shows a medicine saved without a name, and does not fail on it", () => {
    for (const name of ["", "  "]) {
      const saved = call(0, {
        medicine_status: "missed",
        medicines_pending: [name],
        medicine_answers: [{ ...forgot(name, "dinner"), day: "2027-01-07" }],
      });
      assert.deepEqual(titles([saved]), ["Forgot a medicine last night"]);
      assert.deepEqual(titles([call(0, { medicine_status: "missed", medicines_pending: [name] })]), ["Missed a medicine today"]);
    }
  });

  it("offers company as something nice only when it is plainly that", () => {
    const nice = (social_isolation_check: string) => brief(input([call(0, { social_isolation_check })])).nice;
    for (const company of ["Attending a concert with her sister this evening", "Her neighbour visited", "Had visitors today", "Son called"]) {
      assert.equal(nice(company), company);
    }
    for (const alone of [
      "Has not met anyone this week", "Did not talk to any neighbours", "No visitors today", "No", "False",
      "Misses her son", "Lives alone", "Feels lonely though family is nearby", "Argued with her son",
      "Her daughter hasn't called", "Worried about her son",
    ]) {
      assert.equal(nice(alone), null, alone);
    }
  });
});

// The server's own rules, on the same cases: see medicine_agreement.json.
const agreement = JSON.parse(
  readFileSync(path.join(import.meta.dirname, "../../../backend/tests/fixtures/medicine_agreement.json"), "utf8"),
) as {
  cases: { said: MedicineAnswer["answer"][]; status: string; pending: string[]; vitality: number; headline: string }[];
  merges: { calls: MedicineAnswer[][]; status: string; taken: string[]; pending: string[] }[];
  by_day: {
    name: string;
    calls: { at: string; answers: MedicineAnswer[]; heard?: string }[];
    days: Record<string, string>;
  }[];
  days: [moment: string, timeZone: string, day: string][];
};

describe("each answer counts on the day of its dose, as on the server", () => {
  for (const { name, calls, days } of agreement.by_day) {
    it(name, () => {
      const logs = calls.map(({ at, answers, heard }, index) => {
        const { status, taken, pending } = tally(answers, heard);
        return {
          ...call(0),
          id: String(index),
          created_at: new Date(at).toISOString(),
          medicine_answers: answers,
          medicine_status: status,
          medicines_taken: taken,
          medicines_pending: pending,
        };
      });
      const found = [...medicineDays(logs, ZONE)].map(([day, { status }]) => [day, status]);
      assert.deepEqual(Object.fromEntries(found), days);
    });
  }
});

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
      const day = calls.reduce<MedicineDay | undefined>((older, answers, index) => {
        const sum = tally(answers);
        const part = {
          medicine_answers: answers.map((one) => ({ ...one, saidOn: "2027-01-04", heardAt: index })),
          medicine_status: sum.status,
          medicines_taken: sum.taken,
          medicines_pending: sum.pending,
        };
        return addToDay(older, part, "2027-01-04", index);
      }, undefined)!;
      assert.deepEqual([day.status, day.taken, day.pending], [status, taken, pending]);
    });
  }

  it("counts a call before 4 AM towards the day before", () => {
    for (const [moment, timeZone, day] of agreement.days) assert.equal(careDay(new Date(moment), timeZone), day, moment);
  });
});

describe("a dose nobody knows about", () => {
  const dose = (answer: MedicineAnswer["answer"], day = "2027-01-08", name = "Amlodipine"): MedicineAnswer =>
    ({ name, dose: "breakfast", answer, day });
  const fine = { mood: "cheerful", mood_score: 4, breakfast_items: ["poha"] };
  const card = (logs: CallLog[], more?: Partial<BriefInput>) => brief(input(logs, { gender: "female", ...more }));

  it("is named, with what to say first, and the card is never green", () => {
    const open = card([call(0, { ...fine, medicine_status: "unknown", medicine_answers: [dose("no answer")] })]);
    assert.deepEqual([open.level, open.nice], ["unknown", null]);
    assert.deepEqual(open.reasons.map(({ kind, title, say }) => [kind, title, say]), [
      ["open-dose", "We don't know if she took Amlodipine this morning", "breakfast-after"],
    ]);
  });

  it("is named when it was still to be taken", () => {
    const later = card([call(0, { ...fine, medicine_status: "pending", medicine_answers: [dose("will take it later")] })]);
    assert.deepEqual([later.level, later.reasons.map(({ title }) => title)], [
      "unknown",
      ["We don't know if she took Amlodipine this morning"],
    ]);
  });

  it("comes below one that was forgotten", () => {
    const both = card([
      call(0, {
        medicine_status: "missed",
        medicine_answers: [dose("forgot it", "2027-01-08", "Metformin"), dose("no answer")],
      }),
    ]);
    assert.equal(both.level, "follow-up");
    assert.deepEqual(both.reasons.map(({ kind }) => kind), ["missed-dose", "open-dose"]);
  });

  it("is left alone once it is answered, or once the news is old", () => {
    const asked = call(1, { ...fine, medicine_status: "unknown", medicine_answers: [dose("no answer", "2027-01-07")] });
    const told = call(0, { ...fine, medicine_status: "taken", medicine_answers: [dose("took it", "2027-01-07")] });
    assert.deepEqual(card([told, asked]).reasons, []);
    assert.deepEqual(card([asked], { now: NOW + 5 * 86_400_000 }).reasons, []);
  });
});

describe("a later answer reaches the day of its dose", () => {
  const night = (answer: MedicineAnswer["answer"]): MedicineAnswer => ({ name: "Metformin", dose: "dinner", answer, day: "2027-01-07" });
  const at = (created_at: string, values: Partial<CallLog>): CallLog => ({ ...call(0, values), id: created_at, created_at });

  it("closes what was left for later", () => {
    const logs = [
      at("2027-01-08T03:30:00.000Z", { medicine_status: "taken", medicine_answers: [night("took it")] }),
      at("2027-01-07T16:15:00.000Z", { medicine_status: "pending", medicine_answers: [night("will take it later")] }),
    ];
    const week = weekOf(input(logs));
    assert.deepEqual(week.slice(-2).map(({ medicines }) => medicines.text), ["reported taken (unverified)", "not asked"]);
    assert.deepEqual(brief(input(logs)).reasons, []);
  });

  it("puts a miss on the day it happened, also one nobody was called on", () => {
    const logs = [at("2027-01-08T05:00:00.000Z", { medicine_status: "missed", medicine_answers: [night("forgot it")] })];
    const week = weekOf(input(logs));
    assert.deepEqual(week.slice(-2).map(({ call: rang, medicines }) => [rang, medicines.text]), [
      ["no call", "missed"],
      ["answered", "not asked"],
    ]);
    assert.deepEqual(titles(logs), ["Forgot Metformin last night"]);
  });
});

it("keeps a protected concern urgent even when its original wording is withheld", () => {
  for (const concern of ["Urgent follow-up needed for a reported concern", "Low blood sugar", "Emergency reported. Urgent follow-up needed now"]) {
    const card = brief(input([call(0, { concerns: [concern] })]));
    assert.equal(card.level, "follow-up");
    assert.ok(card.reasons.some(({ kind }) => kind === "urgent"));
  }
});

it("asks about a withheld concern without giving emergency instructions", () => {
  const card = brief(input([call(0, { concerns: ["Please check a reported concern with your parent"] })]));
  assert.ok(card.reasons.length);
  assert.ok(card.reasons.every(({ kind }) => kind !== "urgent"));
});

it("uses identical urgency expressions before saving and when displaying concerns", () => {
  const rules = path.resolve("..", "backend", "app", "services", "urgency.json");
  assert.deepEqual(urgencyRules, JSON.parse(readFileSync(rules, "utf8")));
});

it("keeps coordinated denials separate from positive events", () => {
  for (const sentence of [
    "She denied chest pain, shortness of breath, or fainting.",
    "She denied chest pain, difficulty breathing or dizziness.",
    "She reports no fever, chest pain or trouble breathing.",
  ]) assert.equal(isUrgent(sentence), false);
  assert.equal(isUrgent("She denied chest pain and collapsed."), true);
});

it("leaves uncertain reports for follow-up without asserting an emergency", () => {
  assert.equal(isUrgent("She was unsure whether she had chest pain."), false);
  assert.equal(isUrgent("She was unsure whether she had chest pain but then collapsed."), true);
});

it("R27 scopes denials across symptom lists before offering emergency guidance", () => {
  for (const [sentence, urgent] of [
    ["She reports no chest pain, dizziness or shortness of breath.", false],
    ["She reports no chest pain, dizziness, or shortness of breath.", false],
    ["She denies fever or chest pain.", false],
    ["She has no fever or trouble breathing.", false],
    ["She denies dizziness, fever and chest pain.", false],
    ["She denied chest pain, but reported shortness of breath.", true],
    ["She denied fever and collapsed.", true],
    ["She denied fever, then reported chest pain.", true],
  ] as const) {
    const card = brief(input([call(0, { concerns: [sentence] })]));
    assert.equal(card.reasons.some(reason => reason.kind === "urgent"), urgent, sentence);
  }
});

it("R28 evaluates the predicate of a symptom after a denied noun", () => {
  for (const [sentence, urgent] of [
    ["She had no fever and shortness of breath continued throughout the night.", true],
    ["She had no fever and chest pain worsened overnight.", true],
    ["She had no fever and chest pain was getting worse.", true],
    ["She had no fever and shortness of breath remained unclear.", false],
    ["She had no fever or trouble breathing.", false],
    ["She had no fever but shortness of breath continued throughout the night.", true],
  ] as const) {
    const card = brief(input([call(0, { concerns: [sentence] })]));
    assert.equal(card.reasons.some(reason => reason.kind === "urgent"), urgent, sentence);
    if (sentence.includes("unclear")) assert.notEqual(card.level, "clear");
  }
});

it("R29 distinguishes shared reporting from independent events on the dashboard", () => {
  for (const [sentence, level] of [
    ["No fever or trouble breathing was reported.", "none"],
    ["No fever or shortness of breath reported.", "none"],
    ["No fever, dizziness, or shortness of breath has been reported.", "none"],
    ["No fever or trouble breathing was noted overnight.", "none"],
    ["Fever and shortness of breath were not reported.", "none"],
    ["She did not report trouble breathing.", "none"],
    ["She had no fever and shortness of breath continued throughout the night.", "high"],
    ["She had no fever and chest pain worsened overnight.", "high"],
    ["She denied fever but reported shortness of breath.", "high"],
    ["No fever and trouble breathing was getting worse.", "high"],
    ["No fever and trouble breathing was possibly reported.", "medium"],
    ["No fever and shortness of breath was discussed.", "medium"],
    ["She had no tea and read the newspaper.", "none"],
  ] as const) {
    const card = brief(input([call(0, { concerns: [sentence] })]));
    assert.equal(card.reasons.some(reason => reason.kind === "urgent"), level === "high", sentence);
    if (level === "medium") assert.notEqual(card.level, "clear", sentence);
  }
});

it("R30 distinguishes shared reporting from independent events on the dashboard", () => {
  for (const [sentence, level] of [
    ["She denied fever, and shortness of breath was reported to be worsening.", "high"],
    ["She did not report fever or chest pain.", "none"],
    ["She did not report chest pain or fever.", "none"],
    ["She denied fever and shortness of breath was reported to be worsening. She did not report knee pain.", "high"],
    ["Severe dizziness and fever were not reported.", "none"],
    ["She denied fever and chest pain was reported to be worsening. Later she was unsure about trouble breathing.", "high"],
    ["Shortness of breath and fever were not reported.", "none"],
    ["She did not report fever or trouble breathing.", "none"],
    ["No chest pain or fever was reported.", "none"],
    ["Fever and shortness of breath were not reported.", "none"],
    ["No fever or trouble breathing was reported.", "none"],
    ["No chest pain or fever was reported. She had knee pain.", "medium"],
    ["She had knee pain, but no chest pain or fever was reported.", "medium"],
    ["No fever or chest pain was reported.", "none"],
    ["She did not report trouble breathing or fever.", "none"],
    ["Shortness of breath, dizziness, and fever were not reported.", "none"],
    ["She denied fever and chest pain was reported to have worsened.", "high"],
    ["She denied fever and trouble breathing was reported to be unclear.", "medium"],
    ["She denied fever and trouble breathing was reported overnight.", "none"],
    ["Shortness of breath and fever were reported.", "high"],
    ["She did not report fever but shortness of breath continued.", "high"],
  ] as const) {
    const card = brief(input([call(0, { concerns: [sentence] })]));
    assert.equal(card.reasons.some(reason => reason.kind === "urgent"), level === "high", sentence);
    if (level === "medium") assert.notEqual(card.level, "clear", sentence);
  }
});

const reportingCases = JSON.parse(readFileSync("../backend/tests/fixtures/urgency.json", "utf8"));
for (const [sentence, level] of Object.entries(reportingCases)) {
  it(`R31 reporting scope: ${sentence}`, () => {
    const concerns = level === "none" ? [] : [level === "high"
      ? "Urgent follow-up needed for a reported concern"
      : "Please check a reported concern with your parent"];
    const worries = concerns.length ? ` Worries: ${concerns[0]}.` : "";
    const summary = `Asha spoke with Asha.${worries} Breakfast: poha. Medicines not verified. Please check with your parent.`;
    for (const log of [call(0, { concerns: [sentence] }), call(0, { summary, concerns })]) {
      const card = brief(input([log]));
      // CallAboutThis shows the conditional 112 instruction only for an urgent reason.
      assert.equal(card.reasons.some(reason => reason.kind === "urgent"), level === "high", sentence);
      if (level === "medium") assert.notEqual(card.level, "clear", sentence);
    }
  });
}
