"use client";

import { Plus, Trash2 } from "lucide-react";
import { useId, useRef, useState, type FormEvent } from "react";
import { api } from "@/lib/api";
import {
  chosen,
  confirmation,
  longDate,
  printedLine,
  READ_ONCE,
  READERS,
  reviewForm,
  reviewProblem,
  shownReading,
  SLOTS,
  timingNote,
  type MedicineForm,
} from "@/lib/prescriptions";
import type { CareDocument, Choice, Slot } from "@/lib/types";
import { ErrorNote } from "../ui/Feedback";
import { Field } from "../ui/Field";
import { styles } from "../ui/styles";
import { ReaderChoice } from "./ReaderChoice";

interface Props {
  parentId: string;
  parentName: string;
  document: CareDocument;
  /** The parent's own day, as 2027-01-04. */
  today: string;
  onConfirmed: (document: CareDocument) => void;
  onCancel?: () => void;
}

const LOOK_AGAIN = "Look at the paper again: the reading was not sure.";

/** What was read, for the family to correct. Nothing reaches a call before they confirm it. */
export function ReviewForm({ parentId, parentName, document, today, onConfirmed, onCancel }: Props) {
  const [form, setForm] = useState(() => reviewForm(document, today));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const addButton = useRef<HTMLButtonElement>(null);
  const { draft } = document;
  // Shown while it is first checked: once confirmed, every line has been answered.
  const second = document.status === "review" ? draft?.second : undefined;
  const secondReader = second ? (READERS[second.by] ?? second.by) : "";
  const isLabReport = document.kind === "lab_report";
  const problem = reviewProblem(form, today, document.kind);
  const nothingToRemind = isLabReport && !form.followUpDate;

  const update = (key: number, next: (row: MedicineForm) => MedicineForm) =>
    setForm((current) => ({
      ...current,
      medicines: current.medicines.map((row) => (row.key === key ? next(row) : row)),
    }));
  const change = (key: number, changes: Partial<MedicineForm>) => update(key, (row) => ({ ...row, ...changes }));

  function remove(key: number) {
    setForm((current) => ({ ...current, medicines: current.medicines.filter((row) => row.key !== key) }));
    addButton.current?.focus(); // the button that had the focus is gone
  }

  function add() {
    setForm((current) => {
      const key = Math.max(-1, ...current.medicines.map((row) => row.key)) + 1;
      return { ...current, medicines: [...current.medicines, { key, name: "", strength: "", slots: [], days: "" }] };
    });
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (problem) return;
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
    <form onSubmit={submit} className="space-y-4" aria-label="Check what was read">
      <p className="rounded-xl border border-amber-300 bg-amber-50 p-3 text-sm font-medium text-slate-800">
        Compare every line with the paper. Reading can be wrong, and {parentName} is asked only about what you confirm here.
        {draft?.partial && " Some pages could not be read, so something may be missing."}
      </p>

      {second && (
        <div className="space-y-1 rounded-xl border border-slate-200 p-3 text-sm text-slate-700">
          <p className="font-semibold">
            {second.why_not ? READ_ONCE[second.why_not] : `Read twice: by Sarvam Document AI and by ${secondReader}.`}
          </p>
          {second.also.map((name) => (
            <p key={name}>
              {secondReader} also read a line as <q>{name}</q>. Check the paper, and add it if it is there.
            </p>
          ))}
        </div>
      )}

      {draft?.tests && draft.tests.length > 0 && <TestTable tests={draft.tests} />}

      {!isLabReport && (
        <>
          {form.medicines.map((medicine, index) => (
            <MedicineFields
              key={medicine.key}
              number={index + 1}
              medicine={medicine}
              secondReader={second && !second.why_not && medicine.place !== undefined ? secondReader : ""}
              onChange={(changes) => change(medicine.key, changes)}
              onChoose={(choice) => update(medicine.key, (row) => chosen(row, choice))}
              onRemove={() => remove(medicine.key)}
            />
          ))}
          <button ref={addButton} type="button" className={styles.secondary} onClick={add}>
            <Plus size={16} aria-hidden="true" /> Add a medicine that was missed
          </button>
        </>
      )}

      <fieldset className="space-y-3 rounded-2xl border border-slate-200 p-4">
        <legend className="px-1 text-sm font-bold text-slate-700">Next visit or test</legend>
        {draft?.follow_up.printed && (
          <p className="text-xs font-medium text-slate-600">
            On the paper: {draft.follow_up.printed}
            {draft.follow_up.date && `, which we read as ${longDate(draft.follow_up.date)}`}
            {draft.follow_up.unsure && `. ${LOOK_AGAIN}`}
          </p>
        )}
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Date" hint="Leave empty if there is none. We mention it from three days before.">
            {(control) => (
              <input
                {...control}
                type="date"
                min={today}
                className={styles.input}
                value={form.followUpDate}
                onChange={(event) => setForm({ ...form, followUpDate: event.target.value })}
              />
            )}
          </Field>
          <Field label="What for">
            {(control) => (
              <input
                {...control}
                maxLength={120}
                className={styles.input}
                value={form.followUpNote}
                onChange={(event) => setForm({ ...form, followUpNote: event.target.value })}
              />
            )}
          </Field>
        </div>
      </fieldset>

      {error && <ErrorNote message={error} />}
      {problem && <p className="text-sm font-medium text-slate-600">{problem}</p>}
      <div className="flex flex-wrap gap-2">
        <button type="submit" className={styles.primary} disabled={busy || Boolean(problem)}>
          {busy ? "Saving…" : nothingToRemind ? "Keep this report" : "This is right, confirm"}
        </button>
        {onCancel && (
          <button type="button" className={styles.secondary} onClick={onCancel}>
            Cancel
          </button>
        )}
      </div>
    </form>
  );
}

