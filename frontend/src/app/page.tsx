import { AudioLines, Brain, Ear, FileText, Languages, PhoneCall, Play, Quote } from "lucide-react";
import Link from "next/link";
import { Brand } from "@/components/BrandLogo";
import { CaptionedCall } from "@/components/demo/CaptionedCall";
import { styles } from "@/components/ui/styles";

const REPOSITORY_URL = "https://github.com/subhav13/NamasteParent";

// One trip round: what each step leaves for the next.
const LOOP = [
  { title: "The paper", text: "Photograph a prescription and check what was read. Only what you confirm reaches a call." },
  { title: "The call", text: "At the time you pick, Asha rings in their language and asks, by name, about the doses that have come round." },
  { title: "The note", text: "You read how it went in your own language, with what was missed or worrying set apart." },
  { title: "What to call about", text: "One card gives the reasons, the day each came up, and a first thing to say, in their language." },
  { title: "Your call", text: "You ring them yourself. The app counts your calls, not its own." },
];

const STACK = [
  { Icon: Ear, name: "Saaras v4", text: "Understands 10 Indian languages, mixed with English." },
  { Icon: Brain, name: "Sarvam 105B", text: "Holds the conversation." },
  { Icon: AudioLines, name: "Bulbul v4 Flash", text: "Speaks to them in their language." },
  { Icon: Languages, name: "Mayura", text: "Translates notes for you, and your words for them." },
  { Icon: FileText, name: "Document AI", text: "Reads a prescription, so calls can ask about each medicine by name." },
  { Icon: Quote, name: "Sarvam Prism", text: "Finds their own words behind each worry in a note. Built to Sarvam's documentation, not yet tried live." },
  { Icon: PhoneCall, name: "Piopiy", text: "Places the phone call." },
];

export default function LandingPage() {
  return (
    <div className="mx-auto max-w-4xl px-4 pb-12">
      <header className="flex flex-wrap items-center justify-between gap-2 py-4">
        <Brand />
        <Link href="/login" className={styles.secondary}>
          Sign in
        </Link>
      </header>
      <main className="space-y-16">
        <section className="py-10 text-center">
          <p className="text-sm font-extrabold uppercase tracking-widest text-brand-amber">Call family more</p>
          <h1 className="mt-3 text-4xl font-extrabold tracking-tight text-brand-navy sm:text-5xl">
            Know when to call home, and what to ask.
          </h1>
          <p className="mx-auto mt-4 max-w-xl text-lg text-slate-700">
            A friendly AI companion phones your parent for a short daily chat in their own language, one of 10
            Indian languages, and leaves you a check-in note in yours, so your own call starts with something real.
          </p>
          <div className="mt-6 flex flex-wrap justify-center gap-3">
            <Link href="/demo" className={styles.primary}>
              <Play size={16} aria-hidden="true" /> Try the live demo
            </Link>
            <Link href="/login" className={styles.secondary}>
              Get started
            </Link>
            <a href={REPOSITORY_URL} className={styles.secondary}>
              View the code on GitHub
            </a>
          </div>
          <p className="mt-3 text-sm text-slate-600">No account needed. The demo is a two-minute story, then the whole dashboard.</p>
        </section>

        <section aria-labelledby="hear" className={`${styles.card} mx-auto max-w-xl space-y-3`}>
          <h2 id="hear" className="text-2xl font-extrabold text-brand-navy">Hear a call</h2>
          <p className="text-sm text-slate-700">
            Asha rings Basanti in Odia and asks about the two medicines her daughter confirmed from the doctor&apos;s
            paper. One was missed.
          </p>
          <CaptionedCall callKey="basanti-1" label="Play the call, with captions" />
        </section>

        <section aria-labelledby="how">
          <h2 id="how" className="text-2xl font-extrabold text-brand-navy">From a doctor&apos;s paper to your phone call</h2>
          <p className="mt-1 text-sm text-slate-700">
            To start, ask your parent if they would like a short daily call. Then add their name, number and language.
          </p>
          <ol className="mt-4 space-y-3">
            {LOOP.map((step, index) => (
              <li key={step.title} className={`${styles.card} flex items-start gap-4`}>
                <span aria-hidden="true" className="flex size-9 shrink-0 items-center justify-center rounded-full bg-brand-navy font-extrabold text-white">
                  {index + 1}
                </span>
                <div>
                  <h3 className="font-extrabold text-brand-navy">{step.title}</h3>
                  <p className="mt-1 text-sm text-slate-600">{step.text}</p>
                </div>
              </li>
            ))}
          </ol>
        </section>

        <section aria-labelledby="sarvam">
          <h2 id="sarvam" className="text-2xl font-extrabold text-brand-navy">Built with Sarvam</h2>
          <ul className="mt-4 grid gap-4 sm:grid-cols-2">
            {STACK.map(({ Icon, name, text }) => (
              <li key={name} className={`${styles.card} flex items-start gap-3`}>
                <Icon size={24} className="shrink-0 text-brand-amber" aria-hidden="true" />
                <div>
                  <h3 className="font-extrabold text-brand-navy">{name}</h3>
                  <p className="text-sm text-slate-600">{text}</p>
                </div>
              </li>
            ))}
          </ul>
        </section>

        <aside className="rounded-3xl border border-amber-300 bg-amber-50 p-5 text-slate-800">
          <h2 className="font-extrabold">Please read</h2>
          <p className="mt-1 text-sm">
            This is an AI companion. It complements calling your family yourself and never replaces it. It
            is not a medical or emergency service, and it can mishear or miss things. In an emergency,
            contact local emergency services.
          </p>
        </aside>
      </main>
      <footer className="mt-10 flex flex-wrap justify-center gap-x-6 text-sm text-slate-600">
        <Link href="/privacy" className="inline-flex min-h-11 items-center underline">Privacy</Link>
        <a href={REPOSITORY_URL} className="inline-flex min-h-11 items-center underline">GitHub</a>
      </footer>
    </div>
  );
}
