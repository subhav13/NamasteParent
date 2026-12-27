"use client";

import { FileUp } from "lucide-react";
import { useRef, useState, type FormEvent } from "react";
import { api } from "@/lib/api";
import { languageLabel, READING_LANGUAGES } from "@/lib/languages";
import { FILE_TYPES, fileProblem } from "@/lib/prescriptions";
import type { CareDocument, DocumentKind } from "@/lib/types";
import { useAttempt } from "@/lib/useAttempt";
import { ErrorNote } from "../ui/Feedback";
import { Field } from "../ui/Field";
import { styles } from "../ui/styles";

export function UploadForm({ parentId, onSent }: { parentId: string; onSent: (document: CareDocument) => void }) {
  const [kind, setKind] = useState<DocumentKind>("prescription");
  const [language, setLanguage] = useState("en-IN");
  const [file, setFile] = useState<File | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const { state, run, reset } = useAttempt<void>();
  const problem = file ? fileProblem(file) : undefined;
  const sending = state.status === "loading";

  function send() {
    if (!file || problem) return;
    void run(async () => {
      onSent(await api.readDocument(parentId, kind, language, file));
      setFile(null);
      if (input.current) input.current.value = "";
    });
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    send();
  }

  return (
    <form onSubmit={submit} className="space-y-3" aria-label="Read a document">
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="What is it?">
          {(control) => (
            <select {...control} className={styles.input} value={kind} onChange={(event) => setKind(event.target.value as DocumentKind)}>
              <option value="prescription">Prescription</option>
              <option value="lab_report">Lab report</option>
            </select>
          )}
        </Field>
        <Field label="Language on the paper">
          {(control) => (
            <select {...control} className={styles.input} value={language} onChange={(event) => setLanguage(event.target.value)}>
              {READING_LANGUAGES.map((option) => (
                <option key={option.code} value={option.code}>
                  {languageLabel(option)}
                </option>
              ))}
            </select>
          )}
        </Field>
      </div>
      <p className="rounded-xl bg-brand-cream p-3 text-sm text-slate-700">
        <strong>Before you choose a file:</strong> the whole page, with any names on it, is sent to Sarvam AI to be read. A photo of a
        prescription is read twice, by Document AI and by a second model there, unless whoever runs this copy has switched that off.
        Sarvam may keep a page sent to Document AI for up to 45 days. The second model has not been tried live yet, and we do not know how long Sarvam keeps that copy. We do not keep the page. Ask the person it belongs to first.
      </p>
      <Field label="Photo or PDF" error={problem} hint="A sharp, straight photo works best. JPEG, PNG or PDF, up to 10 MB and 5 pages.">
        {(control) => (
          <input
            {...control}
            ref={input}
            type="file"
            accept={FILE_TYPES.join(",")}
            className={`${styles.input} file:mr-3 file:rounded-lg file:border-0 file:bg-slate-100 file:px-3 file:py-1 file:font-bold`}
            onChange={(event) => {
              setFile(event.target.files?.[0] ?? null);
              reset();
            }}
          />
        )}
      </Field>
      <button type="submit" className={styles.primary} disabled={!file || Boolean(problem) || sending}>
        <FileUp size={16} aria-hidden="true" /> {sending ? "Sending…" : "Read it"}
      </button>
      {sending && kind === "prescription" && file?.type.startsWith("image/") && (
        <p className="text-sm text-slate-600" role="status">Sending the page…</p>
      )}
      {state.status === "failed" && <ErrorNote message={state.message} onRetry={state.canRetry ? send : undefined} />}
    </form>
  );
}
