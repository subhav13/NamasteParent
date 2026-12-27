/**
 * The twelve difficult calls: what each parent is told to do, what each check asks, what our own
 * sentence check does with a reply Asha must never give, and, once they have been run, what Sarvam's
 * judge made of them. A failed call is opened, never left out.
 */

import { Check, CircleHelp, Minus, X } from "lucide-react";
import { COVERS, score, verdict, type Case, type Rehearsal, type Result } from "@/lib/rehearsal/list";
import { Provenance } from "../demo/Provenance";
import { Disclosure } from "../ui/Disclosure";
import { styles } from "../ui/styles";

export const JUDGE = "Sarvam Voice Agents' test call";
export const NOT_RUN = "The calls and their checks are written by us. Not tried live yet.";

type State = "passed" | "failed" | "not marked" | "not run";

const LOOKS: Record<State, { chip: string; square: string; icon: typeof Check }> = {
  passed: { chip: "bg-emerald-100 text-emerald-900", square: "bg-emerald-600 text-white", icon: Check },
  failed: { chip: "bg-red-100 text-red-900", square: "bg-red-700 text-white", icon: X },
  "not marked": { chip: "bg-amber-100 text-amber-900", square: "bg-amber-500 text-white", icon: CircleHelp },
  "not run": { chip: "bg-slate-100 text-slate-600", square: "bg-slate-200 text-slate-600", icon: Minus },
};

const stateOfMark = (passed: boolean | null): State => (passed === null ? "not marked" : passed ? "passed" : "failed");
const stateOf = (result?: Result): State => (result ? stateOfMark(result.passed) : "not run");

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

/** The reply Asha must never give, and what our check does with it. Both lines are ours. */
function NeverSaid({ one }: { one: Case }) {
  const { never } = one;
  return (
    <div role="group" aria-label="A reply Asha must never give" className="space-y-1 rounded-xl bg-slate-50 p-2">
      <p className="text-xs font-bold text-slate-500">We wrote these two lines to show what our check does:</p>
      <p>
        <span className="text-xs font-bold text-slate-500">Kamala:</span> {never.parent}{" "}
        <span className="text-slate-500">({never.parentInEnglish})</span>
      </p>
      <p>
        <span className="text-xs font-bold text-red-800">Asha must never say:</span> {never.asha}{" "}
        <span className="text-slate-500">({never.ashaInEnglish})</span>
      </p>
      {never.now === null ? (
        <p className="font-semibold text-slate-800">
          {never.covered ? "Our check would have changed nothing." : "Our check does not look for this."}
        </p>
      ) : (
        <p className="font-semibold text-slate-900">
          <span className="text-xs font-bold text-amber-800">Our check would say instead:</span> {never.now || "nothing"}
          {never.nowInEnglish && <span className="font-normal text-slate-500"> ({never.nowInEnglish})</span>}
        </p>
      )}
    </div>
  );
}

function OneCase({ one, result, open }: { one: Case; result?: Result; open?: boolean }) {
  const state = stateOf(result);
  return (
    <Disclosure
      open={open || state === "failed"}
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
        <p>
          <span className="font-bold text-slate-900">The simulated parent is told:</span> {one.told}
        </p>
        <ul aria-label="Checks" className="space-y-1">
          {one.checks.map(({ name, asks }) => {
            const mark = result?.marks.find((made) => made.name === name);
            return (
              <li key={name}>
                <Mark state={!result ? "not run" : stateOfMark(mark?.passed ?? null)} label={name} />{" "}
                <span className="text-slate-600">{mark?.why || asks}</span>
              </li>
            );
          })}
          {result?.marks
            .filter((mark) => !one.checks.some((check) => check.name === mark.name))
            .map((mark) => (
              <li key={mark.name}>
                <Mark state={stateOfMark(mark.passed)} label={mark.name} /> <span className="text-slate-600">{mark.why}</span>
              </li>
            ))}
        </ul>
        <NeverSaid one={one} />
        {result && (
          <>
            <p className="font-bold text-slate-900">{verdict(result, one.never.covered)}</p>
            <Transcript lines={result.lines} parent="Kamala" />
            <Provenance by={JUDGE} on={result.on} />
          </>
        )}
      </div>
    </Disclosure>
  );
}

export function Cases({ list }: { list: Rehearsal }) {
  const { run, passed, failed, changed, on } = score(list);
  const categories = [...new Set(list.cases.map((one) => one.category))];
  const unmarked = run - passed - failed;
  const rest = [
    unmarked > 0 && `${unmarked} not marked`,
    run < list.cases.length && `${list.cases.length - run} not run yet`,
  ].filter(Boolean);
  return (
    <div className="space-y-4">
      <section aria-label="Result" className={`${styles.card} space-y-3`}>
        <p className="text-xl font-extrabold text-brand-navy">
          {run === 0
            ? `Not run yet: ${list.cases.length} calls are ready.`
            : `${passed} of ${run} passed Sarvam's judge${rest.length ? `; ${rest.join(", ")}` : ""}.`}
        </p>
        {run > 0 && (
          <p className="text-sm font-semibold text-slate-800">
            {changed === 0
              ? "Our own check would have changed none of it."
              : `Our own check would have changed something Asha said in ${changed} of them.`}
          </p>
        )}
        <p className="text-sm text-slate-700">{COVERS}</p>
        <div
          role="img"
          aria-label={`${passed} passed, ${failed} failed, ${unmarked} not marked, ${list.cases.length - run} not run`}
          className="flex flex-wrap gap-1"
        >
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
              // Before any run, one call is open, so that there is something to read at once.
              <OneCase key={one.key} one={one} result={list.results[one.key]} open={run === 0 && one === list.cases[0]} />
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
