/**
 * The talk's real browser and Sarvam's SDK. The SDK is downloaded on the tap that starts a talk and
 * not before, and its base address is our server, which holds the key.
 */

import type { BrowserAudioInterface } from "@sarvam/voice-agents-sdk/browser";
import { createApiClient } from "../apiClient";
import { demo } from "../demo/mode";
import { HAS_SERVER } from "../hosting";
import { session } from "../session";
import { NOT_STARTED, type Deps, type Line, type SessionEvents } from "./talk";

const API = (process.env.NEXT_PUBLIC_API_URL ?? "").replace(/\/+$/, "");
/** Set when the site is built for a server that lets visitors talk without an account. */
const OPEN_BUILD = process.env.NEXT_PUBLIC_REHEARSAL_OPEN === "1";

export interface Language {
  name: string;
  variables: Record<string, string>;
}

export type Offer =
  | { available: false }
  | { available: true; closed: string | null; seconds: number; rupees: number; languages: Language[] };

/** The demo's people have no token: a visitor is a visitor, whatever else the browser remembers. */
const token = () => (demo.isOn() ? null : session.get());

// Its own client, and the real fetch: the demo's recorded answers know nothing of a talk.
const client = createApiClient({
  baseUrl: `${API}/api/rehearsal`,
  getToken: async () => token(),
  onUnauthorized: () => {}, // the offer is then not shown; the dashboard signs out by itself
});

/** Whether there is any server to ask. A plain demo asks none. */
export const mayOffer = () => HAS_SERVER && (OPEN_BUILD || token() !== null);

export const offer = () => client.request<Offer>("");

/** `language` is the talk's: our check reads the words by its rules, as a phone call would. */
export const check = (lines: Line[], language: string) =>
  client.request<{ lines: { now: string | null }[] }>("/check", {
    method: "POST",
    body: { language, lines: lines.slice(0, 120).map(({ who, text }) => ({ who, text: text.slice(0, 1000) })) },
  });

/**
 * The SDK's microphone closes what it has open when it is stopped, but a stop that arrives while it
 * is still opening leaves it recording. So a stop is remembered, and done again once it has opened.
 */
export function releasing<T extends Pick<BrowserAudioInterface, "start" | "stop">>(audio: T): T {
  const start = audio.start.bind(audio);
  const stop = audio.stop.bind(audio);
  let stopped = false;
  audio.stop = async () => {
    stopped = true;
    await stop();
  };
  audio.start = async (onInput) => {
    try {
      await start(onInput);
    } finally {
      if (stopped) await stop();
    }
  };
  return audio;
}

const RATE = 16000;

async function connect(language: Language, events: SessionEvents) {
  const { BrowserAudioInterface, ConversationAgent, InteractionType } = await import("@sarvam/voice-agents-sdk/browser");
  const signedIn = token();
  const agent = new ConversationAgent({
    apiKey: "", // our server adds the key, and it never comes here
    baseUrl: `${API}/api/rehearsal/`,
    customHeaders: signedIn ? { Authorization: `Bearer ${signedIn}` } : {},
    audioInterface: releasing(new BrowserAudioInterface(RATE)),
    config: {
      user_identifier_type: "custom",
      user_identifier: "rehearsal",
      // The server uses its own IDs, whatever is put here.
      org_id: "-",
      workspace_id: "-",
      app_id: "-",
      interaction_type: InteractionType.CALL,
      input_sample_rate: RATE,
      output_sample_rate: RATE,
      agent_variables: language.variables,
      initial_language_name: language.name as never,
    },
    transcriptCallback: async ({ role, content }) => events.transcript(role, content),
    stateCallback: (state) => events.state(state),
    endCallback: async () => events.hungUp(),
    // Two bytes a sample, and four base64 characters for three bytes.
    audioCallback: async ({ audio_base64 }) => events.audio((audio_base64.length * 3) / 4 / 2 / RATE),
  });
  return {
    start: () => agent.start(),
    stop: () => agent.stop(),
    waitForDisconnect: () => agent.waitForDisconnect(),
    mute: () => agent.mute(),
  };
}

export const inBrowser = (language: Language): Deps => ({
  async open() {
    const now = await offer();
    return now.available ? now.closed : NOT_STARTED;
  },
  async microphone() {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    stream.getTracks().forEach((track) => track.stop());
  },
  connect: (events) => connect(language, events),
  now: () => Date.now(),
  setTimeout: (run, ms) => setTimeout(run, ms),
  clearTimeout: (timer) => clearTimeout(timer),
  log: console,
});
