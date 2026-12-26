/**
 * The demo promises that its four steps fit in two minutes, and that the first sound is not behind a
 * wall of text. This draws every step as a visitor gets it, counts the words and adds the sound, so
 * that a step that grows fails CI instead of the promise. The README quotes the number printed here, and
 * fails the same test when it no longer does.
 */

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import path from "node:path";
import { after, before, describe, it } from "node:test";
import { Window } from "happy-dom";
import { createElement, type ComponentType } from "react";
import data from "./demo/data.json";
import moment from "./demo/moment.json";

/** A careful reader's pace on a screen, the one the plan was made with. */
const WORDS_A_MINUTE = 238;
const LIMIT_SECONDS = 120;
const BEFORE_FIRST_SOUND = 40;
/** The most words each step may show, chrome aside. Each has a few to spare, not a paragraph. */
const AT_MOST: Record<string, number> = { moment: 70, paper: 100, note: 70, yours: 110 };

// The longer wording of the two: a build without a server says "Run your own copy".
delete process.env.NEXT_PUBLIC_API_URL;

const window = new Window({ url: "http://localhost/demo" });
const PAGE = ["window", "self", "document", "navigator", "location", "sessionStorage", "HTMLElement", "Node", "Element", "MutationObserver"] as const;
for (const name of PAGE) Object.defineProperty(globalThis, name, { configurable: true, value: name === "window" || name === "self" ? window : window[name] });
Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });

type Root = import("react-dom/client").Root;
let act: typeof import("react").act;
let createRoot: typeof import("react-dom/client").createRoot;
const roots: Root[] = [];

before(async () => {
  ({ act } = await import("react"));
  ({ createRoot } = await import("react-dom/client"));
});
after(async () => {
  for (const root of roots) await act(async () => root.unmount());
  await window.happyDOM.close();
});

async function draw(component: ComponentType) {
  const host = window.document.createElement("div");
  window.document.body.replaceChildren(host);
  const root = createRoot(host as unknown as HTMLElement);
  roots.push(root);
  await act(async () => root.render(createElement(component)));
  return host as unknown as HTMLElement;
}

/** Waits for what a step loads: the demo's data and the parts that arrive with a press. */
async function until<T>(what: string, find: () => T | null | undefined | false): Promise<T> {
  for (let tries = 0; tries < 1_000; tries += 1) {
    const found = find();
    if (found) return found;
    await act(async () => new Promise((done) => setTimeout(done, 10)));
  }
  assert.fail(`never appeared: ${what}`);
}

const button = (host: HTMLElement, label: string) =>
  [...host.querySelectorAll("button")].find((candidate) => candidate.textContent?.trim().startsWith(label));

async function press(host: HTMLElement, label: string) {
  const found = await until(`the button "${label}"`, () => {
    const candidate = button(host, label);
    return candidate && !candidate.disabled ? candidate : null;
  });
  await act(async () => found.click());
}

interface Seen {
  words: number;
  /** Words of our English under what is being heard. */
  english: number;
  /** All the words of what is being heard, in both languages. */
  heard: number;
}

const count = (text: string) => text.split(/\s+/).filter((word) => /[\p{L}\p{N}]/u.test(word)).length;

/** Whether the browser would draw it. */
function shown(element: Element): boolean {
  if (element.hasAttribute("hidden") || element.classList.contains("hidden") || element.classList.contains("sr-only")) return false;
  return !["AUDIO", "SCRIPT", "STYLE"].includes(element.tagName);
}

/** The words on screen, in the order they come, up to `stop`. Captions are counted apart. */
function read(root: Element, stop?: Element | null): Seen {
  const seen: Seen = { words: 0, english: 0, heard: 0 };
  let stopped = false;
  (function walk(element: Element, caption: boolean) {
    if (element === stop) stopped = true;
    if (stopped || !shown(element)) return;
    const captioned = caption || element.hasAttribute("data-caption");
    let text = "";
    const add = () => {
      const words = count(text);
      text = "";
      if (!captioned) seen.words += words;
      else {
        seen.heard += words;
        if (!element.closest("[lang]:not(html)")) seen.english += words;
      }
    };
    if (element.tagName === "SELECT") {
      // Only the choice that shows.
      const select = element as HTMLSelectElement;
      text = select.options[select.selectedIndex]?.textContent ?? "";
      return add();
    }
    const folded = element.tagName === "DETAILS" && !element.hasAttribute("open");
    for (const child of element.childNodes) {
      if (child.nodeType === 3) {
        if (!folded) text += child.textContent;
      } else if (child.nodeType === 1 && (!folded || (child as Element).tagName === "SUMMARY")) {
        add();
        walk(child as Element, captioned);
      }
      if (stopped) break;
    }
    add();
  })(root, false);
  return seen;
}

