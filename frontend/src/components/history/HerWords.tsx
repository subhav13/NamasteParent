import type { Quote } from "@/lib/herWords";
import { htmlLang } from "@/lib/translation";

interface Props {
  quote: Quote;
  name: string;
  /** The language spoken on their calls. */
  language: string;
  /** Says which worry was not found, where the place it stands does not. */
  named?: boolean;
}

/** What the parent said, under a worry the note has; or that no line of theirs says it. */
export function HerWords({ quote, name, language, named = false }: Props) {
  if (quote.said === null) {
    return (
      <p className="break-words text-xs font-medium text-slate-600">
        We could not find {named ? `“${quote.worry}”` : "this"} in {name}&apos;s own words.
        {quote.byHand && " Checked by hand for the demo."}
      </p>
    );
  }
  return (
    <figure className="space-y-0.5 border-l-4 border-brand-amber pl-3">
      <figcaption className="text-xs font-bold text-slate-600">In {name}&apos;s words</figcaption>
      <blockquote lang={htmlLang(language)} className="break-words text-sm font-semibold text-slate-900">
        “{quote.said}”
      </blockquote>
      {quote.english && <p className="break-words text-xs text-slate-600">Our English, not checked: {quote.english}</p>}
      {quote.byHand && <p className="text-xs text-slate-500">Line picked by hand for the demo.</p>}
    </figure>
  );
}
