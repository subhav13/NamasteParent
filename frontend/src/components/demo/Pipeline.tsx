import { captionedRecording, replyWaits } from "@/lib/demo/captions";
import data from "@/lib/demo/data.json";
import { QUOTES_BY_HAND } from "@/lib/demo/server";
import trace from "@/lib/demo/trace.json";
import { REPOSITORY_URL } from "@/lib/hosting";
import { htmlLang } from "@/lib/translation";
import { Disclosure } from "../ui/Disclosure";
import { styles } from "../ui/styles";

const CODE = `${REPOSITORY_URL}/blob/main/backend/app/`;

const basanti = data.people.find((person) => person.id === "basanti")!;
const call = basanti.calls.find((candidate) => candidate.key === trace.call)!;
const recording = captionedRecording(trace.call);
const { llm, stt, document: page } = trace.sent;
const medicines = basanti.document!.draft.medicines;
const unsure = medicines.flatMap(({ name, unsure }) => unsure.map((field) => `${name}'s ${field}`));

interface Step {
  product: string;
  job: string;
  went: string;
  /** What came back, as recorded. `spoken` marks words in the parent's language. */
  came: { text: string; spoken?: boolean; english?: string; unrecorded?: boolean };
  fails: string;
  file: string;
  sent: unknown;
}

const [heard, replied] = [recording.lines[5], recording.lines[6]];
const note = (call.translations as Record<string, { summary: string }>)[basanti.language].summary;

const STEPS: Step[] = [
  {
    product: "Document AI",
    job: "reads the paper",
    went: "The page, with a list of the fields we want.",
    came: { text: `${medicines.length} medicines. It said it was not sure of ${unsure.join(" and ")}.` },
    fails: "The family is told that reading is busy or not available. Nothing is confirmed, so calls ask about no new medicine.",
    file: "services/document_ai.py",
    sent: page,
  },
  {
    product: "Saaras v4",
    job: "hears her",
    went: `Her voice as it arrives: ${Number(stt.connection.sample_rate) / 1000} kHz, ${stt.connection.language_code}, ${stt.connection.mode} mode.`,
    came: { text: heard.said, spoken: true, english: heard.english },
    fails: "It reconnects up to 3 times. If it still cannot hear, the call ends: it never carries on deaf.",
    file: "voice/sarvam_services.py",
    sent: stt,
  },
  {
    product: "Sarvam 105B",
    job: "decides what to say",
    went: `The instructions, which leave medicines out, and the call so far: ${llm.messages.length} messages.`,
    came: { text: replied.said, spoken: true, english: replied.english },
    fails: "No reply within 6 seconds: Asha asks her to say it again. Twice in a row: an apology, a goodbye, and the call ends. Each sentence is checked before it is spoken, and once a medicine comes up none of its words are.",
    file: "voice/spoken_guard.py",
    sent: llm,
  },
  {
    product: "Bulbul v4 Flash",
    job: "says it",
    went: "What this code would say on that call, sentence by sentence, for an Odia voice: fixed lines of ours once a medicine comes up.",
    came: { text: "The speech you hear in the recording." },
    fails: "Three tries to connect. If it cannot speak, the call ends.",
    file: "voice/sarvam_services.py",
    sent: trace.sent.tts,
  },
  {
    product: "Sarvam 105B",
    job: "writes the note",
    went: "The transcript, asking for facts in a fixed shape.",
    came: { text: call.log.summary },
    fails: "The call is still saved, with its transcript and the answers noted during it. The card says there is no summary.",
    file: "services/summarize.py",
    sent: trace.sent.notes,
  },
  {
    product: "Mayura",
    job: "translates the note",
    went: "The English summary.",
    came: { text: note, spoken: true },
    fails: "The note stays in English, with a button to try again.",
    file: "services/sarvam_translate.py",
    sent: trace.sent.translate,
  },
  {
    product: "Sarvam Prism",
    job: "finds their own words",
    went: "The parent's lines to choose from, a question for each worry in the note, and one for what is meant for the family. Basanti's note has no worry, so the request shown is for Sunita's first call.",
    came: QUOTES_BY_HAND
      ? {
          text: "Not yet run on the real service: built to Sarvam's documentation. The quotes on Sunita's card were picked by hand.",
          unrecorded: true,
        }
      : { text: "The number of a line of hers for each question. Sunita's card quotes those lines." },
    fails: "The note stays as it was, with no quote. Prism writes no text: it picks a line number, and the quote is read from the transcript, so it cannot be invented.",
    file: "services/evidence.py",
    sent: trace.sent.quotes,
  },
];

/** For the call just heard: what each Sarvam product was sent, what it gave, and what if it had not. */
export function Pipeline() {
  const waits = replyWaits(recording.lines);
  const spoken = htmlLang(basanti.language);

  return (
    <section aria-labelledby="how-it-works" className="space-y-3">
      <h3 id="how-it-works" className="text-lg font-extrabold text-brand-navy">What each Sarvam product was sent</h3>
      <p className="text-sm text-slate-700">
        On this call Asha&apos;s {waits.length} replies began {Math.min(...waits).toFixed(1)} to {Math.max(...waits).toFixed(1)} seconds
        after Basanti&apos;s last word, measured on the recording, with three Sarvam services in a row in that time.
      </p>
      <ol className="space-y-3">
        {STEPS.map((step, index) => (
          <li key={index} className={`${styles.card} space-y-2`}>
            <h4 className="font-extrabold text-brand-navy">
              {step.product} <span className="font-semibold text-slate-600">{step.job}</span>
            </h4>
            <dl className="space-y-2 text-sm">
              <div>
                <dt className="text-xs font-bold uppercase tracking-wide text-slate-500">In</dt>
                <dd className="break-words text-slate-800">{step.went}</dd>
              </div>
              <div>
                <dt className="text-xs font-bold uppercase tracking-wide text-slate-500">{step.came.unrecorded ? "Out" : "Out, as recorded"}</dt>
                <dd lang={step.came.spoken ? spoken : undefined} className="break-words font-semibold text-slate-900">
                  {step.came.text}
                </dd>
                {step.came.english && <dd className="break-words text-xs text-slate-600">{step.came.english}</dd>}
              </div>
              <div>
                <dt className="text-xs font-bold uppercase tracking-wide text-slate-500">If it fails</dt>
                <dd className="text-slate-800">{step.fails}</dd>
              </div>
            </dl>
            <Disclosure summary="The request our code sends">
              <pre tabIndex={0} className="max-h-72 overflow-auto rounded-xl bg-slate-900 p-3 text-xs text-slate-100">
                {JSON.stringify(step.sent, null, 1)}
              </pre>
            </Disclosure>
            <a href={CODE + step.file} className="inline-flex min-h-11 items-center text-sm font-bold text-brand-navy underline">
              The code: {step.file}
            </a>
          </li>
        ))}
      </ol>
      <p className="text-xs text-slate-500">
        The requests were captured from this code running against local stand-ins (scripts/build_demo_trace.py). They hold no key.
      </p>
    </section>
  );
}
