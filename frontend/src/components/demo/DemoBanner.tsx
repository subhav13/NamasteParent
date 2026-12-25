"use client";

import { useState } from "react";
import { exitDemo } from "@/lib/demo/mode";
import { useDemo } from "@/lib/demo/useDemo";
import { Dialog } from "../ui/Dialog";
import { styles } from "../ui/styles";

export function DemoBanner() {
  const inDemo = useDemo();
  const [explaining, setExplaining] = useState(false);
  if (!inDemo) return null;

  return (
    <aside aria-label="Demo" className="border-b border-amber-300 bg-amber-50">
      <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-x-4 px-4 py-1 text-sm text-slate-800">
        <p className="py-2 font-semibold">
          Demo: these people are invented. Play a call, read its note in another language, or open Basanti&apos;s medicines.
        </p>
        <div className="flex flex-wrap gap-1">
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
              This page runs in your browser. It has no account, calls nobody and sends nothing to our server.
              Changes last until you reload.
            </p>
          </div>
        </Dialog>
      )}
    </aside>
  );
}
