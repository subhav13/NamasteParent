"use client";

import { Mic, Square, Trash2 } from "lucide-react";
import { useCallback, useState } from "react";
import { api } from "@/lib/api";
import { useDemo } from "@/lib/demo/useDemo";
import exhibit from "@/lib/demo/dictate.json";
import { READING_LANGUAGES, languageLabel } from "@/lib/languages";
import { latinOf } from "@/lib/latin";
import { products } from "@/lib/products.json";
import { htmlLang } from "@/lib/translation";
import type { FamilyQuestion, HeardNote, Parent } from "@/lib/types";
import { MAX_NOTE_SECONDS, useRecorder } from "@/lib/useRecorder";
import { Provenance } from "../demo/Provenance";
import { Spoken } from "../speech/Spoken";
import { Disclosure } from "../ui/Disclosure";
import { ErrorNote, Loading } from "../ui/Feedback";
import { styles } from "../ui/styles";

/** Until the product list has the day Dictate was first tried, the box says it has not been. */
const UNTRIED = !products.find(({ name }) => name === "Dictate")?.tried;

/** Finished questions shown before the rest are folded away. */
const SHOWN_DONE = 3;

const WHO: Record<string, { she: string; her: string }> = {
  female: { she: "She", her: "her" },
  male: { she: "He", her: "him" },
};
export const who = (gender: Parent["gender"]) => WHO[gender ?? ""] ?? { she: "They", her: "them" };

interface Props {
  parent: Parent;
  questions: FamilyQuestion[] | null;
  loadError: string;
  reload: () => void;
  /** The calls in the history below. */
  calls: string[];
  /** Opens one of them at its transcript. */
  onShowCall: (callId: string) => void;
}

/** "Anything you want Asha to ask?": said or typed, checked, confirmed, and what came of it. */
export function AskForMe({ parent, questions, loadError, reload, calls, onShowCall }: Props) {
  const inDemo = useDemo();
  const [removing, setRemoving] = useState("");
  const [failure, setFailure] = useState("");

  const remove = (id: string) => {
    setRemoving(id);
    api.removeQuestion(parent.id, id).then(
      () => {
        setRemoving("");
        setFailure("");
        reload();
      },
      (cause: Error) => {
        setRemoving("");
        setFailure(cause.message);
      },
    );
  };

  // What is still to be asked stays in sight, and a few of the finished; the rest is folded away.
  const done = (questions ?? []).filter(({ status }) => status !== "waiting");
  const earlier = done.slice(SHOWN_DONE);
  const latest = (questions ?? []).filter((question) => !earlier.includes(question));

  const item = (question: FamilyQuestion) => (
    <li key={question.id} className="space-y-1 rounded-2xl border border-slate-200 p-3">
      <p lang={htmlLang(question.language)} className="break-words text-sm font-extrabold text-slate-900">
        {question.text}
      </p>
      <Outcome question={question} parent={parent} />
      {inDemo && <Provenance by={exhibit.by} />}
      <div className="flex flex-wrap gap-2">
        {question.call_id && calls.includes(question.call_id) && (
          <button type="button" className={styles.beside} onClick={() => onShowCall(question.call_id!)}>
            Read the call
          </button>
        )}
        <button type="button" className={styles.quiet} disabled={removing === question.id} onClick={() => remove(question.id)}>
          <Trash2 size={14} aria-hidden="true" /> Remove
        </button>
      </div>
    </li>
  );

  return (
    <section aria-labelledby="ask-for-me" className={`${styles.card} space-y-3`}>
      <h3 id="ask-for-me" className="text-xl font-extrabold text-brand-navy">
        Anything you want Asha to ask?
      </h3>
      <p className="text-sm text-slate-600">
        Asha puts it to {parent.name} on the next call, saying it comes from you. Two questions a call. Not for
        medicine questions: those are for you and the doctor.
      </p>

      {inDemo ? (
        <p className="rounded-xl bg-brand-cream p-3 text-sm text-slate-700">
          The demo records nothing. See &ldquo;Ask her for me&rdquo; above for a sample.
        </p>
      ) : (
        <QuestionForm parent={parent} onSaved={reload} />
      )}

      {loadError && <ErrorNote message={loadError} onRetry={reload} />}
      {!questions && !loadError && <Loading label="Loading your questions…" />}
      {latest.length > 0 && (
        <ul className="space-y-2" aria-label="Your questions">
          {latest.map(item)}
        </ul>
      )}
      {earlier.length > 0 && (
        <Disclosure summary={`Earlier questions (${earlier.length})`}>
          <ul className="space-y-2" aria-label="Earlier questions">
            {earlier.map(item)}
          </ul>
        </Disclosure>
      )}
      {failure && <ErrorNote message={failure} />}

      <Disclosure summary="What Asha will not ask">
        <p className="text-sm text-slate-600">
          Anything that names a medicine, a dose or a treatment, tells {who(parent.gender).her} to take or stop
          something, or asks for a code or bank detail. Asha asks about each confirmed medicine herself, by name and
          time. The check knows common words for these in ten languages and English, and your confirmed medicines by
          how their names sound. No list is complete: read a question before you save it.
        </p>
      </Disclosure>
    </section>
  );
}

