"use client";

import { AlertCircle, CheckCircle2, Clock, PhoneCall, ShieldAlert } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { api } from "@/lib/api";
import { brief, dayName, talkedSince, weekOf, weeklyCount, type Level, type Reason } from "@/lib/brief";
import { useDemo } from "@/lib/demo/useDemo";
import { careDay, daysBetween } from "@/lib/doses";
import { familyLine } from "@/lib/herWords";
import { languageName } from "@/lib/languages";
import { inTheirLanguage, latinOf } from "@/lib/latin";
import { DEFAULT_TIME_ZONE } from "@/lib/schedule";
import { english, ready } from "@/lib/sentences";
import { htmlLang } from "@/lib/translation";
import type { AskedAloud, CallLog, FamilyCalls, FamilyQuestion, Parent, Reminder } from "@/lib/types";
import { useAttempt } from "@/lib/useAttempt";
import { HerWords } from "../history/HerWords";
import { Spoken } from "../speech/Spoken";
import { ErrorNote } from "../ui/Feedback";
import { styles } from "../ui/styles";
import { CareNote } from "./CareNote";

const LOOKS: Record<Level, { box: string; word: string; Icon: typeof Clock }> = {
  "follow-up": { box: "border-red-300 bg-red-50 text-red-800", word: "Please follow up", Icon: ShieldAlert },
  watch: { box: "border-amber-300 bg-amber-50 text-amber-900", word: "Worth a call", Icon: AlertCircle },
  clear: { box: "border-emerald-300 bg-emerald-50 text-emerald-900", word: "Nothing worrying", Icon: CheckCircle2 },
  unknown: { box: "border-slate-300 bg-slate-50 text-slate-700", word: "Partial update", Icon: Clock },
  stale: { box: "border-slate-300 bg-slate-50 text-slate-700", word: "No recent check-in", Icon: Clock },
  none: { box: "border-slate-300 bg-slate-50 text-slate-700", word: "No check-in yet", Icon: Clock },
};

const QUIET: Partial<Record<Level, string>> = {
  clear: "Nothing worrying was mentioned in the latest check-in.",
  unknown: "Not enough was said to tell how the day is going.",
  none: "There is no completed check-in yet. You can still ring.",
};

/** What the card says in place of its reasons while there is no call history to read them from. */
const NO_HISTORY = {
  loading: "Reading their recent calls. You can ring already.",
  failed: "Their call history could not be loaded, so this card cannot say what to ring about. You can still ring.",
};
const NO_CALLS: CallLog[] = [];

interface Props {
  parent: Parent;
  /** Null until the history has been read. The card never waits for it. */
  logs: CallLog[] | null;
  /** The history could not be read, rather than not read yet. */
  historyFailed?: boolean;
  /** From confirmed documents. */
  reminders: Reminder[];
  /** The clock the week beside this card is drawn for, and a way to read it at once. */
  now: number;
  readClock: () => void;
  /** The goal is kept with the parent, so the parent has changed. */
  onGoalChanged: () => void;
  /** In the demo's last step: the first reason and your own call, and nothing to set or send. */
  spotlight?: boolean;
  /** Questions of yours that two calls got no answer to, for you to ask yourself. */
  returned?: FamilyQuestion[];
  /** You have asked it, and it can go. */
  onAsked?: (questionId: string) => void;
}

const THEM: Record<string, string> = { female: "her", male: "him" };

interface ReasonProps {
  reason: Reason;
  parent: Parent;
  today: string;
  talked: boolean;
  /** Where the recording has this very question in the companion's voice. Only the demo has it. */
  asked?: AskedAloud | null;
}

