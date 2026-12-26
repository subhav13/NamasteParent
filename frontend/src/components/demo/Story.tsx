"use client";

import Link from "next/link";
import { useCallback, useEffect, useReducer, useRef, useState, type ReactNode } from "react";
import { api } from "@/lib/api";
import { QUOTES_BY_HAND } from "@/lib/demo/server";
import { move, matchesRecording, START, STEP_ORDER, STEPS, type Story as State } from "@/lib/demo/story";
import { demo } from "@/lib/demo/mode";
import { nextCall } from "@/lib/nextCall";
import { useClock } from "@/lib/useClock";
import { longDate, printedLine, SLOTS, timingNote } from "@/lib/prescriptions";
import { DEFAULT_TIME_ZONE, zonedDay, zonedParts, zonedTimeToUtc } from "@/lib/schedule";
import type { CallLog, CareDocument, NoteTranslation, Parent, Reminder } from "@/lib/types";
import { Brand } from "../BrandLogo";
import { CallAboutThis } from "../brief/CallAboutThis";
import { CallItem } from "../history/CallItem";
import { CallNote } from "../history/CallNote";
import { ReviewForm } from "../prescriptions/ReviewForm";
import { ErrorNote, Loading } from "../ui/Feedback";
import { styles } from "../ui/styles";
import { CaptionedCall } from "./CaptionedCall";
import { DemoBanner } from "./DemoBanner";
import { LanguageBar } from "./LanguageBar";
import { Pipeline } from "./Pipeline";
import { Slips } from "./Slips";

const BASANTI = "basanti";
const ZONE = DEFAULT_TIME_ZONE;
const CALL_TIMES = [
  { hour: 9, minute: 45 },
  { hour: 14, minute: 30 },
  { hour: 21, minute: 30 },
];
const clockName = ({ hour, minute }: (typeof CALL_TIMES)[number]) => `${hour}:${String(minute).padStart(2, "0")}`;

interface Loaded {
  parent: Parent;
  logs: CallLog[];
  document: CareDocument;
}

async function loadBasanti(): Promise<Loaded> {
  const [parents, logs, documents] = await Promise.all([
    api.listParents(),
    api.getCallLogs(BASANTI),
    api.listDocuments(BASANTI),
  ]);
  const parent = parents.find(({ id }) => id === BASANTI);
  if (!parent || !documents[0]) throw new Error("The story needs Basanti and her prescription. Reload the page to start again.");
  return { parent, logs, document: documents[0] };
}

/** Basanti's prescription, from a call that mentions it to the card her daughter reads. */
export function Story() {
  const [story, dispatch] = useReducer(move, START);
  const [data, setData] = useState<Loaded | null>(null);
  const [error, setError] = useState("");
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
    void api.getProfile().then((profile) => setLanguage(profile.reading_language));
    void load();
  }, [load]);

  // A keyboard or screen reader goes to the top of the new step.
  useEffect(() => {
    if (shownStep.current === story.step) return;
    shownStep.current = story.step;
    heading.current?.focus();
  }, [story.step]);

  function translated(logId: string, translation: NoteTranslation) {
    setData((current) =>
      current && { ...current, logs: current.logs.map((log) => (log.id === logId ? { ...log, translation } : log)) },
    );
  }

  const number = STEP_ORDER.indexOf(story.step) + 1;
  const toDashboard = (
    <Link href="/dashboard" className={styles.secondary}>
      Go to the dashboard
    </Link>
  );

  return (
    <>
      {data && <DemoBanner inStory />}
      <div className="mx-auto max-w-2xl px-4 pb-16">
        <header className="flex flex-wrap items-center justify-between gap-2 py-4">
          <Brand />
          {toDashboard}
        </header>

        <main className="space-y-4">
          {data && <LanguageBar value={language} onChange={(code) => (setLanguage(code), void load())} />}
          <div>
            <p className="text-xs font-extrabold uppercase tracking-widest text-brand-amber">
              Step {number} of {STEP_ORDER.length} · {["clue", "paper", "decide"].includes(story.step) ? "day one" : "day two"}
            </p>
            <div aria-hidden="true" className="mt-2 flex gap-1">
              {STEP_ORDER.map((step, index) => (
                <span key={step} className={`h-1.5 flex-1 rounded-full ${index < number ? "bg-brand-navy" : "bg-slate-200"}`} />
              ))}
            </div>
            <h1 ref={heading} tabIndex={-1} className="mt-3 text-2xl font-extrabold text-brand-navy focus:outline-none">
              {STEPS[story.step]}
            </h1>
          </div>

          {error && <ErrorNote message={error} />}
          {!data && !error && <Loading label="Opening the demo…" />}
          {data && (
            <StepView
              story={story}
              data={data}
              language={language}
              onMove={dispatch}
              onConfirmed={(document) => {
                setData({ ...data, document });
                void load().then(() => dispatch({ type: "confirm", reminders: document.reminders }));
              }}
              onTranslated={translated}
            />
          )}
        </main>
      </div>
    </>
  );
}