/** Why it came back: it was asked and nothing was heard, or Asha never got to it. */
function returnedBecause({ unanswered }: FamilyQuestion) {
  if (unanswered >= 2) return "Asha asked twice and got no answer.";
  if (unanswered === 1) return "Asha asked once, heard no answer and did not get to it again.";
  return "Asha did not get to it in three calls.";
}

/** Where a waiting one stands. */
function whereItStands({ unanswered, unchecked, unreached, next }: FamilyQuestion) {
  if (unanswered) return "No answer yet. It will be asked once more.";
  if (unchecked) return "Asha had this on one call. It will be asked once more.";
  if (unreached) return "Asha has not got to it yet.";
  return next ? "On the list for the next call." : "Waiting its turn.";
}

/** What became of one: waiting, had, answered in their words, or back with you. */
function Outcome({ question, parent }: { question: FamilyQuestion; parent: Parent }) {
  const { her } = who(parent.gender);
  switch (question.status) {
    case "answered":
      return (
        <div className="space-y-1 border-l-4 border-brand-amber pl-3">
          {question.answer_to && (
            <div className="text-xs text-slate-600">
              <p className="font-semibold">Asha, our caller, asked:</p>
              <Spoken whose="ashas" text={question.answer_to} language={parent.language} />
            </div>
          )}
          <p className="text-xs font-bold text-slate-600">In {parent.name}&apos;s words</p>
          <Spoken
            whose="theirs"
            text={question.answer ?? ""}
            language={parent.language}
            fetchLatin={latinOf}
            className="text-sm font-semibold text-slate-900"
          />
        </div>
      );
    case "had":
      return <p className="text-sm text-slate-700">Asha had this on two calls. Read them to see if it came up.</p>;
    case "returned":
      return (
        <p className="text-sm font-bold text-amber-900">
          {returnedBecause(question)} Ask {her} yourself.
        </p>
      );
    default:
      return (
        <p className={`text-sm ${question.refused ? "font-bold text-red-800" : "text-slate-600"}`}>
          {question.refused ? `Not asked. ${question.refused}` : whereItStands(question)}
        </p>
      );
  }
}

/** What is said once it is kept: which call it goes with, from the server's answer. */
function savedMessage(next: boolean[]) {
  const them = next.length > 1;
  if (next.every(Boolean)) return `Saved. Asha asks ${them ? "them" : "it"} on the next call.`;
  if (next.some(Boolean)) return "Saved. The first goes with the next call, the second with a later one.";
  return `Saved. Two are ahead of ${them ? "them, so they go" : "it, so it goes"} with a later call.`;
}

