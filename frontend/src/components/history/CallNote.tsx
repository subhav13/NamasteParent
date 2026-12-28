"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { quoteFor } from "@/lib/herWords";
import { READING_LANGUAGES, languageLabel, languageName } from "@/lib/languages";
import { htmlLang, noteView } from "@/lib/translation";
import type { CallLog, NoteTranslation, Parent } from "@/lib/types";
import { useAttempt } from "@/lib/useAttempt";
import { ErrorNote } from "../ui/Feedback";
import { Disclosure } from "../ui/Disclosure";
import { Field } from "../ui/Field";
import { styles } from "../ui/styles";
import { HerWords } from "./HerWords";

interface Props {
  parent: Pick<Parent, "id" | "name" | "language">;
  log: CallLog;
  readingLanguage: string;
  /** Puts a translation made here into the list the rest of the screen reads. */
  onTranslated: (logId: string, translation: NoteTranslation) => void;
}

/** A call's summary and worries, as written or translated. */
export function CallNote({ parent, log, readingLanguage, onTranslated }: Props) {
  const { state, run } = useAttempt<NoteTranslation>();
  const [showOriginal, setShowOriginal] = useState(false);
  const [language, setLanguage] = useState(readingLanguage === "en-IN" ? "hi-IN" : readingLanguage);
  const [asked, setAsked] = useState(language);

  // What was asked for here wins over the copy saved in your reading language.
  const protectedNote = log.summary?.endsWith("Medicines not verified. Please check with your parent.");
  const translation = protectedNote ? null : state.status === "done" ? state.result : log.translation;
  const view = noteView(log, translation, showOriginal);
  const lang = view.translatedInto ? htmlLang(view.translatedInto) : undefined;
  const missing = !protectedNote && !translation && readingLanguage !== "en-IN";
  const loading = state.status === "loading";
  // A translation lists the worries in the note's order, so each keeps its quote.
  const originals = log.concerns ?? [];
  const quotes = originals.map((concern) => quoteFor(log, concern));
  const quoted = quotes.some(Boolean) && view.concerns.length === originals.length;

  useEffect(() => {
    if (state.status === "done") onTranslated(log.id, state.result);
  }, [state, log.id, onTranslated]);

  function translate(into: string) {
    setAsked(into);
    setShowOriginal(false);
    void run(() => api.translateNote(parent.id, log.id, into));
  }

  if (!log.summary) return null;
  return (
    <div className="space-y-2">
      <p lang={lang} className="break-words text-sm text-slate-700">{view.summary}</p>
      {view.concerns.length > 0 && !quoted && (
        <p className="break-words rounded-xl border border-orange-200 bg-orange-50 p-3 text-sm font-semibold text-orange-900">
          Please check: <span lang={lang}>{view.concerns.join(", ")}</span>
        </p>
      )}
      {quoted && (
        <div className="space-y-2 rounded-xl border border-orange-200 bg-orange-50 p-3">
          <p className="text-sm font-semibold text-orange-900">Please check:</p>
          <ul className="space-y-2">
            {view.concerns.map((concern, index) => (
              <li key={index} className="space-y-1">
                <p lang={lang} className="break-words text-sm font-semibold text-orange-900">{concern}</p>
                {quotes[index] && <HerWords quote={quotes[index]} name={parent.name} language={parent.language} />}
              </li>
            ))}
          </ul>
        </div>
      )}
      {translation && translation.language !== "en-IN" && (
        <p className="flex flex-wrap items-center gap-x-2 text-xs font-medium text-slate-500">
          {showOriginal ? "Written in English." : `Machine translated into ${languageName(translation.language)}.`}
          <button type="button" className={styles.quiet} onClick={() => setShowOriginal(!showOriginal)}>
            {showOriginal ? "Show translation" : "Show original"}
          </button>
        </p>
      )}
      {missing && state.status !== "failed" && (
        <button type="button" className={styles.secondary} disabled={loading} onClick={() => translate(readingLanguage)}>
          {loading ? "Translating…" : `Translate into ${languageName(readingLanguage)}`}
        </button>
      )}
      {state.status === "failed" && <ErrorNote message={state.message} onRetry={state.canRetry ? () => translate(asked) : undefined} />}
      {protectedNote ? (
        <p className="text-xs text-slate-600">Kept in English so translation cannot change the medicine warning.</p>
      ) : <Disclosure summary="Read in…">
        <div className="flex flex-wrap items-end gap-2">
          <Field label="Language">
            {(control) => (
              <select {...control} className={styles.input} value={language} onChange={(event) => setLanguage(event.target.value)}>
                {READING_LANGUAGES.map((option) => (
                  <option key={option.code} value={option.code}>
                    {languageLabel(option)}
                  </option>
                ))}
              </select>
            )}
          </Field>
          <button type="button" className={styles.secondary} disabled={loading} onClick={() => translate(language)}>
            {loading ? "Translating…" : "Translate"}
          </button>
        </div>
      </Disclosure>}
    </div>
  );
}
