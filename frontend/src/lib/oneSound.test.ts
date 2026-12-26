import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import path from "node:path";
import { after, describe, it } from "node:test";
import { Window } from "happy-dom";
import { hush, oneSoundAtATime } from "./oneSound";

const window = new Window();
const page = window.document as unknown as Document;
after(async () => window.happyDOM.close());

/** Three players, each of which counts how often it was paused. */
function players() {
  page.body.innerHTML = '<section><audio id="a"></audio></section><audio id="b"></audio><video id="c"></video>';
  const paused: Record<string, number> = { a: 0, b: 0, c: 0 };
  for (const player of page.querySelectorAll<HTMLMediaElement>("audio, video"))
    player.pause = () => void (paused[player.id] += 1);
  return paused;
}

const start = (id: string) => page.getElementById(id)!.dispatchEvent(new window.Event("play") as unknown as Event);

describe("one sound at a time", () => {
  it("pauses every other player on the page when one starts, wherever it is", () => {
    const stop = oneSoundAtATime(page);
    const paused = players();
    start("a");
    assert.deepEqual(paused, { a: 0, b: 1, c: 1 });
    start("b");
    assert.deepEqual(paused, { a: 1, b: 1, c: 2 });
    stop();
    start("c");
    assert.deepEqual(paused, { a: 1, b: 1, c: 2 }, "and nothing once it is taken away");
  });

  it("can quiet them all, for a microphone that is about to listen", () => {
    const paused = players();
    hush(page);
    assert.deepEqual(paused, { a: 1, b: 1, c: 1 });
  });

  it("is put once, around the whole app, so that no player has to know about another", () => {
    const layout = readFileSync(path.join(import.meta.dirname, "../app/layout.tsx"), "utf-8");
    assert.equal(layout.split("<OneSound />").length, 2);
  });
});
