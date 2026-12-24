"use client";

import { ArrowLeft } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { Brand } from "@/components/BrandLogo";
import { ProfileForm } from "@/components/settings/ProfileForm";
import { ConfirmDialog } from "@/components/ui/ConfirmDialog";
import { ErrorNote, Loading } from "@/components/ui/Feedback";
import { styles } from "@/components/ui/styles";
import { api, signOut } from "@/lib/api";
import type { Profile } from "@/lib/types";
import { useRequireSession } from "@/lib/useRequireSession";

export default function SettingsPage() {
  const ready = useRequireSession();
  const [profile, setProfile] = useState<Profile | null>(null);
  const [error, setError] = useState("");
  const [confirming, setConfirming] = useState(false);

  const load = useCallback(
    () =>
      api.getProfile().then(
        (data) => {
          setProfile(data);
          setError("");
        },
        (cause: Error) => setError(cause.message),
      ),
    [],
  );

  useEffect(() => {
    if (ready) void load();
  }, [ready, load]);

  if (!ready) return <Loading label="Checking your sign-in…" />;

  return (
    <div className="mx-auto max-w-xl px-4 pb-12">
      <header className="flex flex-wrap items-center justify-between gap-2 py-4">
        <Brand href="/dashboard" />
        <Link href="/dashboard" className={styles.quiet}>
          <ArrowLeft size={18} aria-hidden="true" /> Dashboard
        </Link>
      </header>
      <main className="space-y-5">
        <h1 className="text-2xl font-extrabold text-brand-navy">Settings</h1>
        {error && <ErrorNote message={error} onRetry={load} />}
        {!profile && !error && <Loading label="Loading your profile…" />}
        {profile && <ProfileForm profile={profile} />}
        <section className={`${styles.card} space-y-3 border-red-200`}>
          <h2 className="text-lg font-extrabold text-red-800">Delete account</h2>
          <p className="text-sm text-slate-600">Calls stop and your account is removed. This cannot be undone.</p>
          <button type="button" className={styles.danger} onClick={() => setConfirming(true)}>
            Delete my account
          </button>
        </section>
      </main>
      {confirming && (
        <ConfirmDialog
          title="Delete your account?"
          message="All scheduled calls stop and you will be signed out. This cannot be undone."
          confirmLabel="Delete account"
          onConfirm={async () => {
            await api.deleteAccount();
            await signOut();
          }}
          onClose={() => setConfirming(false)}
        />
      )}
    </div>
  );
}
