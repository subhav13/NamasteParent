"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";
import { Brand } from "@/components/BrandLogo";
import { ErrorNote, StatusNote } from "@/components/ui/Feedback";
import { Field } from "@/components/ui/Field";
import { styles } from "@/components/ui/styles";
import { googleSignInEnabled } from "@/lib/signInOptions";
import { getSupabase } from "@/lib/supabase";

export default function LoginPage() {
  const router = useRouter();
  const [creating, setCreating] = useState(false);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  useEffect(() => {
    getSupabase()
      .auth.getSession()
      .then(({ data }) => {
        if (data.session) router.replace("/dashboard");
      });
  }, [router]);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    setNotice("");
    const auth = getSupabase().auth;
    const credentials = { email: email.trim(), password };
    const { data, error: failure } = creating
      ? await auth.signUp({
          ...credentials,
          options: { emailRedirectTo: `${window.location.origin}/dashboard` },
        })
      : await auth.signInWithPassword(credentials);
    if (failure) setError(failure.message);
    else if (data.session) router.replace("/dashboard");
    else setNotice("Check your email and follow the link to confirm your account.");
    setBusy(false);
  }

  async function signInWithGoogle() {
    setError("");
    const { error: failure } = await getSupabase().auth.signInWithOAuth({
      provider: "google",
      options: { redirectTo: `${window.location.origin}/dashboard` },
    });
    if (failure) setError(failure.message);
  }

  return (
    <main className="mx-auto flex min-h-dvh max-w-sm flex-col justify-center gap-5 px-4 py-10">
      <div className="text-center">
        <Brand />
      </div>
      <div className={`${styles.card} space-y-4`}>
        <h1 className="text-2xl font-extrabold text-brand-navy">
          {creating ? "Create your account" : "Sign in"}
        </h1>
        {error && <ErrorNote message={error} />}
        <StatusNote message={notice} />
        <form onSubmit={submit} className="space-y-4">
          <Field label="Email">
            {(control) => (
              <input {...control} type="email" required autoComplete="email" className={styles.input} value={email} onChange={(event) => setEmail(event.target.value)} />
            )}
          </Field>
          <Field label="Password" hint={creating ? "At least 8 characters." : undefined}>
            {(control) => (
              <input {...control} type="password" required minLength={creating ? 8 : undefined} autoComplete={creating ? "new-password" : "current-password"} className={styles.input} value={password} onChange={(event) => setPassword(event.target.value)} />
            )}
          </Field>
          <button type="submit" className={`${styles.primary} w-full`} disabled={busy}>
            {busy ? "Please wait…" : creating ? "Create account" : "Sign in"}
          </button>
        </form>
        {googleSignInEnabled() && (
          <button type="button" className={`${styles.secondary} w-full`} onClick={signInWithGoogle}>
            Continue with Google
          </button>
        )}
        <button type="button" className={`${styles.quiet} w-full`} onClick={() => { setCreating(!creating); setError(""); setNotice(""); }}>
          {creating ? "I already have an account" : "Create a new account"}
        </button>
      </div>
      <p className="text-center text-sm text-slate-600">
        <Link href="/privacy" className="inline-flex min-h-11 items-center underline">
          What this app stores
        </Link>
      </p>
    </main>
  );
}