/** One card: what to ring about, the first thing to say, and whether you have rung. */
export function CallAboutThis(props: Props) {
  const { parent, logs, historyFailed, reminders, now, readClock, onGoalChanged, spotlight = false } = props;
  const { returned = [], onAsked } = props;
  const inDemo = useDemo();
  const zone = parent.timezone || DEFAULT_TIME_ZONE;
  const today = careDay(new Date(now), zone);
  const [family, setFamily] = useState<FamilyCalls | null>(null);
  const input = useMemo(
    () => ({ logs: logs ?? NO_CALLS, timeZone: zone, gender: parent.gender, reminders, talks: family?.days, now }),
    [logs, zone, parent.gender, reminders, family, now],
  );
  const drawn = useMemo(() => brief(input), [input]);
  // Without the history nothing is known of them, which is not the same as no check-in.
  const card = logs ? drawn : { ...drawn, reasons: [], nice: null, notes: [NO_HISTORY[historyFailed ? "failed" : "loading"]] };
  const week = useMemo(() => weekOf(input), [input]);
  const theirLine = familyLine(input.logs, zone, today);

  const [failure, setFailure] = useState("");
  const [saving, setSaving] = useState(false);
  const [rang, setRang] = useState(false);

  const keep = useCallback((request: Promise<FamilyCalls>) => {
    setSaving(true);
    return request.then(
      (saved) => {
        setFamily(saved);
        setFailure("");
        setSaving(false);
      },
      (cause: Error) => {
        setFailure(cause.message);
        setSaving(false);
      },
    );
  }, []);

  useEffect(() => {
    api.familyCalls(parent.id).then(setFamily, (cause: Error) => setFailure(cause.message));
  }, [parent.id]);

  const talks = family?.days ?? [];
  const lately = talks.filter(({ day }) => daysBetween(day, today) >= 0 && daysBetween(day, today) < 7);
  const talkedToday = lately.some(({ day }) => day === today);
  // Something heard after today's talk: they can say they have talked again.
  const newsSince = talkedToday && card.reasons.some((reason) => reason.kind !== "visit" && !talkedSince(reason, talks));
  const talked = () => {
    setRang(false);
    // Read now, not when the card was drawn: the day may have turned since.
    readClock();
    void keep(api.recordFamilyCall(parent.id, careDay(new Date(), zone)));
  };

  const { box, word, Icon } = LOOKS[card.level];
  const quiet = !logs || card.reasons.length ? null : QUIET[card.level];
  const call = (
    <>
      <PhoneCall size={16} aria-hidden="true" /> Call {parent.name} yourself
    </>
  );

  return (
    <section aria-labelledby="call-about" className={`${styles.card} space-y-4`}>
      <header className="flex flex-wrap items-center justify-between gap-2">
        <h3 id="call-about" className="text-xl font-extrabold text-brand-navy">
          {card.reasons.length ? `Call ${parent.name} about this` : `Call ${parent.name}`}
        </h3>
        {logs && (
          <p className={`flex items-center gap-2 rounded-full border px-3 py-1 text-xs font-extrabold ${box}`}>
            <Icon size={16} aria-hidden="true" /> {word}
          </p>
        )}
      </header>

      {[...card.notes, ...(quiet ? [quiet] : [])].map((note) => (
        <p key={note} className="text-sm font-semibold text-slate-700">
          {note}
        </p>
      ))}
      {card.nice && !spotlight && <p className="rounded-xl bg-brand-cream p-3 text-sm text-slate-800">Something nice to ask about: {card.nice}.</p>}

      {card.reasons.length > 0 && (
        <ol className="space-y-3">
          {card.reasons.slice(0, spotlight ? 1 : undefined).map((reason) => (
            <ReasonItem
              key={`${reason.kind} ${reason.title}`}
              reason={reason}
              parent={parent}
              today={today}
              talked={talkedSince(reason, talks)}
              asked={logs?.find(({ asked }) => asked?.say === reason.say && asked.tablet === reason.tablet)?.asked}
            />
          ))}
        </ol>
      )}

      {returned.map((question) => (
        <div key={question.id} className="space-y-1 rounded-2xl border border-amber-300 bg-amber-50 p-3">
          <p className="break-words text-sm font-bold text-amber-900">
            No answer yet to your question <q lang={htmlLang(question.language)}>{question.text}</q> Ask{" "}
            {THEM[parent.gender ?? ""] ?? "them"} yourself.
          </p>
          {onAsked && (
            <button type="button" className={styles.quiet} onClick={() => onAsked(question.id)}>
              I have asked
            </button>
          )}
        </div>
      ))}

      {inDemo ? (
        // An invented number may still be somebody's, so there is nothing here to dial.
        <p className="flex items-center justify-center gap-2 rounded-2xl border-2 border-dashed border-brand-navy/30 px-4 py-3 text-sm font-extrabold text-brand-navy">
          <PhoneCall size={16} aria-hidden="true" /> This is where you ring {THEM[parent.gender ?? ""] ?? "them"}.
        </p>
      ) : (
        <a href={`tel:${parent.phone_number}`} onClick={() => setRang(true)} className={`${styles.primary} w-full hover:bg-[#0a3266]`}>
          {call}
        </a>
      )}

      <div className="space-y-2 rounded-2xl border border-slate-200 bg-slate-50 p-3">
        {rang && (!talkedToday || newsSince) ? (
          <div className="flex flex-wrap items-center gap-2">
            <p className="text-sm font-extrabold text-brand-navy">Did you talk?</p>
            <button type="button" className={styles.primary} disabled={saving} onClick={talked}>
              Yes, we talked
            </button>
            <button type="button" className={styles.secondary} onClick={() => setRang(false)}>
              Not this time
            </button>
          </div>
        ) : talkedToday ? (
          <div className="flex flex-wrap items-center gap-2">
            <p className="text-sm font-extrabold text-emerald-800">You talked today.</p>
            {newsSince && (
              <button type="button" className={styles.secondary} disabled={saving} onClick={talked}>
                We talked again
              </button>
            )}
            <button type="button" className={styles.quiet} disabled={saving} onClick={() => void keep(api.removeFamilyCall(parent.id, today))}>
              Undo
            </button>
          </div>
        ) : (
          <button type="button" className={styles.secondary} disabled={saving || !family} onClick={talked}>
            We talked today
          </button>
        )}

        {family && (
          <div className="flex flex-wrap items-center justify-between gap-2 text-sm text-slate-700">
            <p aria-live="polite" className="font-semibold">
              {weeklyCount(lately.length, family.goal)}
            </p>
            {!spotlight && (
              <label className="flex items-center gap-2 text-xs font-medium text-slate-600">
                Aim
                <select
                  className={`${styles.input} !w-auto !text-sm`}
                  value={family.goal}
                  disabled={inDemo || saving}
                  onChange={(event) => {
                    const goal = Number(event.target.value);
                    void keep(api.updateParent(parent.id, { weekly_call_goal: goal }).then(() => api.familyCalls(parent.id))).then(onGoalChanged);
                  }}
                >
                  {[1, 2, 3, 4, 5, 6, 7].map((days) => (
                    <option key={days} value={days}>
                      {days} a week
                    </option>
                  ))}
                </select>
              </label>
            )}
          </div>
        )}
        {!spotlight && (
          <p className="text-xs text-slate-500">
            Only your own calls count, once a day. {inDemo && talks.some(({ day }) => day < today) && "The earlier one is part of the demo's story."}
          </p>
        )}
        {theirLine && !spotlight && (
          // Their sentence and its day, and nothing about why they said it.
          <HerWords quote={theirLine} name={parent.name} language={parent.language} day={dayName(theirLine.day, today)} />
        )}
        {failure && <ErrorNote message={failure} />}
      </div>

      {logs && !spotlight && (
        <CareNote parent={parent} brief={card} week={week} reminders={reminders} logs={logs} rang={lately.length} today={today} />
      )}
    </section>
  );
}

