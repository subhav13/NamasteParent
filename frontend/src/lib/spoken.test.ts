import assert from "node:assert/strict";
import { after, before, describe, it } from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { HerWords } from "../components/history/HerWords";
import { Spoken, type SpokenProps } from "../components/speech/Spoken";
import { inTheirLanguage, latinOf, lettersFor, needsLetters } from "./latin";
import { attempts, type Attempt } from "./translation";

// What a tap does is driven in the browser: ui-care-brief and ui-languages-and-translate.

const HINDI = "आप कैसे हैं?";
const CAUTION = "Machine translated.";
const BUTTON = "Show in English letters";

const realFetch = globalThis.fetch;
const sent: string[] = [];
/** What the stand-in says to the next requests for letters. */
let letters: (text: string) => Promise<Response>;
const json = (body: unknown, status = 200) => Promise.resolve(Response.json(body, { status }));

before(() => {
  globalThis.fetch = (async (input: string, init: RequestInit) => {
    const body = JSON.parse(String(init.body));
    if (input.endsWith("/api/translate")) return Response.json({ translated_text: HINDI });
    sent.push(body.text);
    return letters(body.text);
  }) as typeof fetch;
});
after(() => {
  globalThis.fetch = realFetch;
});

const drawn = (props: SpokenProps) => renderToStaticMarkup(createElement(Spoken, props));

describe("a translated sentence", () => {
  it("is there while its English letters are still on their way, or never come", async () => {
    letters = () => new Promise<Response>(() => {});
    let waited: ReturnType<typeof setTimeout> | undefined;
    const late = new Promise<never>((_, reject) => (waited = setTimeout(() => reject(new Error("waited for the letters")), 1000)));
    const got = await Promise.race([inTheirLanguage("How are you?", "en-IN", "hi-IN"), late]);
    clearTimeout(waited);
    assert.equal(got.text, HINDI);
    const markup = drawn({ whose: "yours", source: "sarvam", voice: { kind: "bulbul" }, ...got });
    assert.ok(markup.includes(HINDI) && markup.includes("Hear it") && !markup.includes("hi-Latn"), markup);
  });

  it("gets its letters when they come, and says nothing when they cannot", async () => {
    letters = () => json({ text: "aap kaise hain?" });
    assert.equal(await (await inTheirLanguage("How are you?", "en-IN", "hi-IN")).latin, "aap kaise hain?");
    letters = () => json({ detail: "Latin letters are not available right now." }, 503);
    assert.equal(await (await inTheirLanguage("How are you?", "en-IN", "hi-IN")).latin, null);
  });

  it("asks for no letters into English", async () => {
    sent.length = 0;
    assert.equal((await inTheirLanguage("आप", "hi-IN", "en-IN")).latin, null);
    assert.deepEqual(sent, []);
  });
});

describe("the caution under a sentence of yours", () => {
  const words = { whose: "yours", text: HINDI, language: "hi-IN" } as const;

  it("is there for whatever a machine translated, ready or just now", () => {
    for (const source of ["recorded", "sarvam"] as const) assert.ok(drawn({ ...words, source }).includes(CAUTION), source);
  });

  it("is not there once a speaker has checked it, nor for Asha's own words", () => {
    for (const source of ["checked", "asha"] as const) assert.ok(!drawn({ ...words, source }).includes(CAUTION), source);
  });
});

describe("English letters asked for with a tap", () => {
  it("tells a refusal in the server's words, and a second tap works", async () => {
    let refused = true;
    letters = () => (refused ? json({ detail: "You have used today's translation allowance." }, 429) : json({ text: "haan" }));
    const states: Attempt<(string | undefined)[]>[] = [];
    const { run } = attempts<(string | undefined)[]>((state) => states.push(state));
    const tap = () => run(() => lettersFor(["हाँ"], (text) => latinOf(text, "hi-IN")));
    await tap();
    assert.deepEqual(states.at(-1), { status: "failed", message: "You have used today's translation allowance.", canRetry: true });
    refused = false;
    await tap();
    assert.deepEqual(states.at(-1), { status: "done", result: ["haan"] });
  });

  it("are asked for each line that needs them, and for no line already in them (#99)", async () => {
    assert.ok(needsLetters("Dinner ಆದ್ಮೇಲೆ") && !needsLetters("Haan, 2 baje. Café!"));
    sent.length = 0;
    letters = (text) => json({ text: `latin ${text}` });
    const got = await lettersFor(["How is your knee?", "हाँ, है।"], (text) => latinOf(text, "hi-IN"));
    assert.deepEqual(got, [undefined, "latin हाँ, है।"]);
    assert.deepEqual(sent, ["हाँ, है।"]);
    assert.ok(!drawn({ whose: "theirs", text: "I am fine.", language: "hi-IN", fetchLatin: latinOf }).includes(BUTTON));
    assert.ok(drawn({ whose: "theirs", text: "हाँ", language: "hi-IN", fetchLatin: latinOf }).includes(BUTTON));
  });
});

describe("a short answer", () => {
  const quote = { worry: "knee pain", byHand: false, said: "हाँ, है।", asked: "घुटने में दर्द है क्या?" };

  it("has one button for both lines, keeps the question marked as Asha's, and gives neither a voice", () => {
    const markup = renderToStaticMarkup(createElement(HerWords, { quote, name: "Asha Test", language: "hi-IN" }));
    assert.equal(markup.split(BUTTON).length - 1, 1, markup);
    assert.ok(markup.indexOf("Asha, our caller, asked:") < markup.indexOf(quote.asked), markup);
    assert.ok(markup.indexOf(quote.asked) < markup.indexOf("<blockquote"), "the question is not in their mouth");
    assert.ok(!markup.includes("Hear it") && !markup.includes(CAUTION), markup);
  });
});
