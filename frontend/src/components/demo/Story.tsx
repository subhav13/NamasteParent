"use client";

import Link from "next/link";
import { useCallback, useEffect, useReducer, useRef, useState, type ReactNode } from "react";
import { api } from "@/lib/api";
import { asRecorded, fitsRecording } from "@/lib/demo/fits";
import moment from "@/lib/demo/moment.json";
import { demo } from "@/lib/demo/mode";
import { recordedLog } from "@/lib/demo/server";
import { move, START, STEP_ORDER, STEPS, type Story as State } from "@/lib/demo/story";
import { DEFAULT_TIME_ZONE, zonedDay } from "@/lib/schedule";
import type { CallLog, CareDocument, NoteTranslation, Parent } from "@/lib/types";
import { useClock } from "@/lib/useClock";
import { Brand } from "../BrandLogo";
import { CallAboutThis } from "../brief/CallAboutThis";
import { CallNote } from "../history/CallNote";
import { ErrorNote, Loading } from "../ui/Feedback";
import { styles } from "../ui/styles";
import { DemoBanner } from "./DemoBanner";
import { HowSheKnew } from "./HowSheKnew";
import { LanguageBar } from "./LanguageBar";
import { Moment } from "./Moment";
import { OnePlayer, StoryActions } from "./StoryActions";
import { Unfit } from "./Unfit";

const BASANTI = "basanti";

interface Loaded {
  parent: Parent;
  logs: CallLog[];
  document: CareDocument;
  /** The recorded call, whatever has been confirmed. */
  recorded: CallLog;
}

async function loadBasanti(): Promise<Loaded> {
  const [parents, logs, documents] = await Promise.all([
    api.listParents(),
    api.getCallLogs(BASANTI),
    api.listDocuments(BASANTI),
  ]);
  const parent = parents.find(({ id }) => id === BASANTI);
  if (!parent || !documents[0]) throw new Error("The story needs Basanti and her prescription. Reload the page to start again.");
  return { parent, logs, document: documents[0], recorded: recordedLog(moment.call) };
}

/** The call, then how she knew, then what reached her daughter, then your own call. */
export function Story() {
  const [story, dispatch] = useReducer(move, START);
  const [data, setData] = useState<Loaded | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [language, setLanguage] = useState("en-IN");
  const heading = useRef<HTMLHeadingElement>(null);
  const shownStep = useRef(story.step);

  const load = useCallback(
    () =>
      loadBasanti().then(setData, (cause: Error) => setError(cause.message)),
    [],
  );

  useEffect(() => {
    demo.start();
    // The first step was heard on the landing page.
    if (window.location.hash === "#how") dispatch({ type: "start" });
    void api.getProfile().then((profile) => setLanguage(profile.reading_language));
    void load();
  }, [load]);

  // A keyboard or screen reader goes to the top of the new step.
  useEffect(() => {
    if (shownStep.current === story.step) return;
    shownStep.current = story.step;
    heading.current?.focus();
  }, [story.step]);

  async function confirmed(document: CareDocument) {
    await load();
    dispatch({ type: "confirm", reminders: document.reminders });
  }

  async function takeAsRecorded() {
    setBusy(true);
    try {
      const { id } = data!.document;
      const today = zonedDay(new Date(), DEFAULT_TIME_ZONE);
      await confirmed(await api.confirmDocument(BASANTI, id, asRecorded(data!.document, today)));
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not save this. Please try again.");
    }
    setBusy(false);
  }

  function translated(logId: string, translation: NoteTranslation) {
    setData((current) =>
      current && current.recorded.id === logId ? { ...current, recorded: { ...current.recorded, translation } } : current,
    );
  }

  const number = STEP_ORDER.indexOf(story.step) + 1;

  return (
    <OnePlayer>
      {data && <DemoBanner inStory />}
      <div className="mx-auto max-w-2xl px-4 pb-16">
        <header className="flex flex-wrap items-center justify-between gap-2 py-3">
          <Brand />
          <div className="flex flex-wrap justify-end gap-2">
            <StoryActions />
          </div>
        </header>

        <main className="space-y-3">
          <div>
            <p className="text-xs font-extrabold uppercase tracking-widest text-brand-amber">
              Step {number} of {STEP_ORDER.length}
            </p>
            <div aria-hidden="true" className="mt-2 flex gap-1">
              {STEP_ORDER.map((step, index) => (
                <span key={step} className={`h-1.5 flex-1 rounded-full ${index < number ? "bg-brand-navy" : "bg-slate-200"}`} />
              ))}
            </div>
            <h1 ref={heading} tabIndex={-1} className="mt-2 text-2xl font-extrabold text-brand-navy focus:outline-none">
              {STEPS[story.step]}
            </h1>
          </div>

          {error && <ErrorNote message={error} />}
          {story.step === "moment" ? (
            <Moment intro="Asha, an AI, rang Basanti, 70, for her daughter." onward={() => dispatch({ type: "next" })} />
          ) : (
            <>
              {!data && !error && <Loading label="Opening the demo…" />}
              {data && (
                <StepView
                  story={story}
                  data={data}
                  language={language}
                  busy={busy}
                  onMove={(type) => dispatch({ type })}
                  onLanguage={(code) => {
                    setLanguage(code);
                    void load();
                  }}
                  onConfirmed={(document) => void confirmed(document)}
                  onUseRecorded={() => void takeAsRecorded()}
                  onTranslated={translated}
                />
              )}
            </>
          )}
        </main>
      </div>
    </OnePlayer>
  );
}

