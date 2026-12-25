import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, it } from "node:test";
import { NOT_SET_UP, attempts, canTranslate, htmlLang, noteView, type Attempt } from "./translation";

const log = { summary: "Asha had poha.", concerns: ["Knee pain"] };
const bengali = { language: "bn-IN", summary: "আশা পোহা খেয়েছেন।", concerns: ["হাঁটুতে ব্যথা"] };

function recorded() {
  const states: Attempt<string>[] = [];
  return { states, ...attempts<string>((state) => states.push(state)) };
}

describe("a translation request", () => {
  it("is loading and then done", async () => {
    const { states, run } = recorded();
    await run(async () => "नमस्ते");
    assert.deepEqual(states, [{ status: "loading" }, { status: "done", result: "नमस्ते" }]);
  });

  it("says why it failed and allows another try", async () => {
    const { states, run } = recorded();
    await run(async () => {
      throw new Error("Translation is busy. Please try again in a minute.");
    });
    assert.deepEqual(states.at(-1), {
      status: "failed",
      message: "Translation is busy. Please try again in a minute.",
      canRetry: true,
    });
  });

  it("offers no retry when the server cannot translate at all", async () => {
    const backend = readFileSync(
      join(process.cwd(), "../backend/app/services/sarvam_translate.py"),
      "utf8",
    );
    assert.ok(backend.includes(`NOT_SET_UP = "${NOT_SET_UP}"`), "the server words it differently");
    const { states, run } = recorded();
    await run(async () => {
      throw new Error(NOT_SET_UP);
    });
    assert.deepEqual(states.at(-1), { status: "failed", message: NOT_SET_UP, canRetry: false });
  });

  it("drops an answer to a question that has changed", async () => {
    const { states, run, reset } = recorded();
    let answer: (value: string) => void = () => {};
    const slow = run(() => new Promise<string>((resolve) => (answer = resolve)));
    reset();
    answer("old");
    await slow;
    assert.deepEqual(states, [{ status: "loading" }, { status: "idle" }]);
  });

  it("needs words and two different languages", () => {
    assert.ok(canTranslate("hello", "en-IN", "hi-IN"));
    assert.ok(!canTranslate("   ", "en-IN", "hi-IN"));
    assert.ok(!canTranslate("hello", "hi-IN", "hi-IN"));
  });
});

describe("a check-in note", () => {
  it("shows the saved translation, and the original when asked", () => {
    assert.deepEqual(noteView(log, bengali), {
      summary: bengali.summary,
      concerns: bengali.concerns,
      translatedInto: "bn-IN",
    });
    assert.deepEqual(noteView(log, bengali, true), { ...log, translatedInto: null });
  });

  it("is the English note when there is no translation", () => {
    assert.deepEqual(noteView(log, null), { ...log, translatedInto: null });
    assert.deepEqual(noteView(log, { ...log, language: "en-IN" }), { ...log, translatedInto: null });
    assert.deepEqual(noteView({}, undefined), { summary: "", concerns: [], translatedInto: null });
  });

  it("is marked with a language screen readers know", () => {
    assert.equal(htmlLang("od-IN"), "or-IN");
    assert.equal(htmlLang("ta-IN"), "ta-IN");
  });
});
