"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";
import { Brand } from "@/components/BrandLogo";
import { ErrorNote } from "@/components/ui/Feedback";
import { Field } from "@/components/ui/Field";
import { styles } from "@/components/ui/styles";
import { api } from "@/lib/api";
import { demo } from "@/lib/demo/mode";
import { HAS_SERVER, RUN_YOUR_OWN } from "@/lib/hosting";
import { session } from "@/lib/session";
import { useHydrated } from "@/lib/useHydrated";

export default function LoginPage() {
  const router = useRouter();
  const [creating, setCreating] = useState(false);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const ready = useHydrated();

  useEffect(() => {
    demo.stop(); // whoever comes here wants their own account
    if (session.get()) router.replace("/dashboard");
  }, [router]);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      await (creating ? api.register : api.signIn)(email.trim(), password);
      router.replace("/dashboard");
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Sign-in failed. Please try again.");
      setBusy(false);
    }
  }

  return (
    <main className="mx-auto flex min-h-dvh max-w-sm flex-col justify-center gap-5 px-4 py-10">
      <div className="text-center">
        <Brand />
      </div>
      {HAS_SERVER ? (
        <div className={`${styles.card} space-y-4`}>
          <h1 className="text-2xl font-extrabold text-brand-navy">
            {creating ? "Create your account" : "Sign in"}
          </h1>
          {error && <ErrorNote message={error} />}
          {/* Nothing here can be filled in or sent until the page can answer it: see useHydrated. */}
          <fieldset disabled={!ready} className="space-y-4">
            <form onSubmit={submit} className="space-y-4">
              <Field label="Email">
                {(control) => (
                  <input {...control} type="email" required autoComplete="email" className={styles.input} value={email} onChange={(event) => setEmail(event.target.value)} />
                )}
              </Field>
              <Field label="Password" hint={creating ? "At least 8 characters." : undefined}>
                {(control) => (
                  <input {...control} type="password" required minLength={creating ? 8 : undefined} maxLength={128} autoComplete={creating ? "new-password" : "current-password"} className={styles.input} value={password} onChange={(event) => setPassword(event.target.value)} />
                )}
              </Field>
              <button type="submit" className={`${styles.primary} w-full`} disabled={busy}>
                {busy ? "Please wait…" : creating ? "Create account" : "Sign in"}
              </button>
            </form>
            <button type="button" className={`${styles.quiet} w-full`} onClick={() => { setCreating(!creating); setError(""); }}>
              {creating ? "I already have an account" : "Create a new account"}
            </button>
          </fieldset>
        </div>
      ) : (
        <div className={`${styles.card} space-y-4`}>
          <h1 className="text-2xl font-extrabold text-brand-navy">Run your own copy</h1>
          <p className="text-base text-slate-700">This copy shows the demo. Sign-in needs a server of your own.</p>
          <a href={RUN_YOUR_OWN} className={`${styles.primary} w-full`}>
            How to run it
          </a>
        </div>
      )}
      <Link href="/demo" className={styles.secondary}>
        Just looking? Try the demo
      </Link>
      <p className="text-center text-sm text-slate-600">
        <Link href="/privacy" className="inline-flex min-h-11 items-center underline">
          What this app stores
        </Link>
      </p>
    </main>
  );
}
