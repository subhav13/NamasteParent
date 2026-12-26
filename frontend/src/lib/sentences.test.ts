import assert from "node:assert/strict";
import { existsSync } from "node:fs";
import path from "node:path";
import { after, before, describe, it, mock } from "node:test";
import type { SpokenProps } from "../components/speech/Spoken";
import { api } from "./api";
import { brief } from "./brief";
import { demo } from "./demo/mode";
import { NOT_IN_DEMO } from "./demo/server";
import { CALL_LANGUAGES } from "./languages";
import { latinOf } from "./latin";
import { confirmation, reviewForm } from "./prescriptions";
import { zonedDay } from "./schedule";
import { english, ready, SENTENCE_IDS } from "./sentences";
import table from "./first_sentences.json";

const ZONE = "Asia/Kolkata";
const SCRIPTS: Record<string, string> = {
  "hi-IN": "Devanagari",
  "bn-IN": "Bengali",
  "ta-IN": "Tamil",
  "te-IN": "Telugu",
  "mr-IN": "Devanagari",
  "gu-IN": "Gujarati",
  "kn-IN": "Kannada",
  "ml-IN": "Malayalam",
  "pa-IN": "Gurmukhi",
  "od-IN": "Oriya",
};

describe("the table of first sentences", () => {
  it("is the closed set of 25 questions, 951 characters in English", () => {
    assert.equal(SENTENCE_IDS.length, 25);
    assert.equal(SENTENCE_IDS.reduce((total, id) => total + english(id).length, 0), 951);
    for (const id of SENTENCE_IDS) assert.match(english(id), /\?$/, id);
  });

  it("writes each language in its own script, with the English words people mix in", () => {
    let entries = 0;
    for (const id of SENTENCE_IDS) {
      for (const language of Object.keys(table[id]).filter((key) => key !== "en")) {
        assert.ok(CALL_LANGUAGES.some(({ code }) => code === language), `${id}: ${language}`);
        const entry = ready(id, language)!;
        const own = new RegExp(`[\\p{Script=${SCRIPTS[language]}}\\p{Script=Latin}]`, "u");
        const other = [...entry.text].filter((letter) => /\p{L}/u.test(letter) && !own.test(letter));
        assert.deepEqual(other, [], `${id} in ${language}`);
        assert.ok(["recorded", "sarvam", "checked"].includes(entry.source), `${id} in ${language}`);
        if (entry.sound) assert.ok(existsSync(path.join(import.meta.dirname, "../../public/demo", entry.sound)), entry.sound);
        entries += 1;
      }
    }
    assert.ok(entries >= 18);
  });

  // The one recorded asked "do you still see?" where it meant pain (Review 10).
  it("holds no Kannada knee-and-stairs sentence that nobody who speaks it wrote", () => {
    const kannada = ready("knee-stairs", "kn-IN");
    assert.ok(!kannada || kannada.source === "checked");
  });

  it("has no entry for English, which is how each is already written", () => {
    assert.equal(ready("medicines", "en-IN"), null);
  });

  it("gives what a parent said no voice", () => {
    const words = { text: "हाँ", language: "hi-IN" };
    const yours: SpokenProps = { ...words, whose: "yours", source: "sarvam", voice: { kind: "bulbul" } };
    // @ts-expect-error `tsc` and the build fail if a quote can ever be given one.
    const theirs: SpokenProps = { ...words, whose: "theirs", voice: { kind: "bulbul" } };
    // @ts-expect-error nor can what Asha asked them.
    const ashas: SpokenProps = { ...words, whose: "ashas", voice: { kind: "bulbul" } };
    // @ts-expect-error and yours must say who put it into their language.
    const unsigned: SpokenProps = { ...words, whose: "yours" };
    assert.equal(new Set([yours.whose, theirs.whose, ashas.whose, unsigned.whose]).size, 3);
  });
});

describe("in the demo", () => {
  // 8 PM in India, after every call of the day.
  const NOW = Date.parse("2027-01-08T14:30:00Z");
  before(() => {
    mock.timers.enable({ apis: ["Date"], now: NOW });
    demo.start();
  });
  after(() => {
    demo.stop();
    mock.timers.reset();
  });

  it("has no server to write English letters, and refuses if asked", async () => {
    await assert.rejects(latinOf("नमस्ते", "hi-IN"), { message: NOT_IN_DEMO });
  });

  it("has every first sentence it can show in that parent's language", async () => {
    // Before the morning calls, between them, in the evening, and just after midnight in India.
    const hours = ["02:00", "05:00", "09:00", "14:30", "19:00"].map((time) => Date.parse(`2027-01-08T${time}:00Z`));
    const [, , basanti] = await api.listParents();
    const [sample] = await api.listDocuments(basanti.id);
    const read = () => confirmation(reviewForm(sample, zonedDay(new Date(), ZONE)));
    const names = read().medicines.map(({ name }) => name);
    // Not confirmed, confirmed as read, and confirmed with each medicine left out in turn.
    const choices = [null, names, ...names.map((left) => names.filter((name) => name !== left))];
    const heard = new Set<string>();
    for (const kept of choices) {
      if (kept) {
        const form = read();
        await api.confirmDocument(basanti.id, sample.id, { ...form, medicines: form.medicines.filter(({ name }) => kept.includes(name)) });
      }
      for (const now of hours) {
        mock.timers.setTime(now);
        for (const parent of await api.listParents()) {
          const logs = await api.getCallLogs(parent.id);
          const documents = await api.listDocuments(parent.id);
          const reminders = documents.filter(({ status }) => status === "confirmed").flatMap((document) => document.reminders);
          for (const reason of brief({ logs, timeZone: ZONE, gender: parent.gender, reminders }).reasons) {
            const asked = logs.find((log) => log.asked?.say === reason.say && log.asked.tablet === reason.tablet);
            assert.ok(asked || ready(reason.say, parent.language), `${parent.name}: "${reason.say}" in ${parent.language}`);
            heard.add(`${parent.name} ${reason.say}${asked ? " asked" : ""}`);
          }
        }
      }
    }
    assert.deepEqual([...heard].toSorted(), ["Basanti breakfast-after asked", "Sunita dinner-after", "Sunita knee-stairs"]);
  });
});
