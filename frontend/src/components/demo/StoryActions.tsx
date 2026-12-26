"use client";

import Link from "next/link";
import type { ReactNode, SyntheticEvent } from "react";
import { demo } from "@/lib/demo/mode";
import { styles } from "../ui/styles";
import { CaptionedCall } from "./CaptionedCall";

/** What is in reach from every step: the whole call, and the dashboard. */
export function StoryActions() {
  return (
    <>
      <CaptionedCall callKey="basanti-1" label="Play the whole call" compact />
      <Link href="/dashboard" className={styles.beside} onClick={() => demo.start()}>
        Go to the dashboard
      </Link>
    </>
  );
}

function pauseOthers({ currentTarget, target }: SyntheticEvent) {
  for (const player of currentTarget.querySelectorAll("audio")) if (player !== target) player.pause();
}

/** One sound at a time: starting a recording stops whichever was playing inside. */
export function OnePlayer({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <div className={className} onPlayCapture={pauseOthers}>
      {children}
    </div>
  );
}
