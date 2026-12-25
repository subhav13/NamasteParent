"use client";

import { useRouter } from "next/navigation";
import { useEffect, useSyncExternalStore } from "react";
import { demo } from "./demo/mode";
import { session } from "./session";

const allowedIn = () => demo.isOn() || session.get() !== null;

/** Returns true while this browser holds a sign-in or shows the demo; otherwise sends the visitor to /login. */
export function useRequireSession(): boolean {
  const router = useRouter();
  const signedIn = useSyncExternalStore(
    session.subscribe,
    allowedIn,
    () => false, // the exported page is built with nobody signed in
  );

  useEffect(() => {
    // Read again: on the first render in the browser, `signedIn` still has the built value.
    if (!allowedIn()) router.replace("/login");
  }, [signedIn, router]);

  return signedIn;
}
