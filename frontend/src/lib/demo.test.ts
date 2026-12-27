import assert from "node:assert/strict";
import { existsSync, readdirSync, statSync } from "node:fs";
import path from "node:path";
import { after, before, describe, it } from "node:test";
import { api } from "./api";
import { asRecorded } from "./demo/fits";
import { createDemoMode, demo } from "./demo/mode";
import { familyLine, quoteFor } from "./herWords";
import exhibit from "./demo/dictate.json";
import moment from "./demo/moment.json";
import dubList from "../../public/demo/dubs.json";
import { callTime, demoFetch, NOT_IN_DEMO, PEOPLE } from "./demo/server";
import { CALL_LANGUAGES, READING_LANGUAGES } from "./languages";
import { confirmation, reviewForm } from "./prescriptions";
import { DEFAULT_TIME_ZONE, zonedDay } from "./schedule";
import { ready, SENTENCE_IDS } from "./sentences";
import { session } from "./session";
import type { ParentPayload } from "./types";

const PUBLIC = path.join(import.meta.dirname, "../../public/demo");
const realFetch = globalThis.fetch;
const requested: string[] = [];

before(() => {
  globalThis.fetch = (async (input: string) => {
    requested.push(input);
    return new Response("sound");
  }) as typeof fetch;
  demo.start();
});
after(() => {
  demo.stop();
  globalThis.fetch = realFetch;
});