const seconds = (words: number) => (words / WORDS_A_MINUTE) * 60;

/** Sound a visitor plays on the way: the moment, and Asha's question in the last step. */
function soundSeconds(): number {
  const calls = data.people[2].calls as { key: string; asked?: { turn: number }; captions?: { spans: number[][] } }[];
  const call = calls.find(({ key }) => key === moment.call)!;
  const [from, to] = call.captions!.spans[call.asked!.turn];
  return moment.to - moment.from + (to - from);
}

describe("the demo's two minutes", () => {
  it("puts the first sound within 40 words of the landing page", async () => {
    const { default: Landing } = await import("../app/page");
    const host = await draw(Landing);
    const play = button(host, "Play the moment")!;
    assert.ok(play, "the landing page plays the first step");
    const { words } = read(host, play);
    assert.ok(words > 0 && words <= BEFORE_FIRST_SOUND, `${words} words before the first play button`);
  });

  it("tells the story, sound and all, in under two minutes", async () => {
    const { Story } = await import("../components/demo/Story");
    const host = await draw(Story);
    const steps: Record<string, Seen> = {};
    const main = () => host.querySelector("main")!;
    let chrome = 0;
    const seeStep = (name: string) => {
      // The banner and the header are the same on every step, and are read once.
      chrome = Math.max(chrome, read(host).words - read(main()).words);
      steps[name] = read(main());
    };

    await until("the banner", () => host.querySelector("aside"));
    const play = button(host, "Play the moment")!;
    const first = read(host, play).words;
    assert.ok(first <= BEFORE_FIRST_SOUND, `${first} words before the first play button of /demo`);

    await press(host, "Play the moment");
    const audio = await until("the timeline", () => host.querySelector("ol[aria-label='Inside the call']") && host.querySelector("audio[aria-label='The moment']"));
    await act(async () => void audio.dispatchEvent(new window.Event("ended", { bubbles: false }) as unknown as Event));
    await until("the note", () => main().textContent!.includes("this morning: forgot"));
    seeStep("moment");

    await press(host, "How did she know?");
    await until("the paper", () => button(host, "This is right, confirm"));
    seeStep("paper");

    await press(host, "This is right, confirm");
    await until("the note from the call", () => main().textContent!.includes("slept soundly"));
    seeStep("note");

    await press(host, "Your turn");
    await until("the week's count", () => main().textContent!.includes("You talked on 0 days this week"));
    seeStep("yours");
    await press(host, "We talked today");
    await until("the week to move", () => main().textContent!.includes("You talked on 1 day this week"));

    const words = chrome + Object.values(steps).reduce((total, step) => total + step.words, 0);
    const heard = Object.values(steps).reduce((total, step) => total + step.heard, 0);
    const english = Object.values(steps).reduce((total, step) => total + step.english, 0);
    const sound = soundSeconds();
    const total = seconds(words) + sound;
    console.log(
      `demo budget: ${Math.round(total)} s = ${words} words at ${WORDS_A_MINUTE} a minute + ${sound.toFixed(1)} s of sound; ` +
        `${Math.round(total + seconds(heard))} s if the ${heard} caption words are read on top of the sound. ` +
        `Per step: ${Object.entries(steps).map(([name, step]) => `${name} ${step.words}`).join(", ")}; around them ${chrome}.`,
    );
    for (const [name, step] of Object.entries(steps))
      assert.ok(step.words <= AT_MOST[name], `the step "${name}" shows ${step.words} words, over its ${AT_MOST[name]}`);
    assert.ok(total <= LIMIT_SECONDS, `the story takes ${Math.round(total)} s`);
    const readme = readFileSync(path.join(import.meta.dirname, "../../../README.md"), "utf-8");
    const quoted = Number(/\*\*about (\d+) seconds\*\*/.exec(readme)?.[1]);
    assert.ok(Math.abs(quoted - total) <= 2, `the README says ${quoted} s and the story takes ${Math.round(total)} s`);
    // Captions take no time of their own only if our English can be read while its turn is heard.
    assert.ok(seconds(english) <= moment.to - moment.from, `${english} words of captions cannot be read during the sound`);
  });
});
