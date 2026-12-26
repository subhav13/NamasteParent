/**
 * The demo's story, one step at a time. The call comes first: it is what was recorded. The steps
 * after the paper hold what the visitor confirmed, so neither is reached without confirming.
 */

import type { Reminder } from "../types";

export const STEPS = {
  moment: "The moment",
  paper: "How did she know?",
  note: "What reached Ananya",
  yours: "Your turn",
} as const;

export type StepName = keyof typeof STEPS;
export const STEP_ORDER = Object.keys(STEPS) as StepName[];

export type Story =
  | { step: "moment" }
  | { step: "paper" }
  | { step: "note" | "yours"; confirmed: Reminder[] };

export type Move =
  | { type: "next" | "back" }
  /** The first step was heard on the landing page. */
  | { type: "start" }
  | { type: "confirm"; reminders: Reminder[] };

export const START: Story = { step: "moment" };

export function move(story: Story, action: Move): Story {
  if (action.type === "start") return story.step === "moment" ? { step: "paper" } : story;
  if (action.type === "confirm") {
    // From the form, or later to take up the recording's medicines again.
    if (story.step === "moment") return story;
    return { step: story.step === "paper" ? "note" : story.step, confirmed: action.reminders };
  }
  const forward = action.type === "next";
  switch (story.step) {
    case "moment":
      return forward ? { step: "paper" } : story;
    case "paper":
      return forward ? story : { step: "moment" }; // only confirming goes on
    case "note":
      return forward ? { ...story, step: "yours" } : { step: "paper" };
    case "yours":
      return forward ? story : { ...story, step: "note" };
  }
}
