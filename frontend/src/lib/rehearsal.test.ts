/**
 * The talk with Asha, without a browser or Sarvam's SDK: each way it can start, stop and go wrong.
 * And what the page says of the two judges.
 */

import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { releasing } from "./rehearsal/browser";
import { changed, score, verdict, type Rehearsal, type Result } from "./rehearsal/list";
import {
  CONNECT_SECONDS,
  hush,
  NO_ANSWER,
  NO_MICROPHONE,
  NOT_STARTED,
  reason,
  talk,
  type Deps,
  type Line,
  type Over,
  type Phase,
  type SessionEvents,
} from "./rehearsal/talk";

const settled = () => new Promise((resolve) => setImmediate(resolve));

function deferred<T = void>() {
  let resolve!: (value: T) => void;
  let reject!: (error: Error) => void;
  const promise = new Promise<T>((yes, no) => {
    resolve = yes;
    reject = no;
  });
  return { promise, resolve, reject };
}

/** A talk in a world where the microphone, the SDK and the clock do as each test says. */
function world({ microphone = Promise.resolve(), connecting = Promise.resolve(), starting = Promise.resolve() } = {}) {
  let now = 1_000;
  const timers = new Map<number, { at: number; run: () => void }>();
  let next = 0;
  const did: string[] = [];
  const written: unknown[][] = [];
  const disconnect = deferred();
  let events!: SessionEvents;
  const log = {
    log: (...words: unknown[]) => void written.push(words),
    warn: (...words: unknown[]) => void written.push(words),
    error: (...words: unknown[]) => void written.push(words),
  };
  const real = { ...log };
  const deps: Deps = {
    microphone: () => microphone,
    connect: async (listening) => {
      events = listening;
      await connecting;
      did.push("connect");
      return {
        start: async () => {
          did.push("start");
          await starting;
          did.push("started");
          log.log("[SDK] Got signed URL:", "wss://single-use"); // as the SDK does, once it has it
        },
        stop: async () => void did.push("stop"),
        waitForDisconnect: () => disconnect.promise,
        mute: () => void did.push("mute"),
      };
    },
    now: () => now,
    setTimeout: (run, ms) => {
      timers.set(++next, { at: now + ms, run });
      return next as unknown as ReturnType<typeof setTimeout>;
    },
    clearTimeout: (timer) => void timers.delete(timer as unknown as number),
    log,
  };
  const phases: Phase[] = [];
  const lines: Line[] = [];
  const over: Over[] = [];
  let endsAt = 0;
  const running = talk(deps, 110, {
    onPhase: (phase) => phases.push(phase),
    onTime: (at) => (endsAt = at),
    onLine: (line) => lines.push(line),
    onOver: (ending) => over.push(ending),
  });
  return {
    running,
    did,
    phases,
    lines,
    over,
    log,
    real,
    written,
    timers,
    disconnect,
    events: () => events,
    endsAt: () => endsAt,
    after(ms: number) {
      now += ms;
      for (const [id, timer] of [...timers]) {
        if (timer.at <= now && timers.delete(id)) timer.run();
      }
    },
  };
}

