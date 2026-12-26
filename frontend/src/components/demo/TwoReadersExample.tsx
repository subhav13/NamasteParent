"use client";

import { useId, useState } from "react";
import raw from "@/lib/demo/second_reading.json";
import { READERS } from "@/lib/prescriptions";
import type { Choice, ReadMedicine } from "@/lib/types";
import { ReaderChoice } from "../prescriptions/ReaderChoice";
import { Provenance } from "./Provenance";

/**
 * Basanti's prescription as two readers saw it. The first reading is the demo's own, which Document
 * AI made. The second is in `second_reading.json`: written by hand, with one difference put in,
 * until `scripts/check_second_reader_live.py --save-demo` saves what a model really read.
 * `scripts/rebuild_demo.py` compares the two with the server's own rules.
 */
export const exhibit = raw as unknown as { by: string; on: string | null; compared: ReadMedicine[]; also: string[] };

/** The three lines of the paper, cut from the picture of it. */
function Paper() {
  return (
    <div className="aspect-[960/315] overflow-hidden rounded-xl border border-slate-200">
      {/* eslint-disable-next-line @next/next/no-img-element -- a plain file on a static site */}
      <img
        src="/demo/prescription.png"
        alt="The invented paper: Metformin 500 mg, Amlodipine 5 mg, Paracetamol 650 mg"
        className="-ml-[10.42%] -mt-[55.21%] block w-[165.42%] max-w-none"
      />
    </div>
  );
}

const lines = (count: number) => (count === 1 ? "line" : "lines");

/** One difference to settle, as the family would, and what the other lines came to. */
export function TwoReadersExample() {
  const { by, on, compared, also } = exhibit;
  const [choice, setChoice] = useState<Choice>();
  const group = useId();
  // Never a model's name on words a model did not write.
  const second = by === "hand" ? "Our example, not a model" : (READERS[by] ?? by);
  const [differing, ...more] = compared.filter((row) => row.check === "differ");
  const same = compared.filter((row) => row.check === "same").length;
  const missed = compared.filter((row) => row.check === "only_first");
  return (
    <div className="space-y-2 text-sm text-slate-700">
      <Paper />
      {differing?.other && (
        <>
          <ReaderChoice
            group={group}
            first={differing}
            second={differing.other}
            secondReader={second}
            differs={differing.differs ?? []}
            value={choice}
            onChange={setChoice}
          />
          <p aria-live="polite" className="font-semibold text-slate-900">
            {!choice
              ? "Confirm stays off until you choose."
              : choice === "typed"
                ? "In the app, you would type the line."
                : "Confirm would now be on."}
          </p>
        </>
      )}
      {more.length > 0 && <p>{`${more.length} more ${lines(more.length)} to settle.`}</p>}
      {same > 0 && <p>{`${same} ${differing ? "other " : ""}${lines(same)} read the same.`}</p>}
      {missed.map((row) => (
        <p key={row.name}>Only one reader saw {row.name}.</p>
      ))}
      {also.map((name) => (
        <p key={name}>
          One reader also saw <q>{name}</q>.
        </p>
      ))}
      <Provenance by={by} on={on ?? undefined} />
    </div>
  );
}
