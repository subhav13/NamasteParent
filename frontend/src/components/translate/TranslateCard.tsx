"use client";

import { Languages } from "lucide-react";
import { useState, type FormEvent } from "react";
import { api } from "@/lib/api";
import { useDemo } from "@/lib/demo/useDemo";
import { CALL_LANGUAGES, READING_LANGUAGES, languageLabel, type Language } from "@/lib/languages";
import { latinOf } from "@/lib/latin";
import { SENTENCE_IDS, english, ready, type SentenceId } from "@/lib/sentences";
import { canTranslate } from "@/lib/translation";
import { useAttempt } from "@/lib/useAttempt";
import { Spoken } from "../speech/Spoken";
import { ErrorNote } from "../ui/Feedback";
import { Field } from "../ui/Field";
import { styles } from "../ui/styles";

interface Props {
  readingLanguage: string;
  /** The language of the person on screen. */
  theirLanguage: string;
}

/** As long a sentence as Bulbul is asked to say: MAX_CHARS in the server's speech service. */
const SPEAKABLE = 300;
const RESULT = "text-lg font-semibold text-slate-900";
const CHECK_IT = <p className="mt-1 text-xs font-medium text-slate-500">Machine translated. Check names and medicines before you rely on it.</p>;

/** What you want to ask, in their language, for your own call. */
export function TranslateCard(props: Props) {
  return useDemo() ? <ReadySentences {...props} /> : <AnySentence {...props} />;
}

function Heading() {
  return (
    <h2 id="say-it" className="flex items-center gap-2 text-lg font-extrabold text-brand-navy">
      <Languages size={20} aria-hidden="true" /> Say it in their language
    </h2>
  );
}

function Choice(props: { label: string; value: string; languages: Language[]; onChoose: (code: string) => void }) {
  return (
    <Field label={props.label}>
      {(control) => (
        <select {...control} className={styles.input} value={props.value} onChange={(event) => props.onChoose(event.target.value)}>
          {props.languages.map((language) => (
            <option key={language.code} value={language.code}>
              {languageLabel(language)}
            </option>
          ))}
        </select>
      )}
    </Field>
  );
}

/** The demo has no server, so it offers the sentences it already holds in the language chosen. */
function ReadySentences({ theirLanguage }: Props) {
  const [chosen, setChosen] = useState<string | null>(null);
  const [picked, setPicked] = useState<SentenceId | null>(null);
  const to = chosen ?? theirLanguage;
  const entry = picked && ready(picked, to);

  return (
    <section aria-labelledby="say-it" className={`${styles.card} space-y-3`}>
      <Heading />
      <p className="text-sm text-slate-600">Pick what you want to ask on your own call. Your own copy translates anything you type.</p>
      <Choice label="To" value={to} languages={CALL_LANGUAGES} onChoose={setChosen} />
      <div role="group" aria-label="Ready sentences" className="flex flex-col items-start gap-2">
        {SENTENCE_IDS.filter((id) => ready(id, to)).map((id) => (
          <button key={id} type="button" aria-pressed={picked === id} className={`${styles.secondary} py-2 text-left`} onClick={() => setPicked(id)}>
            {english(id)}
          </button>
        ))}
      </div>
      <div aria-live="polite">
        {entry && (
          <div className="rounded-2xl bg-slate-50 p-3">
            <Spoken
              whose="yours"
              text={entry.text}
              language={to}
              latin={entry.latin}
              voice={entry.sound ? { kind: "clip", src: `/demo/${entry.sound}` } : undefined}
              className={RESULT}
            />
            {entry.source !== "checked" && CHECK_IT}
          </div>
        )}
      </div>
    </section>
  );
}

function AnySentence({ readingLanguage, theirLanguage }: Props) {
  const [text, setText] = useState("");
  // Until a choice is made, both follow your reading language and the person on screen.
  const [chosenFrom, setFrom] = useState<string | null>(null);
  const [chosenTo, setTo] = useState<string | null>(null);
  const from = chosenFrom ?? readingLanguage;
  const to = chosenTo ?? theirLanguage;
  const { state, run, reset } = useAttempt<{ text: string; language: string; latin: string | null }>();

  function translate() {
    void run(async () => {
      const { translated_text } = await api.translate(text.trim(), from, to);
      return { text: translated_text, language: to, latin: to === "en-IN" ? null : await latinOf(translated_text, to) };
    });
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    if (canTranslate(text, from, to)) translate();
  }

  const choose = (set: (code: string) => void) => (code: string) => {
    set(code);
    reset();
  };

  return (
    <form onSubmit={submit} aria-labelledby="say-it" className={`${styles.card} space-y-3`}>
      <Heading />
      <p className="text-sm text-slate-600">Type what you want to ask them on your own call. Nothing typed here is saved.</p>
      <div className="grid gap-3 sm:grid-cols-2">
        <Choice label="From" value={from} languages={READING_LANGUAGES} onChoose={choose(setFrom)} />
        <Choice label="To" value={to} languages={READING_LANGUAGES} onChoose={choose(setTo)} />
      </div>
      <Field label="What do you want to say?" hint={from === to ? "Pick two different languages." : undefined}>
        {(control) => (
          <textarea
            {...control}
            rows={3}
            maxLength={1000}
            className={styles.input}
            value={text}
            onChange={(event) => {
              setText(event.target.value);
              reset();
            }}
          />
        )}
      </Field>
      <button type="submit" className={styles.primary} disabled={state.status === "loading" || !canTranslate(text, from, to)}>
        {state.status === "loading" ? "Translating…" : "Translate"}
      </button>
      {state.status === "failed" && <ErrorNote message={state.message} onRetry={state.canRetry ? translate : undefined} />}
      <div aria-live="polite">
        {state.status === "done" && (
          <div className="rounded-2xl bg-slate-50 p-3">
            <Spoken
              whose="yours"
              text={state.result.text}
              language={state.result.language}
              latin={state.result.latin}
              // Bulbul speaks the languages we ring in, and a sentence of this length.
              voice={
                CALL_LANGUAGES.some(({ code }) => code === state.result.language) && state.result.text.length <= SPEAKABLE
                  ? { kind: "bulbul" }
                  : undefined
              }
              className={`whitespace-pre-wrap ${RESULT}`}
            />
            {CHECK_IT}
          </div>
        )}
      </div>
    </form>
  );
}
