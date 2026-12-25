"use client";

import { useMemo, useState, type FormEvent } from "react";
import { api } from "@/lib/api";
import {
  DEFAULT_TIME_ZONE,
  EARLIEST_CALL_TIME,
  earliestResumeDate,
  formatWhen,
  isPaused,
  pauseUntilIso,
  timeZoneOptions,
  upcomingCall,
} from "@/lib/schedule";
import type { Parent, ParentUpdate } from "@/lib/types";
import { Field } from "../ui/Field";
import { ErrorNote, StatusNote } from "../ui/Feedback";
import { styles } from "../ui/styles";

interface Props {
  parent: Parent;
  onChanged: () => Promise<void> | void;
}

export function SchedulePanel({ parent, onChanged }: Props) {
  const zone = parent.timezone || DEFAULT_TIME_ZONE;
  const savedTime = parent.daily_call_time.slice(0, 5);
  const [time, setTime] = useState(savedTime);
  const [timeZone, setTimeZone] = useState(zone);
  const [resumeDate, setResumeDate] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const zones = useMemo(() => timeZoneOptions(zone), [zone]);
  const paused = isPaused(parent.paused_until);
  const next = formatWhen(upcomingCall(parent), zone);
  const unchanged = time === savedTime && timeZone === zone;
  const tooEarly = time < EARLIEST_CALL_TIME;

  async function run(action: () => Promise<unknown>, success: string) {
    setBusy(true);
    setMessage("");
    setError("");
    try {
      await action();
      await onChanged();
      setMessage(success);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not update the schedule.");
    } finally {
      setBusy(false);
    }
  }

  function save(event: FormEvent) {
    event.preventDefault();
    const update: ParentUpdate = {};
    if (time !== savedTime) update.daily_call_time = time;
    if (timeZone !== zone) update.timezone = timeZone;
    void run(() => api.updateParent(parent.id, update), "Schedule saved.");
  }

  function pause(event: FormEvent) {
    event.preventDefault();
    void run(() => api.pauseParent(parent.id, pauseUntilIso(resumeDate, zone)), "Calls paused.");
  }

  return (
    <div className="space-y-5">
      <p className="rounded-xl bg-brand-cream p-3 text-sm font-semibold text-brand-navy">
        {paused ? "Paused. Next call" : "Next call"}: {next} ({zone})
      </p>
      <p className="text-sm text-slate-600">
        Pick a time they are usually free, a little before you are. Then you can read the check-in and
        call them yourself.
      </p>
      <StatusNote message={message} />
      {error && <ErrorNote message={error} />}

      <form onSubmit={save} className="space-y-3">
        <Field label="Daily call time" error={tooEarly ? "Calls are only placed between 7:00 AM and midnight." : undefined}>
          {(control) => (
            <input {...control} type="time" required min={EARLIEST_CALL_TIME} className={styles.input} value={time} onChange={(event) => setTime(event.target.value)} />
          )}
        </Field>
        <Field label="Time zone" hint="Time changes are limited each week.">
          {(control) => (
            <select {...control} className={styles.input} value={timeZone} onChange={(event) => setTimeZone(event.target.value)}>
              {zones.map((option) => (
                <option key={option}>{option}</option>
              ))}
            </select>
          )}
        </Field>
        <button type="submit" className={styles.primary} disabled={busy || unchanged || !time || tooEarly}>
          Save time
        </button>
      </form>

      <div className="border-t border-slate-200 pt-4">
        {paused ? (
          <button type="button" className={styles.secondary} disabled={busy} onClick={() => run(() => api.resumeParent(parent.id), "Calls resumed.")}>
            Resume calls
          </button>
        ) : (
          <form onSubmit={pause} className="space-y-3">
            <Field label="Pause calls, and resume on">
              {(control) => (
                <input {...control} type="date" required min={earliestResumeDate(zone)} className={styles.input} value={resumeDate} onChange={(event) => setResumeDate(event.target.value)} />
              )}
            </Field>
            <button type="submit" className={styles.secondary} disabled={busy || !resumeDate}>
              Pause calls
            </button>
          </form>
        )}
      </div>
    </div>
  );
}
