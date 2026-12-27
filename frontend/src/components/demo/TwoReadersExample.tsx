"use client";

import { useId, useState } from "react";
import raw from "@/lib/demo/second_reading.json";
import { longDate, READERS } from "@/lib/prescriptions";
import type { Choice, ReadMedicine } from "@/lib/types";
import { ReaderChoice } from "../prescriptions/ReaderChoice";
import { Provenance } from "./Provenance";

/** A second reading of Basanti's prescription, and what the server's rules make of it. */
export interface Second {
  by: string;
  on?: string;
  compared: ReadMedicine[];
  also: string[];
}

/**
 * The first reading is the demo's own, which Document AI made. `second_reading.json` keeps two
 * second readings, both compared by `scripts/rebuild_demo.py` with the server's own rules.
 * `recorded` is what a model really read, saved by `scripts/check_second_reader_live.py
 * --save-demo`; it is null until then. `example` is written by us, with one difference put in, so
 * that there is always a choice to make, however well a model read the page.
 */
export const readings = raw as unknown as { recorded: Second | null; example: Second };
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

/** What a model made of this very page, in one short sentence, however it went. */
function Recorded({ by, on, compared, also }: Second) {
  const apart = [...compared.filter((row) => row.check !== "same").map((row) => row.name), ...also];
  return (
    <p className="font-semibold text-slate-900">
      {READERS[by] ?? by} read this page{on ? ` on ${longDate(on)}` : ""}:{" "}
      {apart.length > 1
        ? `it differed on ${apart.length} lines.`
        : apart.length
          ? `it differed on ${apart[0]}.`
          : "every line the same."}
    </p>
  );
}

/** One difference to settle, as the family would, and what the other lines came to. */
export function TwoReadersExample({ recorded, example }: Partial<typeof readings>) {
  const model = recorded === undefined ? readings.recorded : recorded;
  const { by, compared, also } = example ?? readings.example;
  const [choice, setChoice] = useState<Choice>();
  const group = useId();
  const [differing, ...more] = compared.filter((row) => row.check === "differ");
  const same = compared.filter((row) => row.check === "same").length;
  const missed = compared.filter((row) => row.check === "only_first");
  return (
    <div className="space-y-2 text-sm text-slate-700">
      <Paper />
      {model && <Recorded {...model} />}
      {differing?.other && (
        <>
          <ReaderChoice
            group={group}
            first={differing}
            second={differing.other}
            secondReader="Our example, not a model" // never a model's name on words it did not write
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
      <Provenance by={by} tried={model !== null} />
    </div>
  );
}
