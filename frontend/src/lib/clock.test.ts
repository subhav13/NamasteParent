/**
 * The last step of the demo's story asks a visitor to say Asha's recorded question, which is about
 * "this morning". This holds the card to that at seven in the morning, before the call's own hour.
 */

import assert from "node:assert/strict";
import { after, before, describe, it, mock } from "node:test";
import { api } from "./api";
import { brief, talkedSince } from "./brief";
import data from "./demo/data.json";
import { demoNow, STORY_CALL_AT } from "./demo/clock";
import { asRecorded } from "./demo/fits";
import moment from "./demo/moment.json";
import { demo } from "./demo/mode";
import { careDay } from "./doses";
import { DEFAULT_TIME_ZONE, zonedDay } from "./schedule";

const at = (time: string, day = "2027-01-04") => new Date(`${day}T${time}+05:30`);
const basanti = data.people.find((person) => person.id === "basanti")!;

describe("the demo's clock", () => {
  it("is set by the story's own call", () => {
    const [hour, minute] = basanti.calls.find(({ key }) => key === moment.call)!.at.split(":").map(Number);
    assert.deepEqual(STORY_CALL_AT, { hour, minute });
  });

  it("stands a minute after that call in the morning, and is the real time otherwise", () => {
    for (const real of ["04:00:00", "07:00:00", "09:45:00"]) {
      assert.deepEqual(demoNow(at(real)), at("09:46:00"), real);
    }
    for (const real of ["00:10:00", "03:59:00", "09:47:00", "14:00:00", "23:59:00"]) {
      assert.deepEqual(demoNow(at(real)), at(real), real);
    }
  });
});

describe("the story's last step at seven in the morning", () => {
  before(() => {
    mock.timers.enable({ apis: ["Date"], now: at("07:00:00").getTime() });
    demo.start();
  });
  after(() => {
    demo.stop();
    mock.timers.reset();
  });

  it("names the tablet forgotten this morning, the morning Asha's question asks about", async () => {
    const [sample] = await api.listDocuments("basanti");
    await api.confirmDocument("basanti", sample.id, asRecorded(sample, zonedDay(new Date(), DEFAULT_TIME_ZONE)));
    const parent = (await api.listParents()).find(({ id }) => id === "basanti")!;
    const logs = await api.getCallLogs("basanti");
    const { reminders } = await api.getDocument("basanti", sample.id);
    const card = () =>
      brief({ logs, timeZone: DEFAULT_TIME_ZONE, gender: parent.gender, reminders, talks: [], now: demoNow().getTime() });

    const [reason] = card().reasons;
    assert.equal(reason.title, "Forgot Amlodipine this morning");
    assert.ok(logs[0].asked && reason.say === logs[0].asked.say, "Asha's own question is what is said first");
    assert.equal(careDay(new Date(logs[0].created_at), DEFAULT_TIME_ZONE), careDay(new Date(), DEFAULT_TIME_ZONE));

    // And a talk that morning counts as after the call.
    const { days } = await api.recordFamilyCall("basanti", careDay(new Date(), DEFAULT_TIME_ZONE));
    assert.ok(reason.kind !== "visit" && talkedSince(reason, days), "the talk answers what was heard");
  });
});
