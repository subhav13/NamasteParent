/** What the dashboard shows while translating, and which words a check-in note is shown in. */

import type { CallLog, NoteTranslation } from "./types";

/** The server's words when it has no Sarvam key: trying again cannot help. */
export const NOT_SET_UP = "Translation is not set up on this server.";

export type Attempt<T> =
  | { status: "idle" }
  | { status: "loading" }
  | { status: "done"; result: T }
  | { status: "failed"; message: string; canRetry: boolean };

export function failed(cause: unknown): Attempt<never> {
  const message = cause instanceof Error ? cause.message : "Could not translate. Please try again.";
  return { status: "failed", message, canRetry: message !== NOT_SET_UP };
}

/** One request at a time: an answer that arrives after the question changed is dropped. */
export function attempts<T>(onState: (state: Attempt<T>) => void) {
  let latest = 0;
  return {
    async run(request: () => Promise<T>): Promise<void> {
      const mine = ++latest;
      onState({ status: "loading" });
      try {
        const result = await request();
        if (mine === latest) onState({ status: "done", result });
      } catch (cause) {
        if (mine === latest) onState(failed(cause));
      }
    },
    reset(): void {
      latest += 1;
      onState({ status: "idle" });
    },
  };
}

/** How long to keep asking for the translation the server makes just after a call. */
export const TRANSLATION_WAIT_MS = 60_000;

/** The newest call's id while its note is not yet in the reading language. */
export function awaitingTranslation(logs: CallLog[], readingLanguage: string): string | undefined {
  const [newest] = logs;
  if (readingLanguage === "en-IN" || newest?.status !== "completed") return undefined;
  return newest.summary && !newest.translation ? newest.id : undefined;
}

/** The newest call's id while its note is still being worked on. */
export function awaitingNote(logs: CallLog[], readingLanguage: string): string | undefined {
  // Being matched to the parent's words, or not yet in the reading language.
  return logs[0]?.evidence_pending ? logs[0].id : awaitingTranslation(logs, readingLanguage);
}

export function canTranslate(text: string, from: string, to: string): boolean {
  return text.trim().length > 0 && from !== to;
}

/** For the `lang` attribute. Sarvam's code for Odia is not the one screen readers know. */
export function htmlLang(code: string): string {
  return code === "od-IN" ? "or-IN" : code;
}

export interface NoteView {
  summary: string;
  concerns: string[];
  /** The language the words are translated into, or null for the English original. */
  translatedInto: string | null;
}

export function noteView(
  log: Pick<CallLog, "summary" | "concerns">,
  translation: NoteTranslation | null | undefined,
  showOriginal = false,
): NoteView {
  if (translation && translation.language !== "en-IN" && !showOriginal) {
    const { summary, concerns, language } = translation;
    return { summary, concerns, translatedInto: language };
  }
  return { summary: log.summary ?? "", concerns: log.concerns ?? [], translatedInto: null };
}
