import type { TranscriptTurn } from "@/lib/callStatus";
import { Disclosure } from "../ui/Disclosure";

export function Transcript({ turns }: { turns: TranscriptTurn[] }) {
  return (
    <Disclosure summary="Transcript" className="rounded-xl border border-slate-200" summaryClassName="px-3">
      <ol className="space-y-2 bg-brand-cream p-3">
        {turns.map((turn, index) => (
          <li
            key={index}
            className={`w-fit max-w-[85%] whitespace-pre-wrap break-words rounded-2xl px-3 py-2 text-sm ${
              turn.speaker === "parent" ? "ml-auto bg-brand-navy text-white" : "border border-slate-200 bg-white text-slate-800"
            }`}
          >
            <span className="sr-only">{turn.speaker === "parent" ? "Parent: " : "Companion: "}</span>
            {turn.text}
          </li>
        ))}
      </ol>
    </Disclosure>
  );
}
