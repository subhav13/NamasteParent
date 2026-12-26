/**
 * The microphone is let go of: at the end of a note, on leaving the screen, and when the screen
 * has gone before the browser answered.
 */

import assert from "node:assert/strict";
import { after, before, describe, it } from "node:test";
import { Window } from "happy-dom";
import { createElement } from "react";

const window = new Window({ url: "http://localhost/dashboard" });
const PAGE = ["window", "self", "document", "navigator", "HTMLElement", "Node", "Element"] as const;
for (const name of PAGE) Object.defineProperty(globalThis, name, { configurable: true, value: name === "window" || name === "self" ? window : window[name] });
Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });

/** A microphone that says when it was let go of, and a recorder that gives one chunk. */
const opened: { stopped: boolean }[] = [];
let answer: () => void = () => {};
Object.defineProperty(window.navigator, "mediaDevices", {
  value: {
    getUserMedia: () =>
      new Promise((done) => {
        answer = () => {
          const track = { stopped: false, stop: () => void (track.stopped = true) };
          opened.push(track);
          done({ getTracks: () => [track] });
        };
      }),
  },
});
class Recorder {
  state = "inactive";
  mimeType = "audio/webm";
  ondataavailable: (event: { data: Blob }) => void = () => {};
  onstop: (() => void) | null = null;
  constructor(readonly stream: unknown) {}
  start() {
    this.state = "recording";
  }
  stop() {
    this.state = "inactive";
    this.ondataavailable({ data: new Blob(["sound"]) });
    this.onstop?.();
  }
}
Object.assign(globalThis, { MediaRecorder: Recorder });

let act: typeof import("react").act;
let createRoot: typeof import("react-dom/client").createRoot;
let useRecorder: typeof import("./useRecorder").useRecorder;

before(async () => {
  ({ act } = await import("react"));
  ({ createRoot } = await import("react-dom/client"));
  ({ useRecorder } = await import("./useRecorder"));
});
after(() => window.happyDOM.close());

async function mount() {
  const notes: Blob[] = [];
  let recorder!: ReturnType<typeof useRecorder>;
  function Probe() {
    recorder = useRecorder((note) => notes.push(note), () => {});
    return null;
  }
  const root = createRoot(window.document.createElement("div") as unknown as HTMLElement);
  await act(async () => root.render(createElement(Probe)));
  return { notes, root, get recorder() { return recorder; } };
}

describe("a voice note", () => {
  it("opens the microphone once however often it is tapped, and lets it go at the end", async () => {
    const page = await mount();
    const before = opened.length;
    await act(async () => {
      void page.recorder.start();
      void page.recorder.start();
    });
    await act(async () => answer());
    assert.equal(opened.length - before, 1);
    assert.equal(page.recorder.recording, true);
    await act(async () => page.recorder.stop());
    assert.deepEqual([page.notes.length, page.notes[0].type, opened.at(-1)!.stopped], [1, "audio/webm", true]);
    await act(async () => page.root.unmount());
  });

  it("sends nothing and lets go when the screen is left while it records", async () => {
    const page = await mount();
    await act(async () => void page.recorder.start());
    await act(async () => answer());
    await act(async () => page.root.unmount());
    assert.deepEqual([page.notes.length, opened.at(-1)!.stopped], [0, true]);
  });

  it("lets go at once when the screen has gone before the browser answered", async () => {
    const page = await mount();
    await act(async () => void page.recorder.start());
    await act(async () => page.root.unmount());
    await act(async () => answer());
    assert.equal(opened.at(-1)!.stopped, true);
  });
});
