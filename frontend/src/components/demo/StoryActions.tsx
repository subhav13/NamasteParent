"use client";

import Link from "next/link";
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
