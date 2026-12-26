/**
 * The demo's story, one step at a time. The last three steps hold what the visitor confirmed,
 * so none of them can be reached without confirming.
 */

import { nextCall } from "../nextCall";
import { DEFAULT_TIME_ZONE } from "../schedule";
import type { Reminder } from "../types";
import trace from "./trace.json";

export const STEPS = {
  clue: "A clue",
  paper: "The paper",
  decide: "You decide",
  told: "What Asha will be told",
  call: "The call",
  yours: "Your turn",
} as const;

export type StepName = keyof typeof STEPS;
export const STEP_ORDER = Object.keys(STEPS) as StepName[];

export type Story =
  | { step: "clue" | "paper" | "decide" }
  | { step: "told" | "call" | "yours"; confirmed: Reminder[] };

export type Move = { type: "next" } | { type: "back" } | { type: "confirm"; reminders: Reminder[] };

export const START: Story = { step: "clue" };

export function move(story: Story, action: Move): Story {
  if (action.type === "confirm") {
    return story.step === "decide" ? { step: "told", confirmed: action.reminders } : story;
  }
  const forward = action.type === "next";
  switch (story.step) {
    case "clue":
      return forward ? { step: "paper" } : story;
    case "paper":
      return { step: forward ? "decide" : "clue" };
    case "decide":
      return forward ? story : { step: "paper" }; // only confirming goes on
    case "told":
      return forward ? { ...story, step: "call" } : { step: "decide" };
    case "call":
      return { ...story, step: forward ? "yours" : "told" };
    case "yours":
      return forward ? story : { ...story, step: "call" };
  }
}

/** Whether the next call, at the recording's time, would ask about what the recording asks about. */
export function matchesRecording(confirmed: Reminder[], calledAt: Date): boolean {
  const { medicines } = nextCall({ takes_medications: true, reminders: confirmed }, calledAt, DEFAULT_TIME_ZONE);
  const plain = (entries: string[]) => entries.map((entry) => entry.toLowerCase()).toSorted().join();
  return plain(medicines) === plain(trace.asked_about);
}
