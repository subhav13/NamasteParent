"use client";

import { LogOut, Plus, Settings } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { Brand } from "@/components/BrandLogo";
import { LanguageBar } from "@/components/demo/LanguageBar";
import { MoreThings } from "@/components/demo/MoreThings";
import { AddParentSlideOver } from "@/components/parents/AddParentSlideOver";
import { DetailPane } from "@/components/parents/DetailPane";
import { ParentListCard } from "@/components/parents/ParentListCard";
import { SchedulePanel } from "@/components/parents/SchedulePanel";
import { TalkToAsha } from "@/components/rehearsal/TalkToAsha";
import { TranslateCard } from "@/components/translate/TranslateCard";
import { ConfirmDialog } from "@/components/ui/ConfirmDialog";
import { Dialog } from "@/components/ui/Dialog";
import { ErrorNote, Loading, StatusNote } from "@/components/ui/Feedback";
import { styles } from "@/components/ui/styles";
import { api, signOut } from "@/lib/api";
import { useDemo } from "@/lib/demo/useDemo";
import { DEFAULT_CALL_LANGUAGE, DEFAULT_READING_LANGUAGE } from "@/lib/languages";
import type { CallLog, Parent } from "@/lib/types";
import { useRequireSession } from "@/lib/useRequireSession";

type Overlay = { kind: "add" } | { kind: "edit" | "schedule" | "delete"; parent: Parent } | null;

export default function DashboardPage() {
  const ready = useRequireSession();
  const inDemo = useDemo();
  const [parents, setParents] = useState<Parent[] | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [overlay, setOverlay] = useState<Overlay>(null);
  const [refreshKey, setRefreshKey] = useState(0);
  const [readingLanguage, setReadingLanguage] = useState(DEFAULT_READING_LANGUAGE);
  // The newest call of each history that has been open, so that its card shows the same words.
  const [openCalls, setOpenCalls] = useState<Record<string, CallLog>>({});
  const onLatestCall = useCallback(
    (parentId: string, log: CallLog) => setOpenCalls((calls) => ({ ...calls, [parentId]: log })),
    [],
  );

  const load = useCallback(
    () =>
      api.listParents().then(
        (rows) => {
          setParents(rows);
          setError("");
        },
        (cause: Error) => setError(cause.message),
      ),
    [],
  );

  useEffect(() => {
    if (ready) void load();
  }, [ready, load]);

  useEffect(() => {
    if (!ready) return;
    api.getProfile().then(
      (profile) => setReadingLanguage(profile.reading_language),
      () => {}, // English until it can be read
    );
  }, [ready]);

  if (!ready) return <Loading label="Checking your sign-in…" />;

  const selected = parents?.find((parent) => parent.id === selectedId);
  // On wide screens the detail side shows the first member until one is picked.
  const shown = selected ?? parents?.[0];
  const current =
    overlay && overlay.kind !== "add"
      ? (parents?.find((parent) => parent.id === overlay.parent.id) ?? overlay.parent)
      : undefined;
  const close = () => setOverlay(null);
  const callPlaced = () => {
    setRefreshKey((key) => key + 1);
    void load();
  };

  return (
    <div className="mx-auto max-w-6xl px-4 pb-12">
      <header className="flex flex-wrap items-center justify-between gap-2 py-4">
        <Brand href="/dashboard" />
        <nav aria-label="Account" className="flex gap-1">
          <Link href="/dashboard/settings" className={styles.quiet}>
            <Settings size={18} aria-hidden="true" /> Settings
          </Link>
          {!inDemo && (
            <button type="button" className={styles.quiet} onClick={signOut}>
              <LogOut size={18} aria-hidden="true" /> Sign out
            </button>
          )}
        </nav>
      </header>

      <main className="space-y-4">
        {inDemo && (
          <LanguageBar
            value={readingLanguage}
            onChange={(code) => {
              setReadingLanguage(code);
              setOpenCalls({});
              callPlaced();
            }}
          />
        )}
        {inDemo && <MoreThings />}
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h1 className="text-2xl font-extrabold text-brand-navy">Your family</h1>
          {parents && parents.length > 0 && (
            <button type="button" className={styles.primary} onClick={() => setOverlay({ kind: "add" })}>
              <Plus size={18} aria-hidden="true" /> Add parent
            </button>
          )}
        </div>
        <StatusNote message={notice} />
        {error && <ErrorNote message={error} onRetry={load} />}
        {!parents && !error && <Loading label="Loading your family…" />}

        {parents?.length === 0 && (
          <div className={`${styles.card} mx-auto max-w-lg space-y-3 text-center`}>
            <h2 className="text-xl font-extrabold text-brand-navy">Start with one person</h2>
            <p className="text-sm text-slate-600">
              Ask a parent or elder if they would like a short daily check-in call. Once they agree, add
              them here and pick a time.
            </p>
            <button type="button" className={styles.primary} onClick={() => setOverlay({ kind: "add" })}>
              <Plus size={18} aria-hidden="true" /> Add parent
            </button>
          </div>
        )}

        {parents && shown && (
          <div className="grid grid-cols-1 items-start gap-6 lg:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
            <ul className={`space-y-4 ${selected ? "hidden lg:block" : ""}`}>
              {parents.map((parent) => (
                <li key={parent.id}>
                  <ParentListCard
                    parent={parent}
                    openCall={openCalls[parent.id]}
                    selected={parent.id === selectedId}
                    onSelect={() => setSelectedId(parent.id)}
                    onSchedule={() => setOverlay({ kind: "schedule", parent })}
                    onCallPlaced={() => {
                      setSelectedId(parent.id);
                      callPlaced();
                    }}
                  />
                </li>
              ))}
            </ul>
            <div className={selected ? "" : "hidden lg:block"}>
              <DetailPane
                key={shown.id}
                parent={shown}
                readingLanguage={readingLanguage}
                refreshKey={refreshKey}
                onBack={() => setSelectedId(null)}
                onEdit={() => setOverlay({ kind: "edit", parent: shown })}
                onDelete={() => setOverlay({ kind: "delete", parent: shown })}
                onCallSettled={load}
                onDocumentsChanged={load}
                onLatestCall={onLatestCall}
              />
            </div>
          </div>
        )}

        {parents && !inDemo && (
          <div className="mx-auto max-w-2xl pt-2">
            <TalkToAsha />
          </div>
        )}

        {parents && (
          <div className="mx-auto max-w-2xl pt-2">
            <TranslateCard readingLanguage={readingLanguage} theirLanguage={shown?.language ?? DEFAULT_CALL_LANGUAGE} />
          </div>
        )}
      </main>

      {(overlay?.kind === "add" || overlay?.kind === "edit") && (
        <AddParentSlideOver
          parent={current}
          onClose={close}
          onSaved={(message) => {
            setNotice(message);
            close();
            void load();
          }}
        />
      )}
      {overlay?.kind === "schedule" && current && (
        <Dialog title={`Calls for ${current.name}`} onClose={close}>
          <SchedulePanel parent={current} onChanged={load} />
        </Dialog>
      )}
      {overlay?.kind === "delete" && current && (
        <ConfirmDialog
          title={`Delete ${current.name}?`}
          message="Scheduled calls stop and this person is removed from your dashboard."
          confirmLabel="Delete"
          onConfirm={async () => {
            await api.deleteParent(current.id);
            setSelectedId(null);
            setNotice(`${current.name} has been deleted.`);
            await load();
          }}
          onClose={close}
        />
      )}
    </div>
  );
}
