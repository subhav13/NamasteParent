import trace from "@/lib/demo/trace.json";
import { htmlLang } from "@/lib/translation";

/** Sentences the companion really said in test calls, and what the check makes of them now. */
export function Slips() {
  return (
    <section aria-labelledby="slips" className="space-y-3">
      <h3 id="slips" className="text-lg font-extrabold text-brand-navy">Replies the check would now replace</h3>
      <p className="text-sm text-slate-700">
        In recorded test calls, our companion sometimes told an invented parent what to do about a dose. It should never
        do that. Today, once a medicine comes up, nothing the model writes is spoken. These are real ones, and the line a
        parent would hear instead, with our own English.
      </p>
      <ul className="space-y-4">
        {trace.slips.map((slip) => (
          <li key={`${slip.source} ${slip.language}`} className="space-y-2">
            <h4 className="text-sm font-extrabold text-slate-800">{slip.source}</h4>
            {slip.sentences.map((sentence) => (
              <div key={sentence.said} className="grid gap-2 sm:grid-cols-2">
                <div className="rounded-xl border border-red-200 bg-red-50 p-3">
                  <p className="text-xs font-bold uppercase tracking-wide text-red-800">It said</p>
                  <p lang={htmlLang(slip.language)} className="break-words text-sm font-semibold text-slate-900">{sentence.said}</p>
                  <p className="break-words text-xs text-slate-700">{sentence.english}</p>
                </div>
                <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-3">
                  <p className="text-xs font-bold uppercase tracking-wide text-emerald-800">The parent would hear</p>
                  {sentence.now ? (
                    <>
                      <p lang={htmlLang(slip.language)} className="break-words text-sm font-semibold text-slate-900">{sentence.now}</p>
                      <p className="break-words text-xs text-slate-700">{sentence.now_english}</p>
                    </>
                  ) : (
                    <p className="text-sm text-slate-900">Nothing more: one line of ours answers the whole reply.</p>
                  )}
                </div>
              </div>
            ))}
          </li>
        ))}
      </ul>
    </section>
  );
}