/** Say it or type it, then confirm the one text the call gets. */
function QuestionForm({ parent, onSaved }: { parent: Parent; onSaved: () => void }) {
  const [language, setLanguage] = useState(parent.language);
  const [text, setText] = useState("");
  const [heard, setHeard] = useState<HeardNote | null>(null);
  // The note's questions not yet kept, and the one of them that is in the box.
  const [offered, setOffered] = useState<string[]>([]);
  const [picked, setPicked] = useState("");
  const [state, setState] = useState<"idle" | "hearing" | "saving">("idle");
  const [error, setError] = useState("");
  const [saved, setSaved] = useState("");

  const onNote = useCallback(
    (audio: Blob) => {
      setState("hearing");
      api.hearNote(parent.id, language, audio).then(
        (note) => {
          setState("idle");
          if (!note.transcript.trim() && !note.refused) {
            setError("Nothing was heard. Try again nearer the microphone, or type it.");
            return;
          }
          setHeard(note);
          setOffered(note.questions.length > 1 ? note.questions : []);
          setPicked("");
          // One question is put in the box; with two, the family chooses.
          setText(note.refused ? "" : note.questions.length === 1 ? note.questions[0] : note.questions.length ? "" : note.text.slice(0, 200));
        },
        (cause: Error) => {
          setState("idle");
          setError(cause.message);
        },
      );
    },
    [parent.id, language],
  );
  const recorder = useRecorder(onNote, setError);

  const clearNote = () => {
    setHeard(null);
    setOffered([]);
    setPicked("");
  };

  const record = () => {
    setError("");
    setSaved("");
    clearNote();
    void recorder.start();
  };

  /** Keeps each in turn. What was not kept stays on the screen, with why. */
  const keep = async (texts: string[], used: string) => {
    setState("saving");
    setError("");
    setSaved("");
    const next: boolean[] = [];
    let left = offered;
    try {
      for (const one of texts) {
        const kept = await api.addQuestion(parent.id, { text: one, language, ...(heard && { heard: heard.transcript }) });
        next.push(kept.next);
        left = left.filter((question) => question !== (used || one));
      }
    } catch (cause) {
      setError((cause as Error).message);
    }
    setState("idle");
    setOffered(left);
    if (next.length === 0) return;
    onSaved();
    setSaved(savedMessage(next));
    setText("");
    setPicked("");
    if (left.length === 0) setHeard(null);
  };

  return (
    <div className="space-y-2">
      <label className="flex flex-wrap items-center gap-2 text-xs font-medium text-slate-600">
        I will speak or type in
        <select
          className={`${styles.input} !w-auto !text-sm`}
          value={language}
          disabled={recorder.recording || state !== "idle"}
          onChange={(event) => setLanguage(event.target.value)}
        >
          {READING_LANGUAGES.map((option) => (
            <option key={option.code} value={option.code}>
              {languageLabel(option)}
            </option>
          ))}
        </select>
      </label>

      {recorder.possible &&
        (recorder.recording ? (
          <button type="button" className={styles.danger} onClick={recorder.stop}>
            <Square size={16} aria-hidden="true" /> Stop recording
          </button>
        ) : (
          <button type="button" className={styles.secondary} disabled={state !== "idle"} onClick={record}>
            <Mic size={16} aria-hidden="true" /> {state === "hearing" ? "Listening to your note…" : "Record it"}
          </button>
        ))}
      {recorder.possible && (
        <p aria-live="polite" className="text-xs text-slate-500">
          {recorder.recording
            ? `Recording. It stops by itself after ${MAX_NOTE_SECONDS} seconds.`
            : `Up to ${MAX_NOTE_SECONDS} seconds. The recording is sent to Sarvam to be written down, and not kept by this app.`}
          {UNTRIED && !recorder.recording && " Voice notes are not yet tried live, so read the words before you save."}
        </p>
      )}

      {heard && (
        <WhatWasHeard
          note={heard}
          language={language}
          offered={offered}
          busy={state !== "idle"}
          onPick={(question) => {
            setText(question);
            setPicked(question);
            setSaved("");
          }}
          onAskBoth={() => void keep(offered, "")}
        />
      )}

      <label className="block space-y-1 text-xs font-medium text-slate-600">
        The question Asha will ask
        <textarea
          className={styles.input}
          rows={2}
          maxLength={200}
          lang={htmlLang(language)}
          value={text}
          onChange={(event) => {
            setText(event.target.value);
            setSaved("");
          }}
        />
      </label>
      <button
        type="button"
        className={styles.primary}
        disabled={!text.trim() || state !== "idle" || recorder.recording || Boolean(heard?.refused)}
        onClick={() => void keep([text], picked)}
      >
        {state === "saving" ? "Saving…" : "Ask this"}
      </button>
      {heard?.refused && (
        <button type="button" className={styles.quiet} onClick={clearNote}>
          Start again
        </button>
      )}
      <p aria-live="polite" className="text-sm font-semibold text-emerald-800">
        {saved}
      </p>
      {error && <ErrorNote message={error} />}
    </div>
  );
}

/** What was heard, what was cleaned and each name changed, before anything is kept. */
function WhatWasHeard(props: {
  note: HeardNote;
  language: string;
  /** The questions of the note not yet kept, where it had more than one. */
  offered: string[];
  busy: boolean;
  onPick: (text: string) => void;
  onAskBoth: () => void;
}) {
  const { note, language, offered, busy, onPick, onAskBoth } = props;
  const lang = htmlLang(language);
  return (
    <div className="space-y-2 rounded-2xl border border-slate-200 bg-slate-50 p-3 text-sm text-slate-700">
      <p className="text-xs font-bold text-slate-500">Heard</p>
      <p lang={lang} className="break-words">
        “{note.transcript}”
      </p>
      {note.text !== note.transcript && (
        <>
          <p className="text-xs font-bold text-slate-500">Cleaned up</p>
          <p lang={lang} className="break-words">
            {note.text}
          </p>
        </>
      )}
      {note.changed.map(({ heard, wrote }) => (
        <p key={`${heard} ${wrote}`} className="text-xs">
          Changed: {heard} to {wrote}.
        </p>
      ))}
      {note.refused ? (
        <p role="alert" className="font-bold text-red-800">
          {note.refused}
        </p>
      ) : (
        offered.length > 0 && (
          <div className="flex flex-col gap-2">
            <p className="text-xs font-bold text-slate-500">
              {offered.length > 1 ? "Two questions. Ask both, or pick one to change first." : "The other question in your note:"}
            </p>
            {offered.map((question) => (
              <button key={question} type="button" lang={lang} className={`${styles.secondary} !justify-start text-left`} onClick={() => onPick(question)}>
                {question}
              </button>
            ))}
            {offered.length > 1 && (
              <button type="button" className={styles.primary} disabled={busy} onClick={onAskBoth}>
                Ask both
              </button>
            )}
          </div>
        )
      )}
    </div>
  );
}
