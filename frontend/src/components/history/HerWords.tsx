"use client";

import { useDemo } from "@/lib/demo/useDemo";
import type { Quote } from "@/lib/herWords";
import { latinOf } from "@/lib/latin";
import { htmlLang } from "@/lib/translation";
import { Spoken } from "../speech/Spoken";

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
  const { said } = quote;
  return (
    <div className="space-y-1 border-l-4 border-brand-amber pl-3">
      {quote.asked && (
        <p className="break-words text-xs text-slate-600">
          Asha, our caller, asked: <span lang={htmlLang(language)}>{quote.asked}</span>
        </p>
      )}
      <figure className="space-y-0.5">
        <figcaption className="text-xs font-bold text-slate-600">
          In {name}&apos;s words{day && `, ${day}`}
        </figcaption>
        {/* Theirs: it can be read, and never played. The letters are fetched only when asked for. */}
        <Spoken
          whose="theirs"
          text={said}
          language={language}
          latin={quote.latin}
          fetchLatin={inDemo ? undefined : () => latinOf(said, language)}
          className="text-sm font-semibold text-slate-900"
        />
        {quote.english && <p className="break-words text-xs text-slate-600">Our English, not checked: {quote.english}</p>}
        {quote.byHand && <p className="text-xs text-slate-500">Line picked by hand for the demo.</p>}
      </figure>
    </div>
  );
}