function ReasonItem({ reason, parent, today, talked, asked }: ReasonProps) {
  const urgent = reason.kind === "urgent";

  return (
    <li className={`space-y-2 rounded-2xl border p-3 ${urgent ? "border-red-300 bg-red-50" : "border-slate-200"}`}>
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <p className="break-words text-base font-extrabold text-slate-900">{reason.title}</p>
        {talked && <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-xs font-bold text-emerald-900">You have talked since</span>}
      </div>
      {urgent && <p className="text-sm font-bold text-red-800">If this is happening now, call 112.</p>}
      <p className="text-xs font-medium text-slate-500">
        {reason.kind === "visit" ? "Appointment: " : "From the check-in: "}
        {reason.days.map((day) => (reason.kind === "visit" && day > today ? day : dayName(day, today))).join(", ")}
      </p>
      {reason.quotes?.map((quote) => (
        <HerWords
          key={`${quote.worry} ${quote.said}`}
          quote={quote}
          name={parent.name}
          language={parent.language}
          named
          day={reason.days.length > 1 && quote.day ? dayName(quote.day, today) : undefined}
        />
      ))}
      {reason.kind === "missed-dose" && (
        <p className="text-xs font-medium text-slate-600">What to do about a missed dose is for their doctor or pharmacist to say.</p>
      )}
      <div className="space-y-1 rounded-xl bg-brand-cream p-3">
        <p className="text-xs font-bold uppercase tracking-wide text-brand-amber">Say first</p>
        <SayFirst reason={reason} language={parent.language} asked={asked} />
      </div>
    </li>
  );
}

const THEIR_SENTENCE = "text-base font-semibold text-brand-navy";

/** The one thing to say, in English and in their language. */
function SayFirst({ reason, language, asked }: { reason: Reason; language: string; asked?: AskedAloud | null }) {
  const inDemo = useDemo();
  const { state, run } = useAttempt<Awaited<ReturnType<typeof inTheirLanguage>>>();
  const entry = ready(reason.say, language);
  const ours = english(reason.say);

  // The companion's own question names the tablet, so it stands in for the general sentence.
  if (asked) {
    const { text, latin, src, from, to } = asked;
    return (
      <>
        <p className="break-words text-sm font-semibold text-slate-900">{asked.english}</p>
        <Spoken whose="yours" source="asha" text={text} language={language} latin={latin} voice={{ kind: "clip", src, from, to }} className={THEIR_SENTENCE} />
        <p className="text-xs text-slate-600">Asha&apos;s own question. The English is ours.</p>
      </>
    );
  }

  const translate = () => run(() => inTheirLanguage(ours, "en-IN", language));
  return (
    <>
      <p className="break-words text-sm font-semibold text-slate-900">{ours}</p>
      {entry && (
        <Spoken
          whose="yours"
          source={entry.source}
          text={entry.text}
          language={language}
          latin={entry.latin}
          // The demo has no server: what the table lacks is left out.
          fetchLatin={inDemo ? undefined : latinOf}
          voice={entry.sound ? { kind: "clip", src: `/demo/${entry.sound}` } : inDemo ? undefined : { kind: "bulbul" }}
          className={THEIR_SENTENCE}
        />
      )}
      {!entry && !inDemo && language !== "en-IN" && (
        <>
          {state.status === "done" ? (
            <Spoken whose="yours" source="sarvam" {...state.result} voice={{ kind: "bulbul" }} className={THEIR_SENTENCE} />
          ) : (
            <button type="button" className={styles.secondary} disabled={state.status === "loading"} onClick={() => void translate()}>
              {state.status === "loading" ? "Translating…" : `Say it in ${languageName(language)}`}
            </button>
          )}
          {state.status === "failed" && <ErrorNote message={state.message} />}
        </>
      )}
    </>
  );
}