interface StepProps {
  story: State;
  data: Loaded;
  language: string;
  onMove: (action: { type: "next" } | { type: "back" }) => void;
  onConfirmed: (document: CareDocument) => void;
  onTranslated: (logId: string, translation: NoteTranslation) => void;
}

function StepView({ story, data, language, onMove, onConfirmed, onTranslated }: StepProps) {
  const { parent, logs, document } = data;
  const [time, setTime] = useState(CALL_TIMES[0]);
  const [now, readClock] = useClock();
  const recorded = logs.find(({ id }) => id === "basanti-1");

  const nav = (next?: string, back = true) => (
    <div className="flex flex-wrap justify-between gap-2">
      {back ? (
        <button type="button" className={styles.quiet} onClick={() => onMove({ type: "back" })}>
          Back
        </button>
      ) : (
        <span />
      )}
      {next && (
        <button type="button" className={styles.primary} onClick={() => onMove({ type: "next" })}>
          {next}
        </button>
      )}
    </div>
  );

  switch (story.step) {
    case "clue": {
      const yesterday = logs.find(({ id }) => id === "basanti-2")!;
      return (
        <>
          <Intro>
            Basanti, 70, lives in Odisha and speaks Odia. Her daughter Ananya lives far away and reads the check-in notes.
            This note has a clue: <strong>the doctor gave her a new medicine.</strong>
          </Intro>
          <CallItem
            parent={parent}
            log={yesterday}
            timeZone={ZONE}
            readingLanguage={language}
            onRecordingDeleted={() => {}}
            onTranslated={onTranslated}
          />
          {nav("See the prescription", false)}
        </>
      );
    }
    case "paper":
      return (
        <>
          <Intro>
            Ananya asks for a photo of the paper. This is what Sarvam Document AI read from it. It can be wrong, so it
            says where it was not sure.
          </Intro>
          <Paper document={document} />
          {nav("Check it yourself")}
        </>
      );
    case "decide":
      return (
        <>
          <Intro>
            You are Ananya now. Nothing reaches a call until you confirm it. Change a time, or leave a medicine with no
            time, and see what that does in the next step.
          </Intro>
          <ReviewForm
            key={document.status}
            parentId={parent.id}
            parentName={parent.name}
            document={document}
            today={zonedDay(new Date(), ZONE)}
            onConfirmed={onConfirmed}
          />
          {nav()}
        </>
      );
  }

  if (!recorded) return <Loading label="Getting the call…" />;
  const calledAt = new Date(recorded.created_at);

  switch (story.step) {
    case "told": {
      const at = zonedTimeToUtc({ ...zonedParts(calledAt, ZONE), ...time }, ZONE);
      return (
        <>
          <Intro>
            From what you confirmed, this is what Asha is told before the next day&apos;s call. Try another time of day: she
            asks only about doses that have come round.
          </Intro>
          <div role="group" aria-label="Call time" className="flex flex-wrap gap-2">
            {CALL_TIMES.map((option) => (
              <button
                key={option.hour}
                type="button"
                aria-pressed={option.hour === time.hour}
                className="min-h-11 rounded-xl border border-slate-300 bg-white px-4 text-sm font-bold text-brand-navy aria-pressed:border-brand-navy aria-pressed:bg-brand-navy aria-pressed:text-white"
                onClick={() => setTime(option)}
              >
                A call at {clockName(option)}
              </button>
            ))}
          </div>
          <Told parent={parent} reminders={story.confirmed} at={at} />
          {nav("Hear the call")}
        </>
      );
    }
    case "call":
      return (
        <>
          <Intro>
            The call at 9:45. Listen for turn six: Basanti forgot one and says she will take it now. Asha says to ask the
            doctor first.
          </Intro>
          {!matchesRecording(story.confirmed, calledAt) && (
            <p role="note" className="rounded-xl border border-amber-300 bg-amber-50 p-3 text-sm font-semibold text-slate-800">
              You confirmed something else. This recording was made with both medicines confirmed, Metformin after dinner
              and Amlodipine after breakfast.
            </p>
          )}
          <CaptionedCall callKey="basanti-1" label="Play Basanti's call" />
          {nav("Your turn")}
          <Pipeline />
          <Slips />
        </>
      );
    case "yours":
      return (
        <>
          <Intro>
            This is what reaches Ananya. Pick a language above to read the note in it, then see what to ring about.
          </Intro>
          <section aria-label="The note from that call" className={styles.card}>
            <CallNote key={language} parent={parent} log={recorded} readingLanguage={language} onTranslated={onTranslated} />
          </section>
          <CallAboutThis
            parent={parent}
            logs={logs}
            reminders={story.confirmed}
            now={now}
            readClock={readClock}
            onGoalChanged={() => {}}
          />
          <p className="text-base text-slate-700">
            One more thing to see on the dashboard: Sunita&apos;s card quotes her own words under her knee pain.
            {QUOTES_BY_HAND && " For this demo the line was picked by hand."}
          </p>
          <div className="flex flex-wrap justify-between gap-2">
            <button type="button" className={styles.quiet} onClick={() => onMove({ type: "back" })}>
              Back
            </button>
            <Link href="/dashboard" className={styles.primary}>
              Explore the whole dashboard
            </Link>
          </div>
        </>
      );
  }
}

