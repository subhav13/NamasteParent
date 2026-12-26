"use client";

import { useDemo } from "@/lib/demo/useDemo";
import type { Quote } from "@/lib/herWords";
import { latinOf } from "@/lib/latin";
import { Spoken, TappedLetters } from "../speech/Spoken";

interface Props {
  quote: Quote;
  name: string;
  /** The language spoken on their calls. */
  language: string;
  /** Says which worry was not found, where the place it stands does not. */
  named?: boolean;
  /** When it was said, where that is not plain from the place it stands. */
  day?: string;
}

/** What the parent said, under a worry the note has; or that no line of theirs says it. */
export function HerWords({ quote, name, language, named = false, day }: Props) {
  const inDemo = useDemo();
  if (quote.said === null) {
    return (
      <p className="break-words text-xs font-medium text-slate-600">
        We could not find {named ? `“${quote.worry}”` : "this"} in {name}&apos;s own words.
        {quote.byHand && " Checked by hand for the demo."}
      </p>
    );
  }
  const { said, asked } = quote;
  // One tap writes a short answer and the question it answers, or neither means much.
  const texts = asked ? [asked, said] : [said];
  return (
    <div className="space-y-1 border-l-4 border-brand-amber pl-3">
      {/* Theirs and Asha's: they can be read, and never played. The letters are asked for with a tap. */}
      <TappedLetters texts={texts} ask={inDemo || quote.latin ? undefined : (words) => latinOf(words, language)}>
        {(letters) => (
          <>
            {asked && (
              <div className="text-xs text-slate-600">
                <p className="font-semibold">Asha, our caller, asked:</p>
                <Spoken whose="ashas" text={asked} language={language} latin={letters[0]} />
              </div>
            )}
            <figure className="space-y-0.5">
              <figcaption className="text-xs font-bold text-slate-600">
                In {name}&apos;s words{day && `, ${day}`}
              </figcaption>
              <Spoken
                whose="theirs"
                text={said}
                language={language}
                latin={quote.latin ?? letters[texts.length - 1]}
                className="text-sm font-semibold text-slate-900"
              />
              {quote.english && <p className="break-words text-xs text-slate-600">Our English, not checked: {quote.english}</p>}
              {quote.byHand && <p className="text-xs text-slate-500">Line picked by hand for the demo.</p>}
            </figure>
          </>
        )}
      </TappedLetters>
    </div>
  );
}
