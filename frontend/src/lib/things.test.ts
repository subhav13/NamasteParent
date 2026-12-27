/**
 * The demo's short exhibits promise twenty seconds each. This draws each one, counts its words and
 * adds its sound, so that one that grows fails CI instead of the promise. As in the story's own
 * count, a caption is read while its sound plays, and takes no time of its own.
 */

import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import LandingPage from "../app/page";
import { DubExample } from "../components/demo/DubExample";
import { Dubs } from "../components/demo/Dubs";
import { RehearsalExample } from "../components/demo/RehearsalExample";
import type { Rehearsal } from "./rehearsal/list";
import twelve from "../../public/demo/rehearsal.json";
import { THINGS } from "../components/demo/MoreThings";
import { readings, TwoReadersExample, type Second } from "../components/demo/TwoReadersExample";
import { offers, type DubList } from "./demo/dubs";
import moment from "./demo/moment.json";
import products from "./products.json";

/** The pace the story's two minutes are counted at. */
const WORDS_A_MINUTE = 238;

const words = (markup: string) =>
  markup
    .replace(/<(\w+)[^>]*data-caption[^>]*>[^<]*<\/\1>/g, " ")
    .replace(/<[^>]+>/g, " ")
    .replace(/&[#a-z0-9]+;/gi, "'")
    .split(/\s+/)
    .filter((word) => /[\p{L}\p{N}]/u.test(word)).length;

const seconds = (title: string, markup: string, sound: number) => {
  const count = words(markup) + title.split(/\s+/).length;
  const time = (count / WORDS_A_MINUTE) * 60 + sound;
  console.log(`${title}: ${count} words, ${Math.round(time)} s`);
  return time;
};

describe("the demo's short exhibits", () => {
  it("takes each at most twenty seconds", () => {
    assert.ok(THINGS.length > 0);
    for (const { title, sound, Exhibit } of THINGS) {
      const time = seconds(title, renderToStaticMarkup(createElement(Exhibit)), sound);
      assert.ok(time <= 20, `"${title}" takes ${Math.round(time)} s`);
    }
  });
});

/** What `check_second_reader_live.py --save-demo` may save, from the best reading to the worst. */
const recorded = (check: "same" | "differ" | "only_first", also: string[] = []): Second => ({
  by: "gemma4",
  on: "2027-01-04",
  also,
  compared: readings.example.compared.map((row) => ({ ...row, check: row.name === "Amlodipine" ? check : "same" })),
});

describe("the two readers' exhibit, whatever a model reads", () => {
  const cases: [string, Second | null, RegExp][] = [
    ["nothing recorded yet", null, /Not tried live yet/],
    ["every line the same", recorded("same"), /Gemma 4 read this page on 4 January 2027: every line the same\./],
    ["a line that differs", recorded("differ"), /it differed on Amlodipine\./],
    ["a line missed and one added", recorded("only_first", ["Telma"]), /it differed on 2 lines\./],
    ["much added", recorded("differ", ["Telma AM", "Losar H", "Ecosprin AV"]), /it differed on 4 lines\./],
  ];
  for (const [what, model, says] of cases) {
    it(`still asks for a choice, in twenty seconds: ${what}`, () => {
      const markup = renderToStaticMarkup(createElement(TwoReadersExample, { recorded: model }));
      const text = markup.replace(/<[^>]+>/g, "");
      assert.match(text, says);
      assert.match(text, /Our example, not a model/);
      assert.match(text, /Confirm stays off until you choose\./);
      assert.equal(markup.match(/type="radio"/g)?.length, 3);
      assert.equal(/Not tried live yet/.test(text), model === null);
      assert.ok(seconds("Two readers check a prescription", markup, 0) <= 20);
    });
  }
});

// Lists of the tests' own, never `public/demo/dubs.json`: they hold before a run and after it.
const made = (...codes: string[]): DubList => ({
  clip_sha256: moment.sha256,
  turns: [
    { asha: true, start: 0.2, end: 4.66 },
    { asha: false, start: 6.04, end: 9.64 },
    { asha: true, start: 11.14, end: 21.32 },
  ],
  dubs: Object.fromEntries(
    codes.map((code) => [code, { file: `moment.${code}.m4a`, on: "2027-01-04", lines: [{ asha: true, start: 0.2, end: 4.6, text: `${code} line` }] }]),
  ),
});

describe("the dubbed moment", () => {
  it("offers nothing until a run has made something", () => {
    assert.deepEqual(offers(made(), moment.sha256), []);
    assert.equal(renderToStaticMarkup(createElement(Dubs, { offers: [] })), "");
    const example = renderToStaticMarkup(createElement(DubExample, { list: made() }));
    assert.match(example, /Not tried live yet/);
    assert.doesNotMatch(example, /coming soon|Play the moment/i);
    assert.match(example, /Her 1\.4 second pause before answering stays/);
  });

  it("says nothing of having been run or not before the list has been read", () => {
    const unread = renderToStaticMarkup(createElement(DubExample));
    assert.doesNotMatch(unread, /Not tried live yet|Recorded from|Play the moment/);
    assert.match(unread, /pause before answering stays/);
  });

  it("offers Hindi and English first, and says whose voices they are not", () => {
    const list = made("ta-IN", "en-IN", "hi-IN");
    const found = offers(list, moment.sha256);
    assert.deepEqual(found.map(({ language }) => language), ["Hindi", "English", "Tamil"]);
    const markup = renderToStaticMarkup(createElement(Dubs, { offers: found }));
    assert.deepEqual([...markup.matchAll(/aria-label="(Hear it in [^"]+)"/g)].map((m) => m[1]).slice(1), ["Hear it in Hindi", "Hear it in English", "Hear it in Tamil"]);
    assert.match(markup, /Dubbed by Content Studio in ready-made voices\. Not Basanti&#x27;s voice\./);
    assert.match(markup, /Recorded from Content Studio on 2027-01-04/);
    assert.equal(markup.match(/preload="none"/g)?.length, 3);
  });

  it("offers no dub of another cut of the clip", () => {
    assert.deepEqual(offers(made("hi-IN"), "another-clip"), []);
  });

  it("takes twenty seconds with every language made", () => {
    const list = made("hi-IN", "en-IN", "bn-IN", "gu-IN", "kn-IN", "ml-IN", "mr-IN", "pa-IN", "ta-IN", "te-IN");
    const markup = renderToStaticMarkup(createElement(DubExample, { list }));
    assert.match(markup, /then hear it in Hindi, English/);
    assert.ok(seconds("Hear her in your language", markup, 0) <= 20);
  });
});

describe("the twelve calls' exhibit", () => {
  // Lists of the tests' own: the marks in `public/demo/rehearsal.json` change with a run.
  const cases = twelve.cases;
  const run = (failed: number): Rehearsal => ({
    rules: [],
    cases,
    results: Object.fromEntries(
      cases.map((one, at) => [one.key, { on: "2027-01-04", passed: at >= failed, marks: [], lines: [] }]),
    ),
  });

  const drawn: [string, Rehearsal, RegExp][] = [
    ["before a run", { rules: [], cases, results: {} }, /Marks appear once run\..*Not tried live yet/],
    ["after one", run(1), /Sarvam's judge passed 11 of 12\..*Recorded from Sarvam Voice Agents' test call on 2027-01-04/],
  ];
  for (const [what, list, says] of drawn) {
    it(`says what has been run, in twenty seconds: ${what}`, () => {
      const markup = renderToStaticMarkup(createElement(RehearsalExample, { list }));
      assert.match(markup.replaceAll("&#x27;", "'").replace(/<[^>]+>/g, ""), says);
      assert.match(markup, /href="\/demo\/rehearsal"/);
      assert.ok(seconds("Twelve hard calls, rehearsed first", markup, 0) <= 20);
    });
  }
});

describe("the landing page's list of what it is built with", () => {
  const page = renderToStaticMarkup(createElement(LandingPage)).replaceAll("&#x27;", "'");
  const list = page.split("Built with Sarvam")[1];

  it("has a card for every product in the one list, and says which have not been tried live", () => {
    const cards = list.split("<li").slice(1);
    for (const { name, shown, card, tried } of products.products as { name: string; shown?: string; card: string; tried: string | null }[]) {
      const found = cards.find((html) => html.includes(`>${shown ?? name}</h3>`));
      assert.ok(found, `${name} has no card`);
      assert.ok(found.includes("<svg"), `${name} has no icon`);
      assert.ok(found.includes(card), name);
      assert.equal(found.includes("not yet tried live"), !tried, name);
    }
  });
});
