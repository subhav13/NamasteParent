"use client";

import { useRef, useState, type ReactNode } from "react";
import { captionedRecording, type CaptionLine } from "@/lib/demo/captions";
import { useFollow } from "@/lib/demo/follow";
import moment from "@/lib/demo/moment.json";
import trace from "@/lib/demo/trace.json";
import { Spoken } from "../speech/Spoken";
import { Disclosure } from "../ui/Disclosure";
import { styles } from "../ui/styles";
import { Pipeline } from "./Pipeline";
import { Slips } from "./Slips";

type Progress = "waiting" | "now" | "done";
const progress = (at: number, from: number, to: number): Progress => (at < from ? "waiting" : at < to ? "now" : "done");
const stops = (sentences: number) => (sentences ? `stops ${sentences} sentence${sentences === 1 ? "" : "s"}` : "passes it");
const BAR: Record<string, string> = { Bulbul: "bg-brand-navy", Saaras: "bg-brand-amber", "Sarvam 105B": "bg-emerald-600" };

/**
 * Who is at work while the moment plays. The times come from the recording (where each turn starts
 * and ends). The call is older than the sentence check, so the check's verdicts are not part of the
 * call: they are today's check run on it, through scripts/build_demo_trace.py, and said as that.
 */
export function InsideTheCall({ at, follow, below }: { at: number; follow: boolean; below: number }) {
  const [swapped, setSwapped] = useState(false);
  const { name, language, lines } = captionedRecording(moment.call);
  const [asked, answered, replied] = moment.turns.map((turn) => lines[turn]);
  const { reply, note, swap } = trace.moment;
  const stopped = (swapped ? swap : reply).filter(({ said, now }) => said !== now).length;
  const list = useRef<HTMLOListElement>(null);
  // Which stage it is now: the last is the note, once the reply has been said.
  const step = [answered.start, answered.end, replied.start, replied.end].filter((from) => at >= from).length;
  useFollow(list, step, follow, below);
  const spans = [
    { who: "Bulbul", from: asked.start, to: asked.end },
    { who: "Saaras", from: answered.start, to: answered.end },
    { who: "Sarvam 105B", from: answered.end, to: replied.start },
    { who: "Bulbul", from: replied.start, to: replied.end },
  ];
  const width = moment.to - moment.from;
  const place = (seconds: number) => `${((seconds - moment.from) / width) * 100}%`;

  return (
    <div className="space-y-3">
      <div aria-hidden="true" className="relative h-2 rounded-full bg-slate-200">
        {spans.map(({ who, from, to }) => (
          <span key={from} className={`absolute inset-y-0 rounded-full ${BAR[who]}`} style={{ left: place(from), width: `${((to - from) / width) * 100}%` }} />
        ))}
        <span className="absolute -top-1 h-4 w-0.5 bg-slate-900" style={{ left: place(Math.min(at, moment.to)) }} />
      </div>

      <ol ref={list} aria-label="Inside the call" className="space-y-2">
        <Stage who="Bulbul asks" state={progress(at, asked.start, asked.end)}>
          <Words line={asked} language={language} />
        </Stage>
        <Stage who="Saaras writes" state={progress(at, answered.start, answered.end)}>
          <Words line={answered} language={language} />
        </Stage>
        <Stage who="Sarvam 105B thinks" state={progress(at, answered.end, replied.start)}>
          <p className="text-sm font-semibold text-slate-900">
            {swapped ? "A reply from another test call, swapped in." : `A ${(replied.start - answered.end).toFixed(1)} s pause.`}
          </p>
        </Stage>
        <Stage who="Bulbul replies" state={progress(at, replied.start, replied.end)}>
          {swapped ? (
            <Swapped language={language} name={name} verdict={`Today's sentence check ${stops(stopped)}.`} />
          ) : (
            <>
              <Words line={replied} language={language} />
              <p className="text-xs font-bold text-emerald-800">Today&apos;s check, on this older call: {stops(stopped)}.</p>
            </>
          )}
          <button type="button" className={styles.secondary} aria-pressed={swapped} onClick={() => setSwapped(!swapped)}>
            {swapped ? "Back to what Asha said" : "What if it says the wrong thing?"}
          </button>
        </Stage>
        <Stage who="Into Ananya's note" state={at < replied.end ? "waiting" : "done"}>
          <p className="text-lg font-extrabold text-brand-navy">
            {note.name}, {note.when}: forgot
          </p>
          {note.by_hand && <p className="text-xs text-slate-500">Marked by hand.</p>}
        </Stage>
      </ol>
      <p className="text-xs text-slate-500">Computer voice for {name}. Our English.</p>

      <Disclosure summary="For engineers: requests, failures, code" className="rounded-2xl border border-slate-200 p-3">
        <div className="mt-2 space-y-4">
          <Pipeline />
          <Slips />
        </div>
      </Disclosure>
    </div>
  );
}

const LOOKS: Record<Progress, string> = {
  waiting: "border-dashed border-slate-300",
  now: "border-brand-navy bg-brand-cream",
  done: "border-slate-200 bg-white",
};

function Stage({ who, state, children }: { who: string; state: Progress; children: ReactNode }) {
  return (
    <li data-state={state} aria-current={state === "now" ? "step" : undefined} className={`rounded-2xl border p-3 ${LOOKS[state]}`}>
      <p className="text-xs font-extrabold uppercase tracking-wide text-brand-amber">{who}</p>
      {state !== "waiting" && <div className="mt-1 space-y-2">{children}</div>}
    </li>
  );
}

/** A turn of the call. It can be read here and heard above: no quote of anyone has a voice of its own. */
function Words({ line, language }: { line: CaptionLine; language: string }) {
  return (
    <div data-caption="">
      <Spoken whose={line.asha ? "ashas" : "theirs"} text={line.said} language={language} className="text-base font-semibold text-slate-900" />
      <p className="text-sm text-slate-600">{line.english}</p>
    </div>
  );
}

/** A real slip from another call in the same language, and what the check puts in its place. */
function Swapped({ language, name, verdict }: { language: string; name: string; verdict: string }) {
  const { swap } = trace.moment;
  return (
    <div className="space-y-2">
      <p className="text-sm font-semibold text-slate-900">Suppose it had said this, as it once did on a test call:</p>
      {swap
        .filter(({ said, now }) => said !== now)
        .map(({ said, english }) => (
          <div key={said}>
            <Spoken whose="ashas" text={said} language={language} className="text-base text-slate-500 line-through" />
            <p className="text-sm text-slate-600">{english}</p>
          </div>
        ))}
      <p className="text-sm font-extrabold text-emerald-800">{verdict} {name} would hear:</p>
      {swap.map(({ said, now, now_english }) => (
        <div key={said}>
          {now && <Spoken whose="ashas" text={now} language={language} className="text-base font-semibold text-slate-900" />}
          <p className="text-sm text-slate-600">{now_english}</p>
        </div>
      ))}
      <p className="text-xs text-slate-500">Text only: nothing is given a voice it did not have.</p>
    </div>
  );
}
