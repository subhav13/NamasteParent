"use client";

import { FileText } from "lucide-react";
import { useState } from "react";
import { api } from "@/lib/api";
import { asRecorded, fitsRecording } from "@/lib/demo/fits";
import moment from "@/lib/demo/moment.json";
import { recordedLog } from "@/lib/demo/server";
import { useDemo } from "@/lib/demo/useDemo";
import { reminderText } from "@/lib/prescriptions";
import { formatWhen, zonedDay } from "@/lib/schedule";
import type { CareDocument } from "@/lib/types";
import type { useDocuments } from "@/lib/useDocuments";
import { ConfirmDialog } from "../ui/ConfirmDialog";
import { ErrorNote, Loading, StatusNote } from "../ui/Feedback";
import { styles } from "../ui/styles";
import { ReviewForm, TestTable } from "./ReviewForm";
import { UploadForm } from "./UploadForm";

interface Props {
  parentId: string;
  parentName: string;
  timeZone: string;
  /** The parent's documents, shared with the card above. */
  care: ReturnType<typeof useDocuments>;
  /** What the calls ask about has changed, so the parent has too. */
  onChanged: () => void;
}

const KINDS = { prescription: "Prescription", lab_report: "Lab report" };

/** The sample, where it is confirmed as something else than the recorded call asked about. */
function unfitSample(documents: CareDocument[] | null): CareDocument | undefined {
  const sample = documents?.find(({ status, picture }) => status === "confirmed" && picture);
  return sample && !fitsRecording(sample.reminders, new Date(recordedLog(moment.call).created_at)) ? sample : undefined;
}

function demoHint(parentName: string, documents: CareDocument[] | null): string {
  if (!documents?.length) return "Basanti has a sample to try.";
  if (unfitSample(documents))
    return `The recorded call asked ${parentName} about both medicines, so it is not shown for what you confirmed.`;
  return documents.some(({ status }) => status === "confirmed")
    ? `The call that asked ${parentName} about these medicines is now under Call history.`
    : `Below is a sample that Sarvam Document AI read. Check it and confirm, to see the call that then asks ${parentName} about it.`;
}

/** From a photo of a prescription to what a call asks about, with the family in between. */
export function Medicines({ parentId, parentName, timeZone, care, onChanged }: Props) {
  const inDemo = useDemo();
  const { documents, error, load, show } = care;
  const [notice, setNotice] = useState("");
  const [changing, setChanging] = useState<string | null>(null);
  const [removing, setRemoving] = useState<CareDocument | null>(null);
  const today = zonedDay(new Date(), timeZone);
  const unfit = inDemo ? unfitSample(documents) : undefined;

  async function takeAsRecorded(sample: CareDocument) {
    show(await api.confirmDocument(parentId, sample.id, asRecorded(sample, today)));
    setNotice("Confirmed as recorded. The call is under Call history.");
    onChanged();
  }

  return (
    <div className="space-y-4">
      <section aria-labelledby="read-prescription" className={`${styles.card} space-y-3`}>
        <h3 id="read-prescription" className="flex items-center gap-2 text-lg font-extrabold text-brand-navy">
          <FileText size={20} aria-hidden="true" /> Medicines from a prescription
        </h3>
        <p className="text-sm text-slate-600">
          Take a photo of a prescription. You check what was read, and the next calls ask {parentName} about those medicines by name.
        </p>
        {inDemo ? (
          <div className="space-y-2 rounded-xl bg-brand-cream p-3 text-sm text-slate-700">
            <p>The demo cannot read your own document. {demoHint(parentName, documents)}</p>
            {unfit && (
              <button type="button" className={styles.primary} onClick={() => void takeAsRecorded(unfit)}>
                Use both, as recorded
              </button>
            )}
          </div>
        ) : (
          <UploadForm
            parentId={parentId}
            onSent={(sent) => {
              setNotice("");
              show(sent);
            }}
          />
        )}
      </section>

      <StatusNote message={notice} />
      {error && <ErrorNote message={error} onRetry={load} />}
      {!documents && !error && <Loading label="Loading documents…" />}

      {documents?.map((document) => {
        const editing = document.status === "review" || changing === document.id;
        return (
          <article key={document.id} aria-label={KINDS[document.kind]} className={`${styles.card} space-y-3`}>
            <header className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h3 className="font-extrabold text-brand-navy">{KINDS[document.kind]}</h3>
                <p className="text-sm text-slate-600">Added: {formatWhen(new Date(document.created_at), timeZone)}</p>
              </div>
              <div className="flex gap-1">
                {document.status === "confirmed" && !editing && (
                  <button type="button" className={styles.quiet} onClick={() => setChanging(document.id)}>
                    Change
                  </button>
                )}
                <button type="button" className={styles.quiet} onClick={() => setRemoving(document)}>
                  Remove
                </button>
              </div>
            </header>

            {document.picture && (
              <details className="rounded-2xl border border-slate-200 p-3" open={document.status === "review"}>
                <summary className="cursor-pointer text-sm font-bold text-brand-navy">The sample page</summary>
                {/* eslint-disable-next-line @next/next/no-img-element -- a plain file on a static site */}
                <img src={document.picture} alt="An invented prescription, marked as a sample" className="mt-2 w-full rounded-xl" />
              </details>
            )}

            {document.status === "reading" && <Loading label="Reading the page. This usually takes a few seconds…" />}
            {document.status === "failed" && (
              <ErrorNote message="We could not read this. Try a sharper, straight photo in good light." />
            )}
            {editing && (
              <ReviewForm
                key={document.status}
                parentId={parentId}
                parentName={parentName}
                document={document}
                today={today}
                onCancel={document.status === "confirmed" ? () => setChanging(null) : undefined}
                onConfirmed={(confirmed) => {
                  show(confirmed);
                  setChanging(null);
                  setNotice(
                    confirmed.reminders.length
                      ? `Confirmed. The next calls will ask ${parentName} about this.`
                      : "Kept. There is nothing to remind about.",
                  );
                  onChanged();
                }}
              />
            )}
            {document.status === "confirmed" && !editing && document.draft?.tests && document.draft.tests.length > 0 && (
              <TestTable tests={document.draft.tests} />
            )}
            {document.status === "confirmed" && !editing && (
              <ul className="divide-y divide-slate-100">
                {document.reminders.map((reminder, index) => (
                  <li key={index} className="py-2">
                    <p className="font-semibold text-slate-900">
                      {reminder.title || "Visit to the doctor"} <span className="font-medium text-slate-600">{reminder.strength}</span>
                    </p>
                    <p className="text-sm text-slate-600">{reminderText(reminder, today)}</p>
                  </li>
                ))}
              </ul>
            )}
          </article>
        );
      })}

      {removing && (
        <ConfirmDialog
          title={`Remove this ${KINDS[removing.kind].toLowerCase()}?`}
          message={`Calls stop asking ${parentName} about it, and what was read is deleted here.`}
          confirmLabel="Remove"
          onConfirm={async () => {
            await api.deleteDocument(parentId, removing.id);
            setNotice("Removed.");
            await load();
            onChanged();
          }}
          onClose={() => setRemoving(null)}
        />
      )}
    </div>
  );
}