interface StepProps {
  story: Exclude<State, { step: "moment" }>;
  data: Loaded;
  language: string;
  busy: boolean;
  onMove: (type: "next" | "back") => void;
  onLanguage: (code: string) => void;
  onConfirmed: (document: CareDocument) => void;
  onUseRecorded: () => void;
  onTranslated: (logId: string, translation: NoteTranslation) => void;
}

function StepView(props: StepProps) {
  const { story, data, language, busy, onMove } = props;
  const { parent, logs, document, recorded } = data;
  const [now, readClock] = useClock();
  const calledAt = new Date(recorded.created_at);

  const back = (
    <button type="button" className={styles.quiet} onClick={() => onMove("back")}>
      Back
    </button>
  );
  const nav = (next?: ReactNode) => (
    <div className="flex flex-wrap items-center justify-between gap-2">
      {back}
      {next}
    </div>
  );

  if (story.step === "paper") {
    return (
      <>
        <Intro>A day earlier, Ananya photographed this prescription. Sarvam Document AI read it.</Intro>
        <HowSheKnew key={document.status} parentId={parent.id} document={document} calledAt={calledAt} onConfirmed={props.onConfirmed} />
        {nav()}
      </>
    );
  }

  const unfit = !fitsRecording(story.confirmed, calledAt) && <Unfit busy={busy} onUseRecorded={props.onUseRecorded} />;

  if (story.step === "note") {
    return (
      <>
        <Intro>Ananya gets this note, in her language.</Intro>
        <LanguageBar value={language} onChange={props.onLanguage} />
        {unfit}
        <section aria-label="The note from that call" className={styles.card}>
          <CallNote key={language} parent={parent} log={recorded} readingLanguage={language} onTranslated={props.onTranslated} />
        </section>
        {nav(
          <button type="button" className={styles.primary} onClick={() => onMove("next")}>
            Your turn
          </button>,
        )}
      </>
    );
  }

  return (
    <>
      <Intro>Hear it, say it, then ring.</Intro>
      {unfit || (
        <CallAboutThis
          spotlight
          parent={parent}
          logs={logs}
          reminders={story.confirmed}
          now={now}
          readClock={readClock}
          onGoalChanged={() => {}}
        />
      )}
      {nav(
        <Link href="/dashboard" className={styles.primary}>
          Explore the whole dashboard
        </Link>,
      )}
    </>
  );
}

function Intro({ children }: { children: ReactNode }) {
  return <p className="text-base text-slate-700">{children}</p>;
}
