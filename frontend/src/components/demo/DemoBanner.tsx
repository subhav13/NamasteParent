"use client";

import Link from "next/link";
import { useState } from "react";
import { exitDemo } from "@/lib/demo/mode";
import { QUOTES_BY_HAND } from "@/lib/demo/server";
import { useDemo } from "@/lib/demo/useDemo";
import { Dialog } from "../ui/Dialog";
import { styles } from "../ui/styles";

export function DemoBanner({ inStory = false }: { inStory?: boolean }) {
  const inDemo = useDemo();
  const [explaining, setExplaining] = useState(false);
  if (!inDemo) return null;

  return (
    <aside aria-label="Demo" className="border-b border-amber-300 bg-amber-50">
      <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-x-4 px-4 py-1 text-sm text-slate-800">
        <p className="py-2 font-semibold">
          {inStory
            ? "People are invented. Older dose reports are unverified."
            : "Demo: these people are invented. Older dose reports are unverified. New calls never mark doses taken."}
        </p>
        <div className="flex flex-wrap gap-1">
          {!inStory && (
            <Link href="/demo" className={styles.quiet}>
              Follow the story
            </Link>
          )}
          <button type="button" className={styles.quiet} onClick={() => setExplaining(true)}>
            How this was made
          </button>
          <button type="button" className={styles.secondary} onClick={exitDemo}>
            Exit demo
          </button>
        </div>
      </div>
      {explaining && (
        <Dialog title="How this demo was made" onClose={() => setExplaining(false)}>
          <div className="space-y-3 text-sm text-slate-700">
            <p>
              Sunita, Meenakshi and Basanti do not exist. We wrote what each of them would mention, and a
              computer voice spoke it on a real check-in call, without a phone line.
            </p>
            <p>
              The rest is real output that nobody edited, mistakes included: Saaras heard them, Sarvam 105B
              replied and wrote the notes, Bulbul spoke, Mayura translated, and Document AI read a prescription
              that we drew. In the recordings, only the time our script took to prepare the parent&apos;s words
              is cut out.
            </p>
            <p>
              Ours, and labelled where they appear: the English under each recorded turn (no Sarvam model wrote it,
              and no fluent speaker has checked it), the answers about each dose in two calls made before the app
              saved them,{QUOTES_BY_HAND && " the lines quoted from the calls (the model that picks them has not been run),"}{" "}
              the sample voice note and the question it makes, and the days the family already rang. The requests under &quot;For engineers&quot; were captured from the
              code with stand-ins for Sarvam.
            </p>
            <p>
              The calls are older than today&apos;s medicine rule. Now, once a medicine comes up, Asha says only fixed
              lines. New calls never mark a dose taken. “Taken” here is a historical report, never proof.
              A reply today would show as asked, not verified. Please check with your parent.
            </p>
            <p>
              This page runs in your browser. It has no account, calls nobody and sends nothing to our server, unless this copy lets visitors talk to Asha and you choose to.
              Changes last until you reload.
            </p>
          </div>
        </Dialog>
      )}
    </aside>
  );
}
