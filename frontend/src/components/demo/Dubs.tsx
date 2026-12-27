"use client";

import { Play } from "lucide-react";
import { useRef, useState } from "react";
import type { Offer } from "@/lib/demo/dubs";
import { styles } from "../ui/styles";
import { Provenance } from "./Provenance";

/** The moment again, in another language. Shown only after the original has been heard. */
export function Dubs({ offers }: { offers: Offer[] }) {
  const players = useRef<Record<string, HTMLAudioElement | null>>({});
  const [chosen, setChosen] = useState<string>();
  const [at, setAt] = useState(0);
  const [failed, setFailed] = useState(false);
  const dub = offers.find(({ code }) => code === chosen);

  function hear(code: string) {
    const player = players.current[code]!;
    setChosen(code);
    setAt(0);
    setFailed(false);
    player.currentTime = 0;
    // Called inside the click itself: a phone only lets sound start that way.
    player.play().catch((cause: Error) => {
      if (cause.name !== "AbortError") setFailed(true);
    });
  }

  if (offers.length === 0) return null;
  return (
    <div role="group" aria-label="Hear it in another language" className="space-y-2">
      <div className="flex flex-wrap items-center justify-center gap-2">
        <span aria-hidden="true" className="text-sm font-bold text-slate-700">
          Hear it in
        </span>
        {offers.map(({ code, language, file }) => (
          <span key={code}>
            <button type="button" className={`${styles.secondary} aria-pressed:border-brand-navy aria-pressed:bg-slate-100`} aria-label={`Hear it in ${language}`} aria-pressed={chosen === code} onClick={() => hear(code)}>
              <Play size={16} aria-hidden="true" /> {language}
            </button>
            <audio
              ref={(player) => {
                players.current[code] = player;
              }}
              preload="none"
              src={`/demo/${file}`}
              aria-label={`The moment in ${language}`}
              onTimeUpdate={(event) => setAt(event.currentTarget.currentTime)}
              onError={() => setFailed(true)}
            />
          </span>
        ))}
      </div>
      {dub && (
        <ol lang={dub.code} aria-label={`Subtitles in ${dub.language}`} className="space-y-1 text-sm">
          {dub.lines.map((line) => {
            const now = at >= line.start && at < line.end;
            return (
              <li key={`${line.start} ${line.text}`} aria-current={now || undefined} className={now ? "font-bold text-slate-900" : "text-slate-600"}>
                <span lang="en" className="text-xs font-bold text-slate-500">
                  {line.asha ? "Asha" : "Basanti"}:
                </span>{" "}
                {line.text}
              </li>
            );
          })}
        </ol>
      )}
      {failed && <p role="status" className="text-sm font-semibold text-red-700">This dub could not be played.</p>}
      <p className="text-sm font-semibold text-slate-800">Dubbed by Content Studio in ready-made voices. Not Basanti&apos;s voice.</p>
      <Provenance by="Content Studio" on={(dub ?? offers[0]).on} />
    </div>
  );
}
