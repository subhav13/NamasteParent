"use client";

import { Pause, Play } from "lucide-react";
import Link from "next/link";
import { useRef, useState, type ComponentType } from "react";
import { offers } from "@/lib/demo/dubs";
import moment from "@/lib/demo/moment.json";
import { useDubs } from "@/lib/demo/useDubs";
import { useHydrated } from "@/lib/useHydrated";
import { ErrorNote } from "../ui/Feedback";
import { styles } from "../ui/styles";
import { Dubs } from "./Dubs";

const SECONDS = Math.round(moment.to - moment.from);
const NEXT = "How did she know?";

interface Props {
  intro: string;
  /** On to the paper: a page to go to, or the story's own next step. */
  onward: string | (() => void);
}

/**
 * The first step: 22 seconds of a recorded call, with who is at work shown while it plays. Nothing
 * is downloaded, sound or words, until the visitor presses play.
 */
export function Moment({ intro, onward }: Props) {
  const audio = useRef<HTMLAudioElement>(null);
  const [Inside, setInside] = useState<ComponentType<{ at: number; follow: boolean; below: number }> | null>(null);
  /** Where in the recording of the whole call the visitor has got to. */
  const [at, setAt] = useState<number | null>(null);
  const [playing, setPlaying] = useState(false);
  const [error, setError] = useState("");
  const [heard, setHeard] = useState(false);
  const ready = useHydrated();
  // The original is always first: the other languages are not even asked for until it has been heard to
  // its end. This line is the only gate.
  const choices = offers(useDubs(heard), moment.sha256);

  const started = at !== null;
  const over = started && at >= moment.to;

  /** Nothing waits for sound that will not come. */
  function without(message: string) {
    setError(message);
    setAt(moment.to);
  }

  function press() {
    const player = audio.current!;
    if (playing) return player.pause();
    if (!started || over) {
      player.currentTime = 0;
      setAt(moment.from);
    }
    setError("");
    // Called inside the click itself: a phone only lets sound start that way.
    player.play().catch((cause: Error) => {
      if (cause.name !== "AbortError") without("Your browser could not play the sound. The words are below.");
    });
    import("./InsideTheCall").then(
      ({ InsideTheCall }) => setInside(() => InsideTheCall),
      () => setError("The words could not be loaded."),
    );
  }

  const label = !started ? `Play the moment (${SECONDS} s)` : playing ? "Pause" : over ? "Play it again" : "Play on";
  const Icon = playing ? Pause : Play;
  // Play is the one thing to press until it has been; then the way on is.
  const look = started ? styles.primary : styles.secondary;

  return (
    <section aria-label="The moment" className="space-y-3">
      <p className="text-base text-slate-700">{intro}</p>
      <button type="button" className={`${started ? styles.secondary : styles.primary} w-full`} disabled={!ready} onClick={press}>
        <Icon size={18} aria-hidden="true" /> {label}
      </button>
      <audio
        ref={audio}
        preload="none"
        src={`/demo/${moment.call}-moment.m4a`}
        aria-label="The moment"
        onPlay={() => setPlaying(true)}
        onPause={() => setPlaying(false)}
        onTimeUpdate={(event) => setAt(moment.from + event.currentTarget.currentTime)}
        onEnded={() => {
          setPlaying(false);
          setAt(moment.to);
          setHeard(true);
        }}
        onError={() => without("The recording could not be loaded. The words are below.")}
      />
      {error && <ErrorNote message={error} />}
      {started && Inside && <Inside at={at} follow={!error} below={choices.length} />}
      {/* Where the eye is when the sound ends: under the note, above the way on. */}
      <div data-onward="" className="space-y-3">
        <Dubs offers={choices} />
        <div className="flex justify-center">
          {typeof onward === "string" ? (
            <Link href={onward} className={look}>
              {NEXT}
            </Link>
          ) : (
            <button type="button" className={look} disabled={!ready} onClick={onward}>
              {NEXT}
            </button>
          )}
        </div>
      </div>
    </section>
  );
}
