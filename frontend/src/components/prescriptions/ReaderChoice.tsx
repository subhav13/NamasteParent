import { DIFFERS, FIRST_READER } from "@/lib/prescriptions";
import type { Choice, Differs, ReadLine } from "@/lib/types";

interface Props {
  /** Tells this line's radio buttons from another's. */
  group: string;
  first: ReadLine;
  second: ReadLine;
  secondReader: string;
  differs: Differs[];
  value?: Choice;
  onChange: (choice: Choice) => void;
}

/** The parts of a line, and which difference each one shows. */
const PARTS: [keyof ReadLine, Differs, string][] = [
  ["name", "name", "no name"],
  ["strength", "strength", "no strength"],
  ["frequency", "times", "no time"],
  ["food", "times", "nothing about food"],
  ["duration", "days", "no duration"],
];

const inWords = new Intl.ListFormat("en", { type: "conjunction" });

/** A reading of one line, with what the two readings differ in marked. */
function Line({ line, differs }: { line: ReadLine; differs: Differs[] }) {
  const parts = PARTS.map(([field, kind, missing]) => ({ text: String(line[field] ?? ""), marked: differs.includes(kind), missing }))
    .filter(({ text, marked }) => text || marked);
  return (
    <span className="break-words">
      {parts.map(({ text, marked, missing }, index) => (
        <span key={index}>
          {index > 0 && " · "}
          {marked ? <mark className="rounded bg-amber-200 px-0.5 font-extrabold text-slate-900">{text || missing}</mark> : text}
        </span>
      ))}
    </span>
  );
}

/** Both readings of a line side by side, with nothing chosen, and a way to type it instead. */
export function ReaderChoice({ group, first, second, secondReader, differs, value, onChange }: Props) {
  const option = (choice: Choice, reader: string, line: ReadLine) => (
    <label className="flex min-h-11 cursor-pointer items-start gap-2 rounded-xl border border-slate-300 bg-white p-3 has-checked:border-brand-navy has-checked:ring-2 has-checked:ring-brand-navy">
      <input type="radio" className="mt-1 size-5 shrink-0 accent-brand-navy" name={group} checked={value === choice} onChange={() => onChange(choice)} />
      <span className="min-w-0 text-sm text-slate-900">
        <span className="block text-xs font-bold text-slate-500">{reader}</span>
        <Line line={line} differs={differs} />
      </span>
    </label>
  );
  return (
    <fieldset className="space-y-2 rounded-xl border-2 border-amber-400 bg-amber-50 p-3">
      <legend className="px-1 text-sm font-bold text-amber-900">
        The two readers differ on {inWords.format(differs.map((difference) => DIFFERS[difference]))}.
      </legend>
      <div className="grid gap-2 sm:grid-cols-2">
        {option("first", FIRST_READER, first)}
        {option("second", secondReader, second)}
      </div>
      <label className="flex min-h-11 cursor-pointer items-center gap-2 text-sm font-semibold text-slate-800">
        <input type="radio" className="size-5 accent-brand-navy" name={group} checked={value === "typed"} onChange={() => onChange("typed")} />
        Neither, I will type it
      </label>
    </fieldset>
  );
}
