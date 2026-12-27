"use client";

import { Pause, Play } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import type { Offer } from "@/lib/demo/dubs";
import { styles } from "../ui/styles";
import { Provenance } from "./Provenance";

/** What a dub is doing: it has a button to suit. Anything not yet started is "over". */
type Sound = "playing" | "paused" | "over";

const NAMES: Record<Sound, (language: string) => string> = {
  playing: (language) => `Pause ${language}`,
  paused: (language) => `Play on in ${language}`,
  over: (language) => `Hear it in ${language}`,
};

/** The moment again, in another language. Shown only after the original has been heard. */
export function Dubs({ offers }: { offers: Offer[] }) {
  const group = useRef<HTMLDivElement>(null);
  const players = useRef<Record<string, HTMLAudioElement | null>>({});
  const [chosen, setChosen] = useState<string>();
  const [sounds, setSounds] = useState<Record<string, Sound>>({});
  const [at, setAt] = useState(0);
  const [failed, setFailed] = useState(false);
  const dub = offers.find(({ code }) => code === chosen);
  // The player's own events say what it is doing: it can be stopped by another sound, or end.
  const sound = (code: string, now: Sound) => setSounds((all) => ({ ...all, [code]: now }));

  // Its subtitles appear under the buttons: bring the whole of it into view, and no further.
  useEffect(() => {
    if (chosen) group.current?.scrollIntoView({ block: "nearest" });
  }, [chosen]);

  function press(code: string) {
    const player = players.current[code]!;
    const was = sounds[code] ?? "over";
    if (was === "playing") return player.pause();
    if (was === "over") player.currentTime = 0;
    setChosen(code);
    setAt(player.currentTime);
    setFailed(false);
    // Called inside the click itself: a phone only lets sound start that way.
    player.play().catch((cause: Error) => {
      if (cause.name !== "AbortError") setFailed(true);
    });
  }

  if (offers.length === 0) return null;
  return (
    <div ref={group} role="group" aria-label="Hear it in another language" className="space-y-2">
      <div className="flex flex-wrap items-center justify-center gap-2">
        <span aria-hidden="true" className="text-sm font-bold text-slate-700">
          Hear it in
        </span>
        {offers.map(({ code, language, file }) => {
          const now = sounds[code] ?? "over";
          const Icon = now === "playing" ? Pause : Play;
          return (
            <span key={code}>
              <button
                type="button"
                className={`${styles.secondary} ${chosen === code ? "!border-brand-navy !bg-slate-100" : ""}`}
                aria-label={NAMES[now](language)}
                onClick={() => press(code)}
              >
                <Icon size={16} aria-hidden="true" /> {language}
              </button>
              <audio
                ref={(player) => {
                  players.current[code] = player;
                }}
                preload="none"
                src={`/demo/${file}`}
                aria-label={`The moment in ${language}`}
                onPlay={() => sound(code, "playing")}
                onPause={(event) => sound(code, event.currentTarget.ended ? "over" : "paused")}
                onEnded={() => sound(code, "over")}
                onTimeUpdate={(event) => setAt(event.currentTarget.currentTime)}
                onError={() => setFailed(true)}
              />
            </span>
          );
        })}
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
