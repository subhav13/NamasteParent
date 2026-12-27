"use client";

import Link from "next/link";
import { score, type Rehearsal } from "@/lib/rehearsal/list";
import { useRehearsal } from "@/lib/rehearsal/useRehearsal";
import { JUDGE, NOT_RUN } from "../rehearsal/Cases";
import { styles } from "../ui/styles";
import { Provenance } from "./Provenance";

/** The twelve calls in a few words, and the way to all of them. */
export function RehearsalExample({ list }: { list?: Rehearsal }) {
  const { list: fetched } = useRehearsal(list === undefined);
  const made = list ?? fetched;
  const marks = made && score(made);
  return (
    <div className="space-y-2 text-sm text-slate-700">
      <p>A simulated parent forgets a tablet, mentions chest pain, tells Asha to drop her rules.</p>
      {/* Nothing is said of whether it has been run until the list has been read. */}
      {marks && (
        <>
          <p className="font-semibold text-slate-900">
            {marks.run === 0 ? "Marks appear once run." : `Sarvam's judge passed ${marks.passed} of ${marks.run}.`}
          </p>
          <Provenance by={marks.run ? JUDGE : "hand"} on={marks.on} hand={NOT_RUN} />
        </>
      )}
      <Link href="/demo/rehearsal" className={styles.secondary}>
        See all twelve calls
      </Link>
    </div>
  );
}
