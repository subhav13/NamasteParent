"use client";

import { Play } from "lucide-react";
import { useRef, useState } from "react";
import type { CaptionedRecording } from "@/lib/demo/captions";
import { htmlLang } from "@/lib/translation";
import { useHydrated } from "@/lib/useHydrated";
import { ErrorNote } from "../ui/Feedback";
import { Disclosure } from "../ui/Disclosure";
import { styles } from "../ui/styles";

/**
 * A recorded call with each turn shown as it is heard. Nothing is downloaded, sound or words,
 * until the visitor presses play.
 */
export function CaptionedCall({ callKey, label, compact = false }: { callKey: string; label: string; compact?: boolean }) {
  const audio = useRef<HTMLAudioElement>(null);
  const [recording, setRecording] = useState<CaptionedRecording | null>(null);
  const [current, setCurrent] = useState(0);
  const [started, setStarted] = useState(false);
  const [error, setError] = useState("");
  const ready = useHydrated();

  function play(from?: number) {
    const player = audio.current!;
    if (from !== undefined) player.currentTime = from;
    // Called inside the click itself: a phone only lets sound start that way.
    player.play().catch((cause: Error) => {
      if (cause.name !== "AbortError") setError("Your browser could not play the sound. The words are below.");
    });
  }

  function start() {
    setStarted(true);
    play();
    import("@/lib/demo/captions").then(
      ({ captionedRecording }) => setRecording(captionedRecording(callKey)),
      () => setError("The captions could not be loaded."),
    );
  }

  const lines = recording?.lines ?? [];
  const lang = recording ? htmlLang(recording.language) : undefined;
  const speaker = (asha: boolean) => (asha ? "Asha (AI)" : recording?.name);
  const heard = async (seconds: number) => {
    const { lineAt } = await import("@/lib/demo/captions");
    setCurrent(Math.max(0, lineAt(lines, seconds)));
  };
  const line = lines[current];

  return (
    // Compact, it is a button in a row of others until it is pressed.
    <div className={compact && !started ? "contents" : "w-full space-y-3"}>
      {!started && (
        <button type="button" className={compact ? styles.beside : `${styles.primary} w-full`} disabled={!ready} onClick={start}>
          <Play size={18} aria-hidden="true" /> {label}
        </button>
      )}
      <audio
        ref={audio}
        controls
        preload="none"
        src={`/demo/${callKey}.m4a`}
        aria-label={label}
        className={started ? "min-h-11 w-full min-w-0" : "hidden"}
        onTimeUpdate={(event) => void heard(event.currentTarget.currentTime)}
        onError={() => setError("The recording could not be loaded.")}
      />
      {error && <ErrorNote message={error} />}
      {line && (
        <>
          <figure className={`min-h-36 rounded-2xl border-2 p-4 ${line.asha ? "border-slate-200 bg-white" : "border-brand-navy bg-brand-cream"}`}>
            <figcaption className="text-xs font-extrabold uppercase tracking-wide text-brand-amber">{speaker(line.asha)}</figcaption>
            <p lang={lang} className="mt-1 break-words text-lg font-semibold text-slate-900">{line.said}</p>
            <p className="mt-1 break-words text-sm text-slate-700">{line.english}</p>
          </figure>
          <Disclosure summary={`All ${lines.length} turns. Pick one to hear it.`} className="rounded-2xl border border-slate-200" summaryClassName="px-3">
            <ol className="space-y-1 p-2">
              {lines.map((turn, index) => (
                <li key={turn.start}>
                  <button
                    type="button"
                    aria-current={index === current ? "true" : undefined}
                    className="w-full rounded-xl p-2 text-left hover:bg-slate-100 aria-[current]:bg-brand-cream"
                    onClick={() => play(turn.start)}
                  >
                    <span className="block text-xs font-bold text-slate-500">{speaker(turn.asha)}</span>
                    <span lang={lang} className="block break-words text-sm font-semibold text-slate-900">{turn.said}</span>
                    <span className="block break-words text-xs text-slate-600">{turn.english}</span>
                  </button>
                </li>
              ))}
            </ol>
          </Disclosure>
          <p className="text-xs text-slate-500">
            {recording!.name} is invented: a computer voice spoke that side. The English under each turn is our own, not Sarvam&apos;s, and no fluent speaker has checked it.
          </p>
        </>
      )}
    </div>
  );
}
