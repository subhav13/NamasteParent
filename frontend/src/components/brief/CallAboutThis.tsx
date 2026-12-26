"use client";

import { AlertCircle, CheckCircle2, Clock, PhoneCall, ShieldAlert } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { api } from "@/lib/api";
import { brief, dayName, talkedSince, weekOf, weeklyCount, type Level, type Reason } from "@/lib/brief";
import { DEMO_PHRASES } from "@/lib/demo/phrases";
import { useDemo } from "@/lib/demo/useDemo";
import { careDay, daysBetween } from "@/lib/doses";
import { languageName } from "@/lib/languages";
import { DEFAULT_TIME_ZONE } from "@/lib/schedule";
import { htmlLang } from "@/lib/translation";
import type { CallLog, FamilyCalls, Parent, Reminder } from "@/lib/types";
import { useAttempt } from "@/lib/useAttempt";
import { HerWords } from "../history/HerWords";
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
}

/** One card: what to ring about, the first thing to say, and whether you have rung. */
export function CallAboutThis({ parent, logs, historyFailed, reminders, now, readClock, onGoalChanged }: Props) {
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
      {card.nice && <p className="rounded-xl bg-brand-cream p-3 text-sm text-slate-800">Something nice to ask about: {card.nice}.</p>}

      {card.reasons.length > 0 && (
        <ol className="space-y-3">
          {card.reasons.map((reason) => (
            <ReasonItem
              key={`${reason.kind} ${reason.title}`}
              reason={reason}
              parent={parent}
              today={today}
              talked={talkedSince(reason, talks)}
            />
          ))}
        </ol>
      )}

      {inDemo ? (
        // An invented number may still be somebody's.
        <button type="button" disabled className={`${styles.primary} w-full`}>
          {call} (not in the demo)
        </button>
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
          </div>
        )}
        <p className="text-xs text-slate-500">
          Only your own calls count, once a day. {inDemo && talks.some(({ day }) => day < today) && "The earlier one is part of the demo's story."}
        </p>
        {failure && <ErrorNote message={failure} />}
      </div>

      {logs && (
        <CareNote parent={parent} brief={card} week={week} reminders={reminders} logs={logs} rang={lately.length} today={today} />
      )}
    </section>
  );
}

function ReasonItem({ reason, parent, today, talked }: { reason: Reason; parent: Parent; today: string; talked: boolean }) {
  const inDemo = useDemo();
  const { state, run } = useAttempt<{ translated_text: string }>();
  const language = parent.language;
  // The demo has no server: it holds these sentences translated, and no others.
  const canTranslate = !inDemo || DEMO_PHRASES.includes(reason.say);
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
          language={language}
          named
          day={reason.days.length > 1 && quote.day ? dayName(quote.day, today) : undefined}
        />
      ))}
      {reason.kind === "missed-dose" && (
        <p className="text-xs font-medium text-slate-600">What to do about a missed dose is for their doctor or pharmacist to say.</p>
      )}
      <div className="rounded-xl bg-brand-cream p-3">
        <p className="text-xs font-bold uppercase tracking-wide text-brand-amber">Say first</p>
        <p className="break-words text-sm font-semibold text-slate-900">{reason.say}</p>
        {state.status === "done" && (
          <p lang={htmlLang(language)} className="mt-1 break-words text-base font-semibold text-brand-navy">
            {state.result.translated_text}
          </p>
        )}
        {state.status !== "done" && language !== "en-IN" && canTranslate && (
          <button
            type="button"
            className={`${styles.secondary} mt-2`}
            disabled={state.status === "loading"}
            onClick={() => void run(() => api.translate(reason.say, "en-IN", language))}
          >
            {state.status === "loading" ? "Translating…" : `Say it in ${languageName(language)}`}
          </button>
        )}
        {!canTranslate && (
          <p className="mt-1 text-xs text-slate-600">The demo holds only three sentences in {languageName(language)}. Your own copy translates this one too.</p>
        )}
        {state.status === "failed" && <ErrorNote message={state.message} />}
      </div>
    </li>
  );
}