interface MedicineFieldsProps {
  number: number;
  medicine: MedicineForm;
  /** The second reader's name, for a line that came from a page read twice. */
  secondReader: string;
  onChange: (changes: Partial<MedicineForm>) => void;
  onChoose: (choice: Choice) => void;
  onRemove: () => void;
}

function MedicineFields({ number, medicine, secondReader, onChange, onChoose, onRemove }: MedicineFieldsProps) {
  const { read } = medicine;
  const shown = shownReading(medicine);
  const check = secondReader ? read?.check : undefined;
  // Where the readers differ, nothing is shown to be confirmed until the family has chosen.
  const waiting = check === "differ" && !medicine.answer;
  const id = useId();
  const unsure = (field: string) => (read?.unsure.includes(field) ? LOOK_AGAIN : undefined);
  const timing = ["frequency", "food", "duration"].some((field) => read?.unsure.includes(field));
  const toggle = (slot: Slot, on: boolean) =>
    onChange({ slots: on ? [...medicine.slots, slot] : medicine.slots.filter((other) => other !== slot) });

  return (
    <fieldset className="space-y-3 rounded-2xl border border-slate-200 p-4">
      <legend className="px-1 text-sm font-bold text-slate-700">Medicine {number}</legend>
      {check === "same" && <p className="text-xs font-semibold text-emerald-800">Two readers read the same.</p>}
      {check === "only_first" && (
        <label className="flex min-h-11 items-start gap-3 rounded-xl border-2 border-amber-400 bg-amber-50 p-3 text-sm font-semibold text-slate-800">
          <input
            type="checkbox"
            className="mt-0.5 size-5 shrink-0 accent-brand-navy"
            checked={medicine.answer === "checked"}
            onChange={(event) => onChange({ answer: event.target.checked ? "checked" : undefined })}
          />
          Only one reader saw this line. I have checked it on the paper.
        </label>
      )}
      {check === "differ" && read?.other && (
        <ReaderChoice
          group={`${id}-reading`}
          first={read}
          second={read.other}
          secondReader={secondReader}
          differs={read.differs ?? []}
          value={medicine.answer}
          onChange={onChoose}
        />
      )}
      {!waiting && (
        <>
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Name" hint={unsure("name")}>
              {(control) => (
                <input
                  {...control}
                  maxLength={100}
                  autoComplete="off"
                  className={styles.input}
                  value={medicine.name}
                  onChange={(event) => onChange({ name: event.target.value })}
                />
              )}
            </Field>
            <Field label="Strength" hint={unsure("strength") ?? "For you only. It is never said in a call."}>
              {(control) => (
                <input
                  {...control}
                  maxLength={60}
                  autoComplete="off"
                  className={styles.input}
                  value={medicine.strength}
                  onChange={(event) => onChange({ strength: event.target.value })}
                />
              )}
            </Field>
          </div>
          <fieldset>
            <legend className="mb-1 text-sm font-bold text-slate-700">When it is taken</legend>
            {shown && printedLine(shown) && (
              <p className="text-xs font-medium text-slate-600">
                On the paper: {printedLine(shown)}
                {timing && `. ${LOOK_AGAIN}`}
              </p>
            )}
            <div className="mt-1 grid grid-cols-1 gap-x-4 min-[400px]:grid-cols-2">
              {SLOTS.map(({ id, label }) => (
                <label key={id} className="flex min-h-11 items-center gap-2 text-sm font-medium text-slate-800">
                  <input
                    type="checkbox"
                    className="size-5 accent-brand-navy"
                    checked={medicine.slots.includes(id)}
                    onChange={(event) => toggle(id, event.target.checked)}
                  />
                  {label}
                </label>
              ))}
            </div>
            {timingNote(medicine) && <p className="text-xs font-medium text-slate-600">{timingNote(medicine)}</p>}
          </fieldset>
        </>
      )}
      <div className="flex flex-wrap items-end justify-between gap-3">
        {!waiting && (
          <Field label="For how many days" hint="Empty: until you remove it.">
            {(control) => (
              <input
                {...control}
                inputMode="numeric"
                maxLength={3}
                className={`${styles.input} max-w-32`}
                value={medicine.days}
                onChange={(event) => onChange({ days: event.target.value.trim() })}
              />
            )}
          </Field>
        )}
        <button type="button" className={styles.quiet} onClick={onRemove} aria-label={`Remove ${medicine.name || read?.name || `medicine ${number}`}`}>
          <Trash2 size={16} aria-hidden="true" /> Remove
        </button>
      </div>
    </fieldset>
  );
}

export function TestTable({ tests }: { tests: NonNullable<NonNullable<CareDocument["draft"]>["tests"]> }) {
  return (
    <div className="overflow-x-auto rounded-2xl border border-slate-200 p-4">
      <table className="w-full text-left text-sm">
        <caption className="pb-2 text-left text-sm text-slate-600">
          As printed. We do not say what these mean, and they are never mentioned in a call. Ask the doctor.
        </caption>
        <thead>
          <tr className="text-slate-600">
            {["Test", "Result", "Range", "Mark"].map((heading) => (
              <th key={heading} scope="col" className="py-1 pr-3 font-bold">{heading}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {tests.map(({ name, value, unit, range, flag, unsure }, index) => (
            <tr key={index} className="border-t border-slate-100 align-top">
              <th scope="row" className="py-2 pr-3 font-semibold text-slate-900">
                {name}
                {unsure.length > 0 && <span className="block text-xs font-medium text-slate-600">{LOOK_AGAIN}</span>}
              </th>
              <td className="py-2 pr-3">{[value, unit].filter(Boolean).join(" ")}</td>
              <td className="py-2 pr-3">{range}</td>
              <td className="py-2">{flag}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
