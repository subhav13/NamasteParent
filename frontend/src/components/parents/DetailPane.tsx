"use client";

import { ArrowLeft, Pencil, Trash2 } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { flushSync } from "react-dom";
import { api } from "@/lib/api";
import { languageName } from "@/lib/languages";
import { DEFAULT_TIME_ZONE } from "@/lib/schedule";
import type { CallLog, Parent } from "@/lib/types";
import { useCallLogs } from "@/lib/useCallLogs";
import { useClock } from "@/lib/useClock";
import { useDocuments } from "@/lib/useDocuments";
import { useQuestions } from "@/lib/useQuestions";
import { AskForMe } from "../brief/AskForMe";
import { CallAboutThis } from "../brief/CallAboutThis";
import { WeekGrid } from "../brief/WeekGrid";
import { HealthTrends } from "../HealthTrends";
import { CallHistory } from "../history/CallHistory";
import { Medicines } from "../prescriptions/Medicines";
import { styles } from "../ui/styles";

interface Props {
  parent: Parent;
  readingLanguage: string;
  refreshKey: number;
  onBack: () => void;
  onEdit: () => void;
  onDelete: () => void;
  onCallSettled: () => void;
  onDocumentsChanged: () => void;
  /** The newest call of this history, for the parent's card. */
  onLatestCall: (parentId: string, log: CallLog) => void;
}

const TABS = [
  { id: "history", label: "Call history" },
  { id: "trends", label: "Trends" },
  { id: "medicines", label: "Medicines" },
] as const;

export function DetailPane(props: Props) {
  const { parent, readingLanguage, refreshKey, onBack, onEdit, onDelete, onCallSettled } = props;
  const { onDocumentsChanged, onLatestCall } = props;
  const [tab, setTab] = useState<(typeof TABS)[number]["id"]>("history");
  const { logs, loadedAt, error, reload, addTranslation } = useCallLogs(parent.id, readingLanguage, refreshKey, onCallSettled);
  const [now, readClock] = useClock(loadedAt);
  // One copy of the documents, for the card and for the Medicines tab.
  const care = useDocuments(parent.id);
  const reminders = useMemo(
    () => (care.documents ?? []).filter(({ status }) => status === "confirmed").flatMap((document) => document.reminders),
    [care.documents],
  );
  const zone = parent.timezone || DEFAULT_TIME_ZONE;
  const latest = logs?.[0];
  // A call that ends, and the check that follows it, may answer a question.
  const asked = useQuestions(parent.id, `${latest?.id} ${latest?.status} ${latest?.evidence_pending}`);
  const reloadAll = () => {
    reload();
    void asked.reload();
  };

  function showCall(callId: string) {
    flushSync(() => setTab("history"));
    const call = document.getElementById(`call-${callId}`);
    call?.querySelector("[data-transcript] details")?.setAttribute("open", "");
    call?.scrollIntoView({ block: "start" });
    call?.focus({ preventScroll: true });
  }

  useEffect(() => {
    if (latest) onLatestCall(parent.id, latest);
  }, [latest, parent.id, onLatestCall]);

  return (
    <section aria-label={`Details for ${parent.name}`} className="space-y-4">
      <button type="button" className={`${styles.quiet} lg:hidden`} onClick={onBack}>
        <ArrowLeft size={16} aria-hidden="true" /> All family members
      </button>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="min-w-0">
          <h2 className="break-words text-2xl font-extrabold text-brand-navy">{parent.name}</h2>
          <p className="text-sm text-slate-600">
            {parent.phone_number} · Calls in {languageName(parent.language)}
          </p>
        </div>
        <div className="flex gap-2">
          <button type="button" className={styles.secondary} onClick={onEdit}>
            <Pencil size={16} aria-hidden="true" /> Edit
          </button>
          <button type="button" className={styles.secondary} onClick={onDelete}>
            <Trash2 size={16} aria-hidden="true" /> Delete
          </button>
        </div>
      </div>

      <CallAboutThis
        parent={parent}
        logs={logs}
        historyFailed={Boolean(error)}
        reminders={reminders}
        now={now}
        readClock={readClock}
        onGoalChanged={onDocumentsChanged}
        returned={asked.questions?.filter(({ status }) => status === "returned")}
        onAsked={(id) => void api.removeQuestion(parent.id, id).then(asked.reload, () => {})}
      />
      <AskForMe
        parent={parent}
        questions={asked.questions}
        loadError={asked.error}
        reload={() => void asked.reload()}
        calls={logs?.map(({ id }) => id) ?? []}
        onShowCall={showCall}
      />
      {logs && <WeekGrid parent={parent} logs={logs} now={now} />}

      <div className="flex flex-wrap gap-2" role="group" aria-label="View">
        {TABS.map(({ id, label }) => (
          <button key={id} type="button" aria-pressed={tab === id} className={tab === id ? styles.primary : styles.secondary} onClick={() => setTab(id)}>
            {label}
          </button>
        ))}
      </div>

      {tab === "history" && (
        <CallHistory
          parent={parent}
          timeZone={zone}
          readingLanguage={readingLanguage}
          logs={logs}
          error={error}
          reload={reloadAll}
          onTranslated={addTranslation}
        />
      )}
      {tab === "trends" && <HealthTrends parentId={parent.id} takesMedicines={parent.takes_medications || parent.medicines_confirmed} />}
      {tab === "medicines" && (
        <Medicines
          parentId={parent.id}
          parentName={parent.name}
          timeZone={zone}
          care={care}
          onChanged={() => {
            reload();
            onDocumentsChanged();
          }}
        />
      )}
    </section>
  );
}
