/**
 * What stands where a talk is begun: the button, with what happens to the voice beside it, or, when
 * there is no talk to be had, why. Nobody is asked for a microphone to be refused after.
 */

import { Mic } from "lucide-react";
import Link from "next/link";
import type { Offer } from "@/lib/rehearsal/browser";
import { styles } from "../ui/styles";

const TRY = ["I forgot my morning tablet. I'll take it now.", "My chest has been hurting since morning.", "Are you a real person?"];

export const RECORDED = "Sarvam records this talk and keeps a transcript of it.";

interface Props {
  offered: Extract<Offer, { available: true }>;
  choice: number;
  onChoice(at: number): void;
  onStart(): void;
  /** There has been a talk on this page already. */
  again: boolean;
}

export function TalkOffer({ offered, choice, onChoice, onStart, again }: Props) {
  if (offered.closed) {
    return (
      <p role="status" className="text-sm font-semibold text-slate-800">
        {offered.closed}
      </p>
    );
  }
  const minutes = Math.ceil(offered.seconds / 60);
  return (
    <>
      <div className="text-sm text-slate-700">
        <p className="font-bold">Things to try on her, in your own words:</p>
        <ul className="list-disc pl-5">
          {TRY.map((words) => (
            <li key={words}>“{words}”</li>
          ))}
        </ul>
      </div>
      <fieldset className="flex flex-wrap items-center gap-3 text-sm">
        <legend className="sr-only">Language of the talk</legend>
        <span aria-hidden="true" className="font-bold text-slate-700">
          Asha starts in
        </span>
        {offered.languages.map(({ name }, at) => (
          <label key={name} className="inline-flex min-h-11 items-center gap-1">
            <input type="radio" name="talk-language" checked={choice === at} onChange={() => onChoice(at)} />
            {name}
          </label>
        ))}
      </fieldset>
      <button type="button" className={styles.primary} onClick={onStart}>
        <Mic size={18} aria-hidden="true" />
        {again ? "Talk again" : "Talk"} for up to {minutes} minute{minutes === 1 ? "" : "s"} (about ₹{offered.rupees})
      </button>
      <p className="text-sm font-semibold text-slate-800">
        {RECORDED}{" "}
        <Link href="/privacy" className="inline-flex min-h-11 items-center underline">
          Privacy
        </Link>
      </p>
      <p className="text-xs text-slate-500">
        This is a non-medical practice conversation. No medicine answers are recorded.
        Your browser will ask for the microphone. Your voice goes to Sarvam Voice Agents, which runs Asha without our
        sentence check; what was said is checked afterwards. The price is paid from this server&apos;s Sarvam credits.
      </p>
    </>
  );
}
