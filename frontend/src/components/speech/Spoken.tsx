"use client";

import { Volume2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import { htmlLang } from "@/lib/translation";
import { ErrorNote } from "../ui/Feedback";
import { styles } from "../ui/styles";

/** How a sentence of yours can be heard: Bulbul on request, or a stretch of a recording. */
export type Voice = { kind: "bulbul" } | { kind: "clip"; src: string; from?: number; to?: number };

interface Words {
  text: string;
  /** The language it is written in. */
  language: string;
  /** The same words in English letters, where they are already known. */
  latin?: string | null;
  /** Asks for them. Null where that fails, and the line is left out. */
  fetchLatin?: () => Promise<string | null>;
  className?: string;
}

/**
 * Yours can be played. What a parent said is never given an AI voice: the type has nowhere to put
 * one, so a quote with a play button does not build.
 */
export type SpokenProps = Words & ({ whose: "yours"; voice?: Voice } | { whose: "theirs"; voice?: never });

/** Every sentence in a parent's language: the script, the English letters, and a way to hear it. */
export function Spoken(props: SpokenProps) {
  // Nothing fetched for one sentence is ever shown under another.
  return <Sentence key={`${props.language} ${props.text}`} {...props} />;
}

function Sentence({ text, language, latin, fetchLatin, whose, voice, className = "" }: SpokenProps) {
  // Undefined until asked for.
  const [fetched, setFetched] = useState<string | null>();
  const [asking, setAsking] = useState(false);
  const [sound, setSound] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const player = useRef<HTMLAudioElement>(null);

  useEffect(() => {
    if (!sound) return;
    return () => URL.revokeObjectURL(sound);
  }, [sound]);

  const lang = htmlLang(language);
  const letters = latin || fetched;
  const clip = voice?.kind === "clip" ? voice : null;

  async function showLetters() {
    setAsking(true);
    setFetched(await fetchLatin!());
  }

  /** The whole file, so that a browser can start in the middle of it on any host. */
  async function recording(src: string): Promise<Blob> {
    const answer = await fetch(src);
    if (!answer.ok) throw new Error("The recording could not be loaded.");
    return answer.blob();
  }

  async function hear() {
    // A sentence already fetched from a recording is played again from its beginning.
    if (clip && player.current) {
      player.current.currentTime = clip.from ?? 0;
      void player.current.play();
      return;
    }
    setLoading(true);
    setError("");
    try {
      setSound(URL.createObjectURL(clip ? await recording(clip.src) : await api.speak(text, language)));
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "It could not be said just now.");
    } finally {
      setLoading(false);
    }
  }

  const askLetters = !letters && fetchLatin && fetched === undefined;
  // A stretch of a recording has its button only: the player's own bar shows the whole call.
  const offer = voice && (clip || !sound);
  return (
    <div className="space-y-1">
      {whose === "theirs" ? (
        <blockquote lang={lang} className={`break-words ${className}`}>
          “{text}”
        </blockquote>
      ) : (
        <p lang={lang} className={`break-words ${className}`}>
          {text}
        </p>
      )}
      {letters && (
        <p lang={`${lang.split("-")[0]}-Latn`} className="break-words text-sm text-slate-700">
          {letters}
        </p>
      )}
      {(askLetters || offer) && (
        <div className="flex flex-wrap gap-2">
          {offer && (
            <button type="button" className={styles.secondary} disabled={loading} onClick={() => void hear()}>
              <Volume2 size={16} aria-hidden="true" /> {loading ? "Loading…" : "Hear it"}
            </button>
          )}
          {askLetters && (
            <button type="button" className={styles.quiet} disabled={asking} onClick={() => void showLetters()}>
              Show in English letters
            </button>
          )}
        </div>
      )}
      {sound && (
        <audio
          ref={player}
          controls={!clip}
          autoPlay
          src={sound}
          className="min-h-11 w-full min-w-0"
          aria-label="Hear it"
          onLoadedMetadata={({ currentTarget: audio }) => {
            if (clip?.from !== undefined) audio.currentTime = clip.from;
          }}
          onTimeUpdate={({ currentTarget: audio }) => {
            // Stops where the sentence ends.
            if (clip?.to !== undefined && audio.currentTime >= clip.to) audio.pause();
          }}
        />
      )}
      {error && <ErrorNote message={error} />}
    </div>
  );
}
