"use client";

import { useState } from "react";
import { api } from "@/lib/api";
import { addDays, askedAt, remindersFrom } from "@/lib/demo/fits";
import { confirmation, reviewForm, SLOTS, timingNote } from "@/lib/prescriptions";
import { DEFAULT_TIME_ZONE, zonedDay, zonedParts } from "@/lib/schedule";
import type { CareDocument, Slot } from "@/lib/types";
import { ErrorNote } from "../ui/Feedback";
import { styles } from "../ui/styles";

const ZONE = DEFAULT_TIME_ZONE;
const label = (slots: Slot[]) => SLOTS.filter(({ id }) => slots.includes(id)).map((slot) => slot.label).join(" and ");

interface Props {
  parentId: string;
  document: CareDocument;
  /** When the recorded call was made. */
  calledAt: Date;
  onConfirmed: (document: CareDocument) => void;
}

/**
 * The paper beside what was read from it. A change of time shows at once in what Asha will ask,
 * and nothing reaches a call until it is confirmed.
 */
export function HowSheKnew({ parentId, document, calledAt, onConfirmed }: Props) {
  const [form, setForm] = useState(() => reviewForm(document, zonedDay(new Date(), ZONE)));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const dayBefore = addDays(zonedDay(calledAt, ZONE), -1);
  const asked = askedAt(remindersFrom(confirmation(form), dayBefore), calledAt);
  const { hour, minute } = zonedParts(calledAt, ZONE);
  const time = `${hour}:${String(minute).padStart(2, "0")}`;

  const move = (key: number, slots: Slot[]) =>
    setForm((current) => ({
      ...current,
      medicines: current.medicines.map((row) => (row.key === key ? { ...row, slots } : row)),
    }));

  async function confirm() {
    setBusy(true);
    setError("");
    try {
      onConfirmed(await api.confirmDocument(parentId, document.id, confirmation(form)));
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not save this. Please try again.");
      setBusy(false);
    }
  }

  return (
    <div className="space-y-3">
      <div className="grid items-start gap-3 sm:grid-cols-2">
        {/* eslint-disable-next-line @next/next/no-img-element -- a plain file on a static site */}
        <img src={document.picture} alt="The invented prescription, marked as a sample" className="w-full rounded-2xl border border-slate-200" />
        <ul aria-label="What was read" className="space-y-2">
          {form.medicines.map((medicine) => (
            <li key={medicine.key} className="space-y-1 rounded-2xl border border-slate-200 bg-white p-3">
              <label className="block space-y-1">
                <span className="block text-base font-extrabold text-slate-900">
                  {medicine.name} <span className="font-semibold text-slate-600">{medicine.strength}</span>
                </span>
                <select
                  className={styles.input}
                  value={medicine.slots.join(" ")}
                  onChange={(event) => move(medicine.key, event.target.value.split(" ").filter(Boolean) as Slot[])}
                >
                  <option value="">No set time</option>
                  {SLOTS.map((slot) => (
                    <option key={slot.id} value={slot.id}>
                      {slot.label}
                    </option>
                  ))}
                  {medicine.slots.length > 1 && <option value={medicine.slots.join(" ")}>{label(medicine.slots)}</option>}
                </select>
              </label>
              {medicine.read && medicine.read.unsure.length > 0 && (
                <p className="text-sm font-bold text-amber-900">
                  Not sure of the {medicine.read.unsure.join(" and ")}. Look at the paper.
                </p>
              )}
              {medicine.slots.length === 0 && <p className="text-xs text-slate-600">{timingNote(medicine)}</p>}
            </li>
          ))}
        </ul>
      </div>
      <p aria-live="polite" className="rounded-xl bg-brand-cream p-3 text-base text-slate-900">
        At {time} Asha will ask about: <strong>{asked.join(" and ") || "no medicine"}</strong>
      </p>
      <p className="text-sm text-slate-700">Nothing reaches a call until you confirm.</p>
      {error && <ErrorNote message={error} />}
      <button type="button" className={`${styles.primary} w-full`} disabled={busy} onClick={() => void confirm()}>
        {busy ? "Saving…" : "This is right, confirm"}
      </button>
    </div>
  );
}
