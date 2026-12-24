"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { getSupabase } from "./supabase";

/** Returns true once a signed-in session is confirmed; otherwise sends the visitor to /login. */
export function useRequireSession(): boolean {
  const router = useRouter();
  const [ready, setReady] = useState(false);

  useEffect(() => {
    const auth = getSupabase().auth;
    let cancelled = false;
    auth.getSession().then(({ data }) => {
      if (cancelled) return;
      if (data.session) setReady(true);
      else router.replace("/login");
    });
    const { data } = auth.onAuthStateChange((event) => {
      if (event === "SIGNED_OUT") router.replace("/login");
    });
    return () => {
      cancelled = true;
      data.subscription.unsubscribe();
    };
  }, [router]);

  return ready;
}
