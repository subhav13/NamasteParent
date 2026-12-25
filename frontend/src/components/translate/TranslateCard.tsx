"use client";

import { Languages } from "lucide-react";
import { useState, type FormEvent } from "react";
import { api } from "@/lib/api";
import { DEMO_PHRASES } from "@/lib/demo/phrases";
import { useDemo } from "@/lib/demo/useDemo";
import { READING_LANGUAGES, languageLabel } from "@/lib/languages";
import { canTranslate, htmlLang } from "@/lib/translation";
import { useAttempt } from "@/lib/useAttempt";
import { ErrorNote } from "../ui/Feedback";
import { Field } from "../ui/Field";
import { styles } from "../ui/styles";

interface Props {
  readingLanguage: string;
  /** The language of the person on screen. */
  theirLanguage: string;
}

/** What you want to ask, in their language, for your own call. */
export function TranslateCard({ readingLanguage, theirLanguage }: Props) {
  const inDemo = useDemo();
  const [text, setText] = useState("");
  // Until a choice is made, both follow your reading language and the person on screen.
  const [chosenFrom, setFrom] = useState<string | null>(null);
  const [chosenTo, setTo] = useState<string | null>(null);
  const from = chosenFrom ?? readingLanguage;
  const to = chosenTo ?? theirLanguage;
  const { state, run, reset } = useAttempt<{ text: string; language: string }>();

  function translate() {
    void run(async () => {
      const { translated_text } = await api.translate(text.trim(), from, to);
      return { text: translated_text, language: to };
    });
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    if (canTranslate(text, from, to)) translate();
  }

  const choose = (label: string, value: string, set: (code: string) => void) => (
    <Field label={label}>
      {(control) => (
        <select
          {...control}
          className={styles.input}
          value={value}
          onChange={(event) => {
            set(event.target.value);
            reset();
          }}
        >
          {READING_LANGUAGES.map((language) => (
            <option key={language.code} value={language.code}>
              {languageLabel(language)}
            </option>
          ))}
        </select>
      )}
    </Field>
  );

  return (
    <form onSubmit={submit} aria-labelledby="say-it" className={`${styles.card} space-y-3`}>
      <h2 id="say-it" className="flex items-center gap-2 text-lg font-extrabold text-brand-navy">
        <Languages size={20} aria-hidden="true" /> Say it in their language
      </h2>
      <p className="text-sm text-slate-600">Type what you want to ask them on your own call. Nothing typed here is saved.</p>
      <div className="grid gap-3 sm:grid-cols-2">
        {choose("From", from, setFrom)}
        {choose("To", to, setTo)}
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
      {inDemo && (
        <div role="group" aria-label="Ready sentences" className="flex flex-col items-start gap-2">
          <p className="text-sm font-semibold text-slate-700">In the demo, pick one of these:</p>
          {DEMO_PHRASES.map((phrase) => (
            <button
              key={phrase}
              type="button"
              className={`${styles.secondary} py-2 text-left`}
              onClick={() => {
                setText(phrase);
                setFrom("en-IN");
                reset();
              }}
            >
              {phrase}
            </button>
          ))}
        </div>
      )}
      <button type="submit" className={styles.primary} disabled={state.status === "loading" || !canTranslate(text, from, to)}>
        {state.status === "loading" ? "Translating…" : "Translate"}
      </button>
      {state.status === "failed" && <ErrorNote message={state.message} onRetry={state.canRetry ? translate : undefined} />}
      <div aria-live="polite">
        {state.status === "done" && (
          <div className="rounded-2xl bg-slate-50 p-3">
            <p lang={htmlLang(state.result.language)} className="whitespace-pre-wrap break-words text-lg font-semibold text-slate-900">
              {state.result.text}
            </p>
            <p className="mt-1 text-xs font-medium text-slate-500">Machine translated. Check names and medicines before you rely on it.</p>
          </div>
        )}
      </div>
    </form>
  );
}
