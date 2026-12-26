import raw from "@/lib/demo/dictate.json";
import { Provenance } from "./Provenance";

/** As `scripts/check_dictate_live.py --save-demo` writes it: by hand until then. */
export const exhibit: {
  by: string;
  on: string | null;
  person: string;
  /** The note as sound, once the script has made it, and how long it lasts. */
  sound: string | null;
  sound_seconds: number;
  note: { said: string; changed: { heard: string; wrote: string }[]; questions: string[] };
  refused: { said: string; reason: string };
  /** What goes to the next call: two at most. */
  kept: string[];
} = raw;

/** A voice note and what comes of it, and one that is refused. Twenty seconds of it at most. */
export function AskForMeExample() {
  const { note, refused, kept, by, on, sound } = exhibit;
  return (
    <div className="space-y-3 text-sm text-slate-700">
      <figure className="space-y-1">
        <figcaption className="text-xs font-bold text-slate-500">Ravi says</figcaption>
        {/* With sound, these words are its caption, read while it plays. */}
        <blockquote data-caption={sound ? "" : undefined}>“{note.said}”</blockquote>
        {sound && <audio controls preload="none" src={`/demo/${sound}`} className="min-h-11 w-full" aria-label="The voice note" />}
      </figure>
      <div>
        <p className="text-xs font-bold text-slate-500">Dictate writes</p>
        <ul className="list-disc pl-5 font-semibold text-slate-900">
          {note.questions.map((question) => (
            <li key={question}>{question}</li>
          ))}
        </ul>
        {note.changed.map(({ heard, wrote }) => (
          <p key={`${heard} ${wrote}`} className="text-xs">
            Name changed: {heard} to {wrote}.
          </p>
        ))}
      </div>
      <figure className="rounded-xl border border-red-300 bg-red-50 p-3">
        <blockquote>“{refused.said}”</blockquote>
        <figcaption className="font-semibold text-red-800">{refused.reason}</figcaption>
      </figure>
      <p>
        On her next call: <strong>{kept.join(" ")}</strong>
      </p>
      <Provenance by={by} on={on ?? undefined} />
    </div>
  );
}
