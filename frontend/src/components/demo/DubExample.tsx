import Link from "next/link";
import saved from "../../../public/demo/dubs.json";
import { offers, type DubList } from "@/lib/demo/dubs";
import moment from "@/lib/demo/moment.json";
import { useDubs } from "@/lib/demo/useDubs";
import { Provenance } from "./Provenance";

const inWords = new Intl.ListFormat("en", { type: "conjunction" });

/** How the moment is dubbed, drawn from the clip's own clock, and what there is to hear. */
export function DubExample({ list }: { list?: DubList }) {
  const fetched = useDubs(list === undefined);
  const made = list ?? fetched;
  // Who speaks when is the clip's, and is drawn at once. What there is to hear is asked for.
  const turns = (made ?? (saved as unknown as DubList)).turns;
  const length = moment.to - moment.from;
  // The silence before her first answer, where she is working out what to say.
  const answer = turns.findIndex((turn) => !turn.asha);
  const pause = (turns[answer].start - turns[answer - 1].end).toFixed(1);
  const heard = offers(made, moment.sha256);
  return (
    <div className="space-y-2 text-sm text-slate-700">
      <div role="img" aria-label="Asha's turns and Basanti's turns on the clip's clock" className="space-y-1">
        {[true, false].map((asha) => (
          <div key={String(asha)} className="flex items-center gap-2">
            <span aria-hidden="true" className="w-16 shrink-0 text-xs font-bold text-slate-500">
              {asha ? "Asha" : "Basanti"}
            </span>
            <div aria-hidden="true" className="relative h-4 flex-1 rounded bg-slate-100">
              {turns
                .filter((turn) => turn.asha === asha)
                .map((turn) => (
                  <span
                    key={turn.start}
                    className={`absolute inset-y-0 rounded ${asha ? "bg-brand-navy" : "bg-amber-500"}`}
                    style={{ left: `${(turn.start / length) * 100}%`, width: `${((turn.end - turn.start) / length) * 100}%` }}
                  />
                ))}
            </div>
          </div>
        ))}
      </div>
      <p>Each voice is its own job, in a ready-made voice, so neither is cloned.</p>
      <p>Her {pause} second pause before answering stays.</p>
      {heard.length > 0 && (
        <p className="font-semibold text-slate-900">
          <Link href="/demo" className="underline">
            Play the moment
          </Link>
          , then hear it in {inWords.format(heard.map(({ language }) => language))}.
        </p>
      )}
      {/* Nothing is said of whether it has been run until the list has been read. */}
      {(made || list) && <Provenance by={heard.length ? "Content Studio" : "hand"} on={heard[0]?.on} />}
    </div>
  );
}
