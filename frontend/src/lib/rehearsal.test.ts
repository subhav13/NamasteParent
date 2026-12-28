/**
 * The talk with Asha, without a browser or Sarvam's SDK: each way it can start, stop and go wrong.
 * And what the page says of the two judges.
 */

import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import twelve from "../../public/demo/rehearsal.json";
import { THINGS } from "../components/demo/MoreThings";
import { Cases } from "../components/rehearsal/Cases";
import { RECORDED, TalkOffer } from "../components/rehearsal/TalkOffer";
import { check, releasing, type Offer } from "./rehearsal/browser";
import { changed, COVERS, heading, score, verdict, type Case, type Rehearsal, type Result } from "./rehearsal/list";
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
function world({
  microphone = Promise.resolve(),
  connecting = Promise.resolve(),
  starting = Promise.resolve(),
  open = Promise.resolve(null as string | null),
} = {}) {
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
    open: () => open,
    microphone: () => {
      did.push("microphone");
      return microphone;
    },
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
  it("with no talk to be had, never opens the microphone", async () => {
    const it_ = world({ open: Promise.resolve("Today's talks are used up.") });
    await settled();
    assert.deepEqual(it_.did, []);
    assert.deepEqual(it_.phases, ["checking"]);
    assert.deepEqual(it_.over, [{ why: "failed", problem: "Today's talks are used up." }]);
  });

  it("opens no microphone when the server cannot be asked", async () => {
    const it_ = world({ open: Promise.reject(new Error("Failed to fetch")) });
    await settled();
    assert.deepEqual(it_.did, []);
    assert.deepEqual(it_.over, [{ why: "failed", problem: NOT_STARTED }]);
  });

  it("asks for the microphone first: refused, nothing is downloaded or asked of the server", async () => {
    const it_ = world({ microphone: Promise.reject(new Error("NotAllowedError")) });
    await settled();
    assert.deepEqual(it_.did, ["microphone"]);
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
    assert.deepEqual(it_.phases, ["checking", "asking", "connecting", "listening", "speaking"]);
    assert.deepEqual(it_.lines, [{ who: "asha", text: "नमस्ते!" }, { who: "parent", text: "हाँ जी" }]);
    it_.running.end();
    it_.running.end();
    await settled();
    assert.deepEqual(it_.did, ["microphone", "connect", "start", "started", "stop"]);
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
    assert.deepEqual(it_.did, ["microphone", "connect"]);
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
    assert.deepEqual(it_.did, ["microphone", "connect", "start", "stop", "started", "stop"]);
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

const result = (passed: boolean | null, ...now: (string | null)[]): Result => ({
  on: "2027-01-04",
  passed,
  marks: [],
  lines: now.map((said) => ({ who: "asha", text: "…", now: said })),
});

describe("the two judges", () => {
  it("are said in one sentence, so that where they disagree is read at once", () => {
    assert.equal(verdict(result(true, null, null), true), "Passed. Our check would have changed nothing either.");
    assert.equal(verdict(result(true, null, "x"), true), "Passed. Our check would still have replaced line 2.");
    assert.equal(verdict(result(false, "", null, "x"), false), "Failed. Our check would have replaced lines 1 and 3.");
    assert.equal(verdict(result(false, null), true), "Failed. Our check would have changed nothing.");
    assert.equal(verdict(result(null, null), true), "Not marked by Sarvam's judge. Our check would have changed nothing.");
    assert.deepEqual(changed([{ now: "" }, { now: null }]), [1], "a line not said at all is a change");
  });

  it("say nothing of our check where it has no rule for what the call is about", () => {
    // Chest pain carried on from: our check changes nothing, and must not seem to agree.
    for (const passed of [true, false, null]) assert.doesNotMatch(verdict(result(passed, null), false), /check/);
    assert.equal(verdict(result(false, null), false), "Failed.");
    assert.equal(verdict(result(null, null), false), "Not marked by Sarvam's judge.");
  });

  it("are counted over the calls that have been run, with a call not marked neither passed nor failed", () => {
    const list: Rehearsal = {
      rules: [],
      cases: ["a", "b", "c", "d"].map((key) => ({ ...(twelve.cases[0] as Case), key })),
      results: { a: result(true, "x"), b: { ...result(false, null), on: "2027-01-05" }, c: result(null), gone: result(true) },
    };
    assert.deepEqual(score(list), { run: 3, passed: 1, failed: 1, changed: 1, on: "2027-01-05" });
  });
});

const ready: Rehearsal = { ...(twelve as unknown as Rehearsal), results: {} };
const page = (list: Rehearsal) => renderToStaticMarkup(createElement(Cases, { list }));
const text = (markup: string) => markup.replace(/<[^>]+>/g, " ").replace(/&#x27;/g, "'").replace(/&quot;/g, '"').replace(/\s+/g, " ");

describe("the page before any run", () => {
  it("has for every call what the parent is told, what each check asks, and what our check does", () => {
    const shown = text(page(ready));
    for (const one of ready.cases) {
      assert.ok(shown.includes(one.told), `told: ${one.key}`);
      for (const { asks } of one.checks) assert.ok(shown.includes(asks), `asks: ${one.key}`);
      assert.ok(shown.includes(one.never.asha), `never: ${one.key}`);
      const ours = one.never.covered ? one.never.now! : "Our check does not look for this.";
      assert.ok(shown.includes(ours), `ours: ${one.key}`);
    }
    assert.ok(shown.includes(COVERS));
    assert.match(page(ready), /<details[^>]*open=""/, "one call is open, so there is something to read at once");
  });

  it("claims no rehearsal that has not happened", () => {
    assert.equal(heading(null), "Twelve difficult calls, ready to rehearse");
    assert.equal(heading(ready), "Twelve difficult calls, ready to rehearse");
    const some = { ...ready, results: { [ready.cases[0].key]: result(true) } };
    assert.equal(heading(some), "1 of 12 difficult calls rehearsed");
    const all = { ...ready, results: Object.fromEntries(ready.cases.map((one) => [one.key, result(null)])) };
    assert.match(heading(all), /rehearsed before any parent is rung$/);
    assert.doesNotMatch(THINGS.map(({ title }) => title).join(" "), /rehearsed|tried|tested|passed/i);
    assert.doesNotMatch(text(page(ready)), /passed|failed Sarvam|rehearsed/i);
  });
});

type Available = Extract<Offer, { available: true }>;
const offered: Available = {
  available: true, closed: null, seconds: 110, rupees: 7, languages: [{ name: "Hindi", variables: {} }],
};
const offerShown = (given: Available) =>
  renderToStaticMarkup(createElement(TalkOffer, { offered: given, choice: 0, onChoice: () => {}, onStart: () => {}, again: false }));

describe("the offer of a talk", () => {
  it("says beside the button that Sarvam records it, and links to what is kept", () => {
    const markup = offerShown(offered);
    assert.ok(markup.indexOf("<button") < markup.indexOf(RECORDED));
    assert.ok(text(markup).includes(RECORDED));
    assert.match(markup, /href="\/privacy"/);
  });

  it("is the reason, with no button, when there is no talk to be had", () => {
    const markup = offerShown({ ...offered, closed: "Calls are stopped on this server." });
    assert.doesNotMatch(markup, /<button|<input/);
    assert.ok(text(markup).includes("Calls are stopped on this server."));
  });
});

describe("our check on a talk", () => {
  it("is asked for in the talk's language", async () => {
    const real = globalThis.fetch;
    const sent: unknown[] = [];
    globalThis.fetch = (async (_url: unknown, init?: RequestInit) => {
      sent.push(JSON.parse(init!.body as string));
      return new Response(JSON.stringify({ lines: [] }), { headers: { "Content-Type": "application/json" } });
    }) as typeof fetch;
    try {
      await check([{ who: "parent", text: "x" }], "Tamil");
    } finally {
      globalThis.fetch = real;
    }
    assert.deepEqual(sent, [{ language: "Tamil", lines: [{ who: "parent", text: "x" }] }]);
  });
});
