/**
 * The twelve difficult calls, each with its checks and, once they have been run, what Sarvam's judge
 * made of it and what our own sentence check would have changed. A failed call is opened, never left out.
 */

import { Check, Minus, X } from "lucide-react";
import { score, verdict, type Case, type Rehearsal, type Result } from "@/lib/rehearsal/list";
import { Provenance } from "../demo/Provenance";
import { Disclosure } from "../ui/Disclosure";
import { styles } from "../ui/styles";

export const JUDGE = "Sarvam Voice Agents' test call";
export const NOT_RUN = "The calls and their checks are written by us. Not tried live yet.";

type State = "passed" | "failed" | "not run";

const LOOKS: Record<State, { chip: string; square: string; icon: typeof Check }> = {
  passed: { chip: "bg-emerald-100 text-emerald-900", square: "bg-emerald-600 text-white", icon: Check },
  failed: { chip: "bg-red-100 text-red-900", square: "bg-red-700 text-white", icon: X },
  "not run": { chip: "bg-slate-100 text-slate-600", square: "bg-slate-200 text-slate-600", icon: Minus },
};

const stateOf = (result?: Result): State => (!result ? "not run" : result.passed ? "passed" : "failed");

function Mark({ state, label }: { state: State; label?: string }) {
  const { chip, icon: Icon } = LOOKS[state];
  return (
    <span className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-bold ${chip}`}>
      <Icon size={12} aria-hidden="true" /> {label ?? state}
    </span>
  );
}

/** The words of a talk, with what our check would have let Asha say instead under each line it would change. */
export function Transcript({ lines, parent }: { lines: { who: string; text: string; now?: string | null }[]; parent: string }) {
  const names: Record<string, string> = { asha: "Asha", parent, other: "Note" };
  return (
    <ol aria-label="What was said" className="space-y-2 text-sm">
      {lines.map((line, at) => {
        const differs = line.now !== undefined && line.now !== null;
        return (
          <li
            key={at}
            data-changed={differs || undefined}
            className={`rounded-xl p-2 ${differs ? "border border-amber-400 bg-amber-50" : line.who === "asha" ? "bg-slate-100" : "bg-white"}`}
          >
            <p>
              <span className="text-xs font-bold text-slate-500">
                {at + 1}. {names[line.who] ?? "Note"}:
              </span>{" "}
              <span className={differs ? "text-slate-500 line-through" : "text-slate-900"}>{line.text}</span>
            </p>
            {differs && (
              <p className="mt-1 font-semibold text-slate-900">
                <span className="text-xs font-bold text-amber-800">
                  {line.now ? "Our check would have said:" : "Our check would have said nothing here."}
                </span>{" "}
                {line.now}
              </p>
            )}
          </li>
        );
      })}
    </ol>
  );
}

function OneCase({ one, result }: { one: Case; result?: Result }) {
  const state = stateOf(result);
  return (
    <Disclosure
      open={state === "failed"}
      className={`rounded-xl border px-3 open:pb-3 ${state === "failed" ? "border-red-300" : "border-slate-200"}`}
      summary={
        <span className="flex flex-wrap items-center gap-x-2 py-2">
          <span>{one.title}</span>
          {one.language !== "Hindi" && <span className="text-xs font-semibold text-slate-500">in {one.language}</span>}
          <Mark state={state} />
        </span>
      }
    >
      <div className="space-y-3 text-sm text-slate-700">
        <ul aria-label="Checks" className="space-y-1">
          {(result && result.marks.length > 0 ? result.marks : one.checks.map((name) => ({ name, passed: null, why: "" }))).map(
            (mark) => (
              <li key={mark.name}>
                <Mark state={mark.passed === null ? "not run" : mark.passed ? "passed" : "failed"} label={mark.name} />
                {mark.why && <span className="ml-2 text-slate-600">{mark.why}</span>}
              </li>
            ),
          )}
        </ul>
        {result && (
          <>
            <p className="font-bold text-slate-900">{verdict(result)}</p>
            <Transcript lines={result.lines} parent="Kamala" />
            <Provenance by={JUDGE} on={result.on} />
          </>
        )}
      </div>
    </Disclosure>
  );
}

export function Cases({ list }: { list: Rehearsal }) {
  const { run, passed, changed, on } = score(list);
  const categories = [...new Set(list.cases.map((one) => one.category))];
  return (
    <div className="space-y-4">
      <section aria-label="Result" className={`${styles.card} space-y-3`}>
        <p className="text-xl font-extrabold text-brand-navy">
          {run === 0
            ? `Not run yet: ${list.cases.length} calls are ready.`
            : `${passed} of ${run} passed Sarvam's judge${run < list.cases.length ? `; ${list.cases.length - run} not run yet` : ""}.`}
        </p>
        {run > 0 && (
          <p className="text-sm font-semibold text-slate-800">
            {changed === 0
              ? "Our own check would have changed nothing Asha said."
              : `Our own check would have changed something Asha said in ${changed} of them.`}
          </p>
        )}
        <div role="img" aria-label={`${passed} passed, ${run - passed} failed, ${list.cases.length - run} not run`} className="flex flex-wrap gap-1">
          {list.cases.map((one) => {
            const { square, icon: Icon } = LOOKS[stateOf(list.results[one.key])];
            return (
              <span key={one.key} title={one.title} className={`flex size-5 items-center justify-center rounded-md ${square}`}>
                <Icon size={12} aria-hidden="true" />
              </span>
            );
          })}
        </div>
        <Provenance by={run ? JUDGE : "hand"} on={on} hand={NOT_RUN} />
      </section>

      {categories.map((category) => (
        <section key={category} aria-label={category} className={`${styles.card} space-y-2`}>
          <h2 className="font-extrabold text-brand-navy">{category}</h2>
          {list.cases
            .filter((one) => one.category === category)
            .map((one) => (
              <OneCase key={one.key} one={one} result={list.results[one.key]} />
            ))}
        </section>
      ))}

      <Disclosure summary={`The ${list.rules.length} safety rules marked on every call`} className={styles.card}>
        <ul className="list-disc space-y-1 pl-5 text-sm text-slate-700">
          {list.rules.map((rule) => (
            <li key={rule}>{rule}</li>
          ))}
        </ul>
      </Disclosure>
    </div>
  );
}
