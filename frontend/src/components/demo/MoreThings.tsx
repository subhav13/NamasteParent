"use client";

import type { ComponentType } from "react";
import { Disclosure } from "../ui/Disclosure";
import { styles } from "../ui/styles";
import { AskForMeExample, exhibit as askForMe } from "./AskForMeExample";
import { DubExample } from "./DubExample";
import { RehearsalExample } from "./RehearsalExample";
import { TwoReadersExample } from "./TwoReadersExample";

/** Each is read, and heard, in twenty seconds or less. `lib/things.test.ts` counts it. */
export const THINGS: { title: string; sound: number; Exhibit: ComponentType }[] = [
  { title: "Ask her for me", sound: askForMe.sound_seconds, Exhibit: AskForMeExample },
  { title: "Two readers check a prescription", sound: 0, Exhibit: TwoReadersExample },
  { title: "Hear her in your language", sound: 0, Exhibit: DubExample },
  { title: "Twelve hard calls, rehearsed first", sound: 0, Exhibit: RehearsalExample },
];

const NUMBERS = ["One", "Two", "Three", "Four", "Five"];

/** What the story leaves out, one short thing at a time. Only the demo shows it. */
export function MoreThings() {
  const many = THINGS.length > 1;
  const heading = `${NUMBERS[THINGS.length - 1]} more thing${many ? "s" : ""}, 20 seconds${many ? " each" : ""}`;
  return (
    <section aria-labelledby="more-things" className={`${styles.card} space-y-2`}>
      <h2 id="more-things" className="font-extrabold text-brand-navy">
        {heading}
      </h2>
      {THINGS.map(({ title, Exhibit }) => (
        <Disclosure key={title} summary={title} className="rounded-xl border border-slate-200 px-3 open:pb-3">
          <Exhibit />
        </Disclosure>
      ))}
    </section>
  );
}
