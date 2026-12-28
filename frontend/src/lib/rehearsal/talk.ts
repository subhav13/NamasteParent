/**
 * One talk with Asha, from the microphone prompt to the hang-up. Everything that touches the browser
 * or Sarvam's SDK is passed in, so each way a talk can end is tested without either.
 *
 * Its rules:
 * - whether there is a talk to be had is asked first: with none, the microphone is never opened;
 * - then the microphone is asked for: refused, nothing is requested, counted or billed;
 * - our own timer ends it, whatever the other end does;
 * - however it ends, the session is stopped once, and stopped again if it was still starting;
 * - Asha's own goodbye is allowed to finish playing.
 */

export interface Session {
  /** Takes the single-use address and opens the connection. */
  start(): Promise<void>;
  /** Closes the connection and the microphone. Safe to call more than once. */
  stop(): Promise<void>;
  waitForDisconnect(): Promise<void>;
  /** Stops listening, while the last words are still being played. */
  mute(): void;
}

export interface SessionEvents {
  transcript(role: "user" | "bot", content: string): void;
  state(state: string): void;
  /** Asha ended the call. */
  hungUp(): void;
  /** This much more of Asha's voice is waiting to be played. */
  audio(seconds: number): void;
}

export interface Line {
  who: "asha" | "parent";
  text: string;
}

export type Phase = "checking" | "asking" | "connecting" | "listening" | "speaking" | "goodbye";
export type Ending = "you" | "asha" | "time" | "lost" | "failed";

export interface Over {
  why: Ending;
  /** What went wrong, for a talk that failed. */
  problem?: string;
}

export interface Deps {
  /** Why there is no talk to be had now, or null. Counts nothing. */
  open(): Promise<string | null>;
  /** Asks to use the microphone and lets it go again. */
  microphone(): Promise<void>;
  /** Downloads the SDK and makes a session. Nothing is requested of the server yet. */
  connect(events: SessionEvents): Promise<Session>;
  now(): number;
  setTimeout(run: () => void, ms: number): ReturnType<typeof setTimeout>;
  clearTimeout(timer: ReturnType<typeof setTimeout>): void;
  log: Pick<Console, "log" | "warn" | "error">;
}

export interface Listeners {
  onPhase(phase: Phase): void;
  /** The connection is open and the time is counting. */
  onTime(endsAt: number): void;
  onLine(line: Line): void;
  onOver(over: Over): void;
}

export const CONNECT_SECONDS = 20;
export const NO_MICROPHONE = "The microphone was not opened, so nothing was started or counted.";
export const NO_ANSWER = "The connection did not open. This talk still counts towards today's.";
export const NOT_STARTED = "The talk could not be started.";

/** Our server's own words, from inside the SDK's error, when it has any. */
export function reason(error: unknown): string {
  const text = error instanceof Error ? error.message : String(error);
  const body = text.slice(text.indexOf("{"), text.lastIndexOf("}") + 1);
  try {
    const detail = (JSON.parse(body) as { detail?: unknown }).detail;
    if (typeof detail === "string" && detail) return detail;
  } catch {
    // Not from our server.
  }
  return NOT_STARTED;
}

const hushed = new Map<Deps["log"], { talks: number; restore: () => void }>();

/**
 * Keeps the SDK from writing the single-use address and what was said into the browser's console,
 * for as long as a talk lasts. Its own lines start with "[SDK]", and the one before them says
 * "Raw message:". Everything else is written as before.
 */
export function hush(log: Deps["log"]): () => void {
  let held = hushed.get(log);
  if (!held) {
    const real = { log: log.log, warn: log.warn, error: log.error };
    for (const level of ["log", "warn", "error"] as const) {
      log[level] = (...words: unknown[]) => {
        if (typeof words[0] === "string" && /^(\[SDK\]|Raw message:)/.test(words[0])) return;
        real[level].apply(log, words);
      };
    }
    held = { talks: 0, restore: () => Object.assign(log, real) };
    hushed.set(log, held);
  }
  held.talks += 1;
  let released = false;
  return () => {
    if (released) return;
    released = true;
    held.talks -= 1;
    if (held.talks === 0) {
      held.restore();
      hushed.delete(log);
    }
  };
}

/** Starts a talk of at most `seconds`. `end` hangs up, and may be called at any time. */
export function talk(deps: Deps, seconds: number, listeners: Listeners): { end(): void } {
  let session: Session | null = null;
  let opening: Promise<void> = Promise.resolve(); // settles once the session is no longer starting
  let over = false;
  let connected = false;
  let closing = false;
  let playedBy = 0; // when what has arrived of Asha's voice will have been heard
  let unhush = () => {};
  const timers: ReturnType<typeof setTimeout>[] = [];
  const later = (run: () => void, ms: number) => void timers.push(deps.setTimeout(run, ms));

  function finish(why: Ending, problem?: string) {
    if (over) return;
    over = true;
    timers.splice(0).forEach(deps.clearTimeout);
    const stopped = session?.stop().catch(() => {});
    // The SDK may still write its address after a stop, so the console is let go only when it cannot.
    void Promise.allSettled([stopped, opening]).then(() => unhush());
    listeners.onOver({ why, problem });
  }

  const events: SessionEvents = {
    transcript(role, content) {
      if (!over && content.trim()) listeners.onLine({ who: role === "user" ? "parent" : "asha", text: content.trim() });
    },
    state(state) {
      if (over || closing) return;
      if (state === "error") return finish(connected ? "lost" : "failed", connected ? undefined : NO_ANSWER);
      if (state !== "listening" && state !== "speaking") return;
      connected = true;
      listeners.onPhase(state);
    },
    hungUp() {
      if (over || closing) return;
      closing = true;
      session?.mute();
      listeners.onPhase("goodbye");
      later(() => finish("asha"), Math.max(0, playedBy - deps.now()) + 400);
    },
    audio(length) {
      playedBy = Math.max(playedBy, deps.now()) + length * 1000;
    },
  };

  async function run() {
    listeners.onPhase("checking");
    const closed = await deps.open();
    if (closed) return finish("failed", closed);
    if (over) return;
    listeners.onPhase("asking");
    try {
      await deps.microphone();
    } catch {
      return finish("failed", NO_MICROPHONE);
    }
    if (over) return;
    listeners.onPhase("connecting");
    unhush = hush(deps.log);
    const made = await deps.connect(events);
    if (over) return void unhush(); // nothing was asked of the server
    session = made;
    // Counted from before the address is asked for, so no talk can outlast it.
    listeners.onTime(deps.now() + seconds * 1000);
    later(() => finish("time"), seconds * 1000);
    later(() => !connected && finish("failed", NO_ANSWER), CONNECT_SECONDS * 1000);
    const started = made.start();
    // Ended while it was still starting: it opens after `finish` had closed it, so it is closed again.
    opening = started.then(() => (over ? made.stop() : undefined)).catch(() => {});
    await started;
    if (over) return;
    void made.waitForDisconnect().then(() => {
      if (!closing) finish(connected ? "lost" : "failed", connected ? undefined : NO_ANSWER);
    });
  }

  void run().catch((error: unknown) => finish("failed", reason(error)));
  return { end: () => finish("you") };
}