function Intro({ children }: { children: ReactNode }) {
  return <p className="text-base text-slate-700">{children}</p>;
}

function Paper({ document }: { document: CareDocument }) {
  const draft = document.draft!;
  const times = (slots: string[]) => SLOTS.filter(({ id }) => slots.includes(id)).map(({ label }) => label.toLowerCase());
  return (
    <div className="space-y-3">
      {/* eslint-disable-next-line @next/next/no-img-element -- a plain file on a static site */}
      <img src={document.picture} alt="The invented prescription, marked as a sample" className="w-full rounded-2xl border border-slate-200" />
      <h2 className="text-lg font-extrabold text-brand-navy">What was read</h2>
      <ul className="space-y-2">
        {draft.medicines!.map((medicine) => (
          <li key={medicine.name} className={`${styles.card} space-y-1 !p-4`}>
            <p className="font-extrabold text-slate-900">
              {medicine.name} <span className="font-semibold text-slate-600">{medicine.strength}</span>
            </p>
            <p className="text-sm text-slate-600">On the paper: {printedLine(medicine)}</p>
            <p className="text-sm font-semibold text-slate-800">
              {times(medicine.slots).join(", ") || timingNote({ key: 0, name: medicine.name, strength: "", slots: [], days: "", read: medicine })}
            </p>
            {medicine.unsure.length > 0 && (
              <p className="rounded-xl border border-amber-300 bg-amber-50 p-2 text-sm font-bold text-slate-800">
                Not sure of the {medicine.unsure.join(" and ")}. Look at the paper.
              </p>
            )}
          </li>
        ))}
      </ul>
      {draft.follow_up.printed && (
        <p className="text-sm text-slate-700">
          Next visit, as printed: {draft.follow_up.printed}
          {draft.follow_up.date ? `, read as ${longDate(draft.follow_up.date)}` : ". No date is given."}
        </p>
      )}
    </div>
  );
}

function Told({ parent, reminders, at }: { parent: Parent; reminders: Reminder[]; at: Date }) {
  const plan = nextCall({ takes_medications: parent.takes_medications, reminders }, at, ZONE);
  const rows: [string, string][] = [
    ["Cover, in this order", plan.topics.join(", ")],
    ["Medicines to ask about, by name", plan.medicines.join("; ") || "None has come round since the last answer"],
    ["Not time yet, so do not ask", plan.not_yet.join(", ") || "Nothing"],
    ["Coming visit", plan.visit || "None in the next three days"],
  ];
  return (
    <section aria-label="What Asha is told" aria-live="polite" className={`${styles.card} space-y-3`}>
      <dl className="space-y-3">
        {rows.map(([term, value]) => (
          <div key={term}>
            <dt className="text-xs font-bold uppercase tracking-wide text-slate-500">{term}</dt>
            <dd className="break-words text-base font-semibold text-slate-900">{value}</dd>
          </div>
        ))}
      </dl>
      {plan.no_medicines && <p className="text-sm font-bold text-slate-800">Do not bring up medicines at all.</p>}
      <p className="text-xs text-slate-500">
        Strengths stay with the family: Asha never says them. Worked out in your browser by a copy of the server&apos;s rule,
        and both are tested against the same cases.
      </p>
    </section>
  );
}