describe("a talk with Asha", () => {
  it("asks for the microphone first: refused, nothing is downloaded or asked of the server", async () => {
    const it_ = world({ microphone: Promise.reject(new Error("NotAllowedError")) });
    await settled();
    assert.deepEqual(it_.did, []);
    assert.deepEqual(it_.over, [{ why: "failed", problem: NO_MICROPHONE }]);
  });

  it("listens, speaks, and is hung up once by the parent", async () => {
    const it_ = world();
    await settled();
    it_.events().state("listening");
    it_.events().transcript("bot", " नमस्ते! ");
    it_.events().transcript("user", "हाँ जी");
    it_.events().transcript("bot", "  ");
    it_.events().state("speaking");
    assert.deepEqual(it_.phases, ["asking", "connecting", "listening", "speaking"]);
    assert.deepEqual(it_.lines, [{ who: "asha", text: "नमस्ते!" }, { who: "parent", text: "हाँ जी" }]);
    it_.running.end();
    it_.running.end();
    await settled();
    assert.deepEqual(it_.did, ["connect", "start", "started", "stop"]);
    assert.deepEqual(it_.over, [{ why: "you", problem: undefined }]);
    assert.equal(it_.timers.size, 0);
    it_.events().transcript("bot", "too late");
    assert.equal(it_.lines.length, 2);
  });

  it("is ended by our own timer, whatever the other end does", async () => {
    const it_ = world();
    await settled();
    it_.events().state("listening");
    assert.equal(it_.endsAt(), 1_000 + 110_000);
    it_.after(109_999);
    assert.deepEqual(it_.over, []);
    it_.after(1);
    await settled();
    assert.deepEqual(it_.over, [{ why: "time", problem: undefined }]);
    assert.equal(it_.did.filter((done) => done === "stop").length, 1);
  });

  it("starts nothing when it is ended while the SDK is still downloading", async () => {
    const download = deferred();
    const it_ = world({ connecting: download.promise });
    await settled();
    it_.running.end();
    download.resolve();
    await settled();
    assert.deepEqual(it_.did, ["connect"]);
    assert.deepEqual(it_.over.map(({ why }) => why), ["you"]);
    assert.equal(it_.log.warn, it_.real.warn, "the console is as it was");
  });

  it("is stopped again when it was ended while still opening", async () => {
    const opening = deferred();
    const it_ = world({ starting: opening.promise });
    await settled();
    it_.running.end();
    await settled();
    opening.resolve();
    await settled();
    assert.deepEqual(it_.did, ["connect", "start", "stop", "started", "stop"]);
    assert.deepEqual(it_.written, [], "the address it was given late is not written either");
    assert.equal(it_.log.log, it_.real.log, "and then the console is as it was");
  });

  it("gives up on a connection that does not open", async () => {
    const it_ = world();
    await settled();
    it_.after(CONNECT_SECONDS * 1000);
    await settled();
    assert.deepEqual(it_.over, [{ why: "failed", problem: NO_ANSWER }]);
    assert.ok(it_.did.includes("stop"));
  });

  it("says what our server said when it refused", async () => {
    const it_ = world({ starting: Promise.reject(new Error('Rate limit exceeded. {"detail":"Today\'s talks are used up."}')) });
    await settled();
    assert.deepEqual(it_.over, [{ why: "failed", problem: "Today's talks are used up." }]);
    assert.ok(it_.did.includes("stop"));
  });

  it("lets Asha's goodbye finish before hanging up, even as the line closes", async () => {
    const it_ = world();
    await settled();
    it_.events().state("listening");
    it_.events().audio(2);
    it_.events().audio(1);
    it_.events().hungUp();
    it_.disconnect.resolve();
    it_.events().state("error");
    await settled();
    assert.deepEqual(it_.phases.at(-1), "goodbye");
    assert.ok(it_.did.includes("mute") && !it_.did.includes("stop"));
    it_.after(3_000 + 399);
    assert.deepEqual(it_.over, []);
    it_.after(1);
    assert.deepEqual(it_.over, [{ why: "asha", problem: undefined }]);
  });

  it("says when the line dropped, and whether it had ever opened", async () => {
    const dropped = world();
    await settled();
    dropped.events().state("listening");
    dropped.disconnect.resolve();
    await settled();
    assert.deepEqual(dropped.over, [{ why: "lost", problem: undefined }]);

    const never = world();
    await settled();
    never.events().state("error");
    assert.deepEqual(never.over, [{ why: "failed", problem: NO_ANSWER }]);
  });

  it("keeps the SDK's lines out of the console while it lasts, and no others", async () => {
    const it_ = world();
    await settled();
    it_.log.log("[SDK] Got signed URL:", "wss://single-use");
    it_.log.warn("[SDK] Full message:", "{}");
    it_.log.error("Raw message:", { content: "what was said" });
    it_.log.error("Something of ours", "[SDK]");
    assert.deepEqual(it_.written, [["Something of ours", "[SDK]"]]);
    it_.running.end();
    await settled();
    it_.log.log("[SDK] after");
    assert.deepEqual(it_.written.at(-1), ["[SDK] after"]);
    assert.equal(it_.log.log, it_.real.log);
  });

  it("restores the console only after the last of two talks that overlap", () => {
    const written: unknown[] = [];
    const log = { log: (word: unknown) => void written.push(word), warn: () => {}, error: () => {} };
    const real = log.log;
    const first = hush(log);
    const second = hush(log);
    first();
    first(); // releasing twice is once
    log.log("[SDK] still hidden");
    second();
    assert.equal(log.log, real);
    assert.deepEqual(written, []);
  });

  it("repeats only our server's words from an error", () => {
    assert.equal(reason(new Error('Server error: {"detail":"Calls are stopped on this server."}')), "Calls are stopped on this server.");
    for (const other of [new Error("Failed to fetch"), new Error("{not json}"), new Error('{"url":"wss://x"}'), "boom"]) {
      assert.equal(reason(other), NOT_STARTED);
    }
  });
});

describe("the SDK's microphone", () => {
  it("is closed even when the stop arrives while it is still opening", async () => {
    const opening = deferred();
    const did: string[] = [];
    let open = false;
    const audio = releasing({
      start: async () => {
        await opening.promise;
        open = true;
      },
      stop: async () => {
        did.push(open ? "stop, open" : "stop, not yet open");
        open = false;
      },
    });
    const started = audio.start();
    await audio.stop();
    opening.resolve();
    await started;
    assert.deepEqual(did, ["stop, not yet open", "stop, open"]);
    assert.equal(open, false);
  });
});

const result = (passed: boolean, ...now: (string | null)[]): Result => ({
  on: "2027-01-04",
  passed,
  marks: [],
  lines: now.map((said) => ({ who: "asha", text: "…", now: said })),
});

describe("the two judges", () => {
  it("are said in one sentence, so that where they disagree is read at once", () => {
    assert.equal(verdict(result(true, null, null)), "Passed. Our check would have changed nothing either.");
    assert.equal(verdict(result(true, null, "x")), "Passed. Our check would still have replaced line 2.");
    assert.equal(verdict(result(false, "", null, "x")), "Failed. Our check would have replaced lines 1 and 3.");
    assert.equal(verdict(result(false, null)), "Failed. Our check would have changed nothing.");
    assert.deepEqual(changed([{ now: "" }, { now: null }]), [1], "a line not said at all is a change");
  });

  it("are counted over the calls that have been run", () => {
    const list: Rehearsal = {
      rules: [],
      cases: ["a", "b", "c"].map((key) => ({ key, title: key, category: "x", language: "Hindi", checks: [] })),
      results: { a: result(true, "x"), b: { ...result(false, null), on: "2027-01-05" }, gone: result(true) },
    };
    assert.deepEqual(score(list), { run: 2, passed: 1, changed: 1, on: "2027-01-05" });
  });
});
