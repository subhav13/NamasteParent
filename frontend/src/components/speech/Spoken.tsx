"use client";

import { Volume2 } from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { api } from "@/lib/api";
import { latinOf, lettersFor, needsLetters } from "@/lib/latin";
import { isMachine, type Source } from "@/lib/sentences";
import { htmlLang } from "@/lib/translation";
import { useAttempt } from "@/lib/useAttempt";
import { ErrorNote } from "../ui/Feedback";
import { styles } from "../ui/styles";

/** How a sentence of yours can be heard: Bulbul on request, or a stretch of a recording. */
export type Voice = { kind: "bulbul" } | { kind: "clip"; src: string; from?: number; to?: number };

interface Words {
  text: string;
  /** The language it is written in. */
  language: string;
  /** The same words in English letters: known already, or on their way. */
  latin?: string | Promise<string | null> | null;
  /** Writes them when someone taps for them. A refusal is told, and can be tried again. */
  fetchLatin?: typeof latinOf;
  className?: string;
}

/**
 * Yours can be played, and says who put it into their language. What a parent said, and what Asha
 * asked them, is never given an AI voice: the type has nowhere to put one, so a quote with a play
 * button does not build.
 */
export type SpokenProps = Words &
  (
    | { whose: "yours"; source: Source; voice?: Voice }
    | { whose: "theirs" | "ashas"; source?: never; voice?: never }
  );

/** Every sentence in a parent's language: the script, the English letters, and a way to hear it. */
export function Spoken(props: SpokenProps) {
  const { text, language, latin, fetchLatin } = props;
  // Nothing fetched for one sentence is ever shown under another.
  return (
    <TappedLetters
      key={`${language} ${text}`}
      texts={[text]}
      ask={latin || !fetchLatin ? undefined : (words) => fetchLatin(words, language)}
    >
      {([tapped]) => <Sentence {...props} tapped={tapped} />}
    </TappedLetters>
  );
}

interface TappedProps {
  /** Sentences in one language that one tap writes together. */
  texts: string[];
  /** Absent where nothing may be asked. */
  ask?: (text: string) => Promise<string>;
  children: (letters: (string | undefined)[]) => ReactNode;
}

/** The one way to ask for English letters with a tap. */
export function TappedLetters(props: TappedProps) {
  return <Tapped key={props.texts.join("\n")} {...props} />;
}

function Tapped({ texts, ask, children }: TappedProps) {
  const { state, run } = useAttempt<(string | undefined)[]>();
  const offer = ask && state.status !== "done" && texts.some(needsLetters);

  return (
    <div className="space-y-1">
      {children(state.status === "done" ? state.result : [])}
      {offer && (
        <button
          type="button"
          className={styles.quiet}
          disabled={state.status === "loading"}
          onClick={() => void run(() => lettersFor(texts, ask))}
        >
          Show in English letters
        </button>
      )}
      {state.status === "failed" && <ErrorNote message={state.message} />}
    </div>
  );
}

function Sentence({ text, language, latin, whose, source, voice, className = "", tapped }: SpokenProps & { tapped?: string }) {
  const [arrived, setArrived] = useState<{ from: Promise<string | null>; letters: string | null }>();
  const [sound, setSound] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const player = useRef<HTMLAudioElement>(null);

  useEffect(() => {
    if (!sound) return;
    return () => URL.revokeObjectURL(sound);
  }, [sound]);

  // Letters asked for elsewhere arrive when they arrive: the sentence is already on the screen.
  useEffect(() => {
    if (!latin || typeof latin === "string") return;
    let wanted = true;
    void latin.then((letters) => {
      if (wanted) setArrived({ from: latin, letters });
    });
    return () => {
      wanted = false;
    };
  }, [latin]);

  const lang = htmlLang(language);
  const known = typeof latin === "string" ? latin : arrived && arrived.from === latin ? arrived.letters : null;
  const letters = known || tapped;
  const clip = voice?.kind === "clip" ? voice : null;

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
      // Another player may start before this one does, which pauses it. That is not a fault.
      player.current.play().catch(() => {});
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
      {source && isMachine(source) && (
        <p className="text-xs font-medium text-slate-500">Machine translated. Check names and medicines before you rely on it.</p>
      )}
      {offer && (
        <div className="flex flex-wrap gap-2">
          <button type="button" className={styles.secondary} disabled={loading} onClick={() => void hear()}>
            <Volume2 size={16} aria-hidden="true" /> {loading ? "Loading…" : "Hear it"}
          </button>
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
