"use client";

import { useRouter } from "next/navigation";
import { useEffect, useSyncExternalStore } from "react";
import { session } from "./session";

/** Returns true while this browser holds a sign-in; otherwise sends the visitor to /login. */
export function useRequireSession(): boolean {
  const router = useRouter();
  const signedIn = useSyncExternalStore(
    session.subscribe,
    () => session.get() !== null,
    () => false, // the exported page is built with nobody signed in
  );

  useEffect(() => {
    // Read again: on the first render in the browser, `signedIn` still has the built value.
    if (!session.get()) router.replace("/login");
  }, [signedIn, router]);

  return signedIn;
}