describe("the demo", () => {
  it("quotes only the parent, under each worry, and says who picked the line", async () => {
    let checked = 0;
    for (const person of await api.listParents()) {
      for (const log of await api.getCallLogs(person.id)) {
        const worries = [...new Set([...(log.concerns ?? []), ...(log.mobility_issues ?? [])])];
        assert.deepEqual((log.evidence ?? []).map(({ concern }) => concern), worries, log.id);
        for (const worry of worries) {
          // Holds for lines picked by hand, and for the model's once check_decisions_live.py has saved them.
          const quote = quoteFor(log, worry);
          assert.ok(quote, `${log.id}: ${worry}`);
          assert.equal(quote.byHand, log.evidence_by === "hand", log.id);
          checked += 1;
          if (quote.said === null) continue;
          // Where the recording is captioned, the visitor can read the line in English.
          assert.equal(Boolean(quote.english), Boolean(log.recording_url), log.id);
        }
      }
    }
    assert.ok(checked >= 3);
  });

  it("answers everything the dashboard can ask, without calling the API", async () => {
    const [person] = await api.listParents();
    const [log] = await api.getCallLogs(person.id);
    const refused = { message: NOT_IN_DEMO };
    assert.ok((await api.getTrends(person.id)).length > 0);
    assert.equal(await (await api.getRecording(person.id, log.id)).text(), "sound");
    assert.ok((await api.translateNote(person.id, log.id, "ta-IN")).summary);
    const day = zonedDay(new Date(), DEFAULT_TIME_ZONE);
    const before = await api.familyCalls(person.id);
    assert.equal(before.days.length, 1, "one earlier call is part of the story");
    for (let press = 0; press < 3; press += 1) await api.recordFamilyCall(person.id, day);
    const days = async () => (await api.familyCalls(person.id)).days.map((talk) => talk.day);
    assert.deepEqual(await days(), [before.days[0].day, day], "pressing again counts nothing");
    assert.deepEqual((await api.removeFamilyCall(person.id, day)).days, before.days);
    await assert.rejects(api.translate("My own words", "en-IN", "od-IN"), refused);
    await assert.rejects(api.speak("आप कैसे हैं?", "hi-IN"), refused);
    await assert.rejects(api.transliterate("आप कैसे हैं?", "hi-IN"), refused);
    await assert.rejects(api.callNow(person.id), refused);
    await assert.rejects(api.createParent({} as ParentPayload), refused);
    await assert.rejects(api.updateParent(person.id, { language: "ta-IN" }), refused);
    await assert.rejects(api.deleteParent(person.id), refused);
    await assert.rejects(api.pauseParent(person.id, "2030-01-01"), refused);
    await assert.rejects(api.resumeParent(person.id), refused);
    await assert.rejects(api.deleteRecording(person.id, log.id), refused);
    await assert.rejects(api.deleteAccount(), refused);
    await assert.rejects(api.readDocument(person.id, "prescription", "en-IN", new Blob(["x"], { type: "image/png" })), refused);
    // Our two sample questions are on her next call; a visitor can remove them, and add none.
    const samples = await api.listQuestions(person.id);
    assert.deepEqual(samples.map(({ text, status, next }) => [text, status, next]), exhibit.kept.map((text) => [text, "waiting", true]));
    await assert.rejects(api.addQuestion(person.id, { text: "Did you sleep?", language: "en-IN" }), refused);
    await assert.rejects(api.hearNote(person.id, "en-IN", new Blob(["x"], { type: "audio/webm" })), refused);
    for (const sample of samples) await api.removeQuestion(person.id, sample.id);
    assert.deepEqual(await api.listQuestions(person.id), []);
    assert.deepEqual(requested, [`/demo/${log.id}.m4a`], "only the sound file may be fetched");

    // Signing in is the one thing that leaves the demo, so it is the only method not tried here.
    const tried = [
      "listParents", "getCallLogs", "getTrends", "getRecording", "translateNote", "translate", "callNow",
      "createParent", "updateParent", "deleteParent", "pauseParent", "resumeParent", "deleteRecording",
      "deleteAccount", "getProfile", "updateProfile", "readDocument", "speak", "transliterate",
      "familyCalls", "recordFamilyCall", "removeFamilyCall",
      "listQuestions", "hearNote", "addQuestion", "removeQuestion",
      // These have a test of their own, below.
      "listDocuments", "getDocument", "confirmDocument", "deleteDocument",
    ];
    assert.deepEqual(Object.keys(api).filter((name) => !tried.includes(name)), ["register", "signIn"]);
  });

  it("takes the sample prescription from what was read to what was confirmed", async () => {
    const parents = await api.listParents();
    const lists = await Promise.all(parents.map(({ id }) => api.listDocuments(id)));
    assert.deepEqual(lists.map(({ length }) => length), [0, 0, 1]);
    const { id: basanti } = parents[2];
    const [sample] = lists[2];
    assert.deepEqual([sample.status, sample.reminders], ["review", []]);
    assert.ok(existsSync(path.join(PUBLIC, "..", sample.picture!)));
    const names = sample.draft!.medicines!.map(({ name }) => name);
    const shown = async () => ({
      calls: await api.getCallLogs(basanti),
      card: (await api.listParents())[2],
      trends: await api.getTrends(basanti),
    });
    const named = (text: string) => names.filter((name) => text.includes(name));

    // Until it is confirmed, the newest call is yesterday's, which names none of it.
    const before = await shown();
    assert.equal(before.calls.length, 1);
    assert.equal(before.card.call_logs?.[0].id, before.calls[0].id);
    assert.deepEqual([before.card.medicines_confirmed, before.trends.length], [false, 1]);
    assert.deepEqual(named(before.calls[0].transcript!), []);

    const today = zonedDay(new Date(), DEFAULT_TIME_ZONE);
    const form = reviewForm(sample, today);
    await api.confirmDocument(basanti, sample.id, confirmation({ ...form, followUpDate: today, followUpNote: "Sugar test" }));
    const saved = await api.getDocument(basanti, sample.id);
    assert.deepEqual(saved.reminders.map(({ kind, title }) => `${kind} ${title}`), [
      "medicine Metformin", "medicine Amlodipine", "medicine Paracetamol", "follow_up Sugar test",
    ]);
    const lasting = Date.parse(saved.reminders[0].ends_on!) - Date.parse(saved.reminders[0].starts_on);
    assert.equal(lasting / (24 * 60 * 60 * 1000), 29, "30 days, counting the first");
    // Confirming brings the call that asks about both by name, on the card and in the trends.
    const after = await shown();
    assert.equal(after.calls.length, 2);
    assert.equal(after.card.call_logs?.[0].id, after.calls[0].id);
    assert.deepEqual([after.card.medicines_confirmed, after.trends.length], [true, 2]);
    for (const name of ["Metformin", "Amlodipine"]) {
      assert.match(after.calls[0].transcript ?? "", new RegExp(`Assistant: [^\\n]*${name}`), name);
    }
    // Asha's own question about the tablet is a stretch of the recording that call plays.
    // Its English letters appear after a live run of the build script.
    const asked = { ...after.calls[0].asked };
    delete asked.latin;
    assert.deepEqual(asked, {
      say: "breakfast-after",
      tablet: "Amlodipine",
      text: "ଠିକ୍ ଅଛି। ଆଉ ଆଜି ସକାଳେ breakfast ପରେ Amlodipine ନେଇଥିଲେ କି?",
      english: "All right. And did you take your Amlodipine after breakfast this morning?",
      src: after.calls[0].recording_url,
      from: 29.9,
      to: 34.36,
    });
    // Dated to the day of the call before, so that last night's dose was already running.
    const yesterday = zonedDay(new Date(before.calls[0].created_at), DEFAULT_TIME_ZONE);
    assert.equal(saved.reminders[0].starts_on, yesterday);
    // The recorded call asked about both, so it is not shown for a confirmation that left one out:
    // nothing then blames a tablet the visitor removed (#73).
    const [metformin] = form.medicines;
    await api.confirmDocument(basanti, sample.id, confirmation({ ...form, medicines: [metformin] }));
    assert.deepEqual((await api.getCallLogs(basanti)).map(({ id }) => id), ["basanti-2"]);
    assert.equal((await api.listParents())[2].call_logs?.[0].id, "basanti-2");
    assert.equal((await api.getTrends(basanti)).length, 1);
    await api.confirmDocument(basanti, sample.id, asRecorded(await api.getDocument(basanti, sample.id), today));
    assert.deepEqual((await api.getCallLogs(basanti)).map(({ id }) => id), ["basanti-1", "basanti-2"]);

    await api.deleteDocument(basanti, sample.id);
    assert.equal((await api.getCallLogs(basanti)).length, 1);
    assert.deepEqual(await api.listDocuments(basanti), []);
    await assert.rejects(api.getDocument(basanti, sample.id), { status: 404 });
  });

  it("shows notes in the chosen reading language everywhere", async () => {
    await api.updateProfile({ reading_language: "ta-IN" });
    try {
      assert.equal((await api.getProfile()).reading_language, "ta-IN");
      for (const parent of await api.listParents()) {
        assert.equal(parent.call_logs?.[0].translation?.language, "ta-IN");
        for (const log of await api.getCallLogs(parent.id)) assert.match(log.translation?.summary ?? "", /[஀-௿]/);
      }
    } finally {
      await api.updateProfile({ reading_language: "en-IN" });
    }
    assert.equal((await api.listParents())[0].call_logs?.[0].translation, null);
  });

  it("fails loudly on a path nobody thought of", async () => {
    const response = await demoFetch("https://api.test/api/something-new", { method: "POST" });
    assert.equal(response.status, 501);
    assert.match((await response.json()).detail, /no answer for POST \/something-new/);
  });

  it("never dates a call in the future, whatever the time", () => {
    for (const person of PEOPLE) {
      for (const now of ["2027-01-01T00:10:00Z", "2027-03-01T03:59:00Z", "2027-03-01T18:29:00Z"].map((t) => new Date(t))) {
        const times = person.calls.map((call) => callTime(person, call, now).getTime());
        assert.ok(times[0] <= now.getTime() && now.getTime() - times[0] < 24 * 60 * 60 * 1000);
        assert.deepEqual(times, times.toSorted((a, b) => b - a), "newest first");
      }
    }
  });

  it("shows the line Sunita had for her family, says who picked it, with its day and our English", async () => {
    const [sunita] = await api.listParents();
    const today = zonedDay(new Date(), DEFAULT_TIME_ZONE);
    const logs = await api.getCallLogs(sunita.id);
    const line = familyLine(logs, DEFAULT_TIME_ZONE, today);
    assert.ok(line && line.said !== null);
    // Holds for the line picked by hand, and for the model's once check_decisions_live.py has saved it.
    const log = logs.find((call) => call.family_line);
    assert.equal(line.byHand, log?.family_line_by === "hand");
    assert.ok(line.english, "write the English of the line now shown (family_line.english in data.json)");
    assert.ok(line.day < today);
  });

  it("holds a recording, notes and sentences in every language it offers", () => {
    const codes = READING_LANGUAGES.map(({ code }) => code).sort();
    const sounds = PEOPLE.map((person) => `${person.calls[0].key}.m4a`);
    for (const person of PEOPLE) {
      assert.match(person.phone_number, /^\+9199999\d{5}$/);
      for (const call of person.calls) assert.deepEqual(Object.keys(call.translations).sort(), codes);
    }
    for (const sound of sounds) assert.ok(existsSync(path.join(PUBLIC, sound)), sound);
    // And any sentence the build script has had spoken.
    const spoken = SENTENCE_IDS.flatMap((id) => CALL_LANGUAGES.flatMap(({ code }) => ready(id, code)?.sound ?? []));
    // The first step's stretch of Basanti's call is a file of its own, cut by scripts/cut_moment.py.
    // Its dubs are listed by scripts/dub_demo.py: no file is there that the list does not name.
    const dubbed = Object.values(dubList.dubs as Record<string, { file: string }>).map(({ file }) => file);
    const files = [...sounds, ...spoken, `${moment.call}-moment.m4a`, "prescription.png", "dubs.json", "rehearsal.json", ...dubbed];
    assert.deepEqual(readdirSync(PUBLIC).sort(), files.sort());
    assert.ok(sounds.reduce((size, sound) => size + statSync(path.join(PUBLIC, sound)).size, 0) < 2_000_000);
    // Sunita's two sentences are in every language but the ones held back: Bengali waits for a run of
    // the build script, and Kannada for a speaker.
    for (const [id, held] of [["dinner-after", []], ["knee-stairs", ["bn-IN", "kn-IN"]]] as const) {
      const missing = CALL_LANGUAGES.filter(({ code }) => !ready(id, code)).map(({ code }) => code);
      assert.ok(missing.every((code) => (held as readonly string[]).includes(code)), `${id}: ${missing}`);
    }
  });
});

describe("demo mode", () => {
  it("is remembered by the tab, and never touches a sign-in", () => {
    const values = new Map<string, string>();
    const storage = {
      getItem: (key: string) => values.get(key) ?? null,
      setItem: (key: string, value: string) => void values.set(key, value),
      removeItem: (key: string) => void values.delete(key),
    };
    session.set("a-real-token");
    const mode = createDemoMode(() => storage);
    mode.start();
    assert.ok(createDemoMode(() => storage).isOn(), "after a reload");
    mode.stop();
    assert.ok(!mode.isOn() && values.size === 0);
    assert.equal(session.get(), "a-real-token");
    session.clear();
  });

  it("works when the browser stores nothing", () => {
    const mode = createDemoMode(() => {
      throw new Error("blocked");
    });
    mode.start();
    assert.ok(mode.isOn());
    mode.stop();
    assert.ok(!mode.isOn());
  });
});
